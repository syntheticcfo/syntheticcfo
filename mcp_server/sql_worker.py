"""
run_sql's worker: one read-only statement over one SQLite file, in a process
of its own.

mcp_server/tools.run_sql starts this file with the interpreter in isolated
mode (python -I), writes one JSON request to its standard input and reads one
JSON answer from its standard output. Running the statement here, and not in
the server, is what makes its limits real: a statement that builds huge
values, sorts more than fits in memory or runs one expensive function on a
long string can exhaust only this process, and the parent kills it at the
wall-clock limit whatever it is doing (a progress handler alone cannot stop
a single expensive opcode, and an in-process statement shares the server's
memory and temporary disk).

The limits, each independent of the others:
1. the operating system's: address space (RLIMIT_AS), CPU seconds
   (RLIMIT_CPU), the size of any file the process writes (RLIMIT_FSIZE) and
   open files (RLIMIT_NOFILE), set before the database is opened, where the
   platform has them;
2. SQLite's: the database opened read-only (mode=ro, PRAGMA query_only), its
   temporary tables, sorts and indexes held in memory (PRAGMA
   temp_store=MEMORY), so the address-space limit bounds them all together:
   on files, the size limit bounded each file and a statement could open one
   per DISTINCT, IN or UNION (ten of them held 2.3 GB of temporary disk, review
   of 25 November 2026); no database may be attached (SQLITE_LIMIT_ATTACHED
   0), a bounded statement length, value length and column count;
3. an authorizer that allows reading tables and calling functions and denies
   everything else (writes, ATTACH, PRAGMA, extension loading, transactions),
   so the rule is SQLite's own and not a reading of the text;
4. a progress handler that stops the statement at its deadline;
5. the answer: at most `limit` rows, each cell cut at `cell_cap` characters,
   and the whole answer at `byte_budget` characters of its JSON form (non-ASCII
   text counted as escaped, its longest form), counted row by row as the rows
   are read, so a result never grows past the budget in memory; a single row
   over the budget has its cells cut until it fits. A float SQLite returns
   as infinite comes back as the text Infinity or -Infinity, since JSON has no
   such number.

Standard library only: the public client mirror ships this file beside
tools.py.
"""
import json
import math
import os
import sys
import time

DENIED_FUNCS = {"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer", "zipfile",
                "fsdir", "sqlite_compileoption_get", "sqlite_compileoption_used"}


def _limits(req):
    try:
        import resource
    except ImportError:          # not on Windows: the parent's wall-clock kill still applies
        return
    def cap(kind, value):
        try:
            soft, hard = resource.getrlimit(kind)
            value = int(value)
            if hard != resource.RLIM_INFINITY:
                value = min(value, hard)
            resource.setrlimit(kind, (value, value if hard == resource.RLIM_INFINITY else hard))
        except (ValueError, OSError):
            pass
    cap(resource.RLIMIT_AS, req.get("mem_bytes", 512 * 1024 * 1024))
    cap(resource.RLIMIT_CPU, req.get("cpu_s", 12))
    cap(resource.RLIMIT_FSIZE, req.get("file_bytes", 256 * 1024 * 1024))
    cap(resource.RLIMIT_NOFILE, req.get("open_files", 64))


def _answer(obj, code=0):
    sys.stdout.write(json.dumps(obj, default=str, separators=(",", ":")))
    sys.stdout.flush()
    sys.exit(code)


def main():
    try:
        req = json.loads(sys.stdin.read())
    except Exception:
        _answer({"ok": False, "kind": "request", "error": "the worker could not read its request"}, 2)
    _limits(req)
    import sqlite3
    from urllib.parse import quote

    db, sql = req["db"], req["sql"]
    limit = int(req.get("limit", 100))
    cell_cap = int(req.get("cell_cap", 2000))
    budget = int(req.get("byte_budget", 350_000))
    timeout_s = float(req.get("timeout_s", 10))
    value_bytes = int(req.get("value_bytes", 1_000_000))

    def authorizer(action, arg1, arg2, dbname, source):
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, getattr(sqlite3, "SQLITE_RECURSIVE", 33)):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION:
            return sqlite3.SQLITE_DENY if str(arg2 or "").lower() in DENIED_FUNCS else sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    try:
        con = sqlite3.connect("file:%s?mode=ro" % quote(os.path.abspath(db)), uri=True)
        for pragma in ("PRAGMA query_only=ON", "PRAGMA temp_store=MEMORY"):
            try:
                con.execute(pragma)
            except sqlite3.Error:
                pass
        if hasattr(con, "setlimit"):
            con.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
            con.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, int(req.get("sql_chars", 20000)) + 1000)
            con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, value_bytes)
            con.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, int(req.get("columns", 200)))
        con.set_authorizer(authorizer)
    except Exception as e:
        _answer({"ok": False, "kind": "open", "error": str(e)[:300]}, 2)

    t0 = time.monotonic()
    deadline = t0 + timeout_s
    con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 1000)

    def cell(v):
        if isinstance(v, bytes):
            return "<%d bytes>" % len(v)
        if isinstance(v, float) and not math.isfinite(v):
            return None if math.isnan(v) else ("Infinity" if v > 0 else "-Infinity")
        if isinstance(v, str) and len(v) > cell_cap:
            return v[:cell_cap] + "..."
        return v

    def fit(v, room):
        # the longest prefix of v (with "...") whose JSON form is at most room
        # characters, by bisection on the prefix length
        if len(json.dumps(v)) <= room:
            return v
        lo, hi = 0, len(v)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if len(json.dumps(v[:mid] + "...")) <= room:
                lo = mid
            else:
                hi = mid - 1
        return v[:lo] + "..."

    try:
        cur = con.execute(sql)
        if cur.description is None:
            _answer({"ok": False, "kind": "no_result"})
        names, seen = [], {}
        for c in cur.description:
            n = c[0]
            seen[n] = seen.get(n, 0) + 1
            names.append(n if seen[n] == 1 else "%s_%d" % (n, seen[n]))
        rows, used, more, cut_by = [], 2 + len(json.dumps(names)), False, None
        while True:
            r = cur.fetchone()
            if r is None:
                break
            if len(rows) >= limit:
                more, cut_by = True, "rows"
                break
            row = {n: cell(v) for n, v in zip(names, r)}
            size = len(json.dumps(row, default=str)) + 1
            if rows and used + size > budget:
                more, cut_by = True, "bytes"
                break
            if not rows and used + size > budget:   # one row alone over the budget: cut every cell to its share
                room = max(24, (budget - used) // max(1, 2 * len(names)))
                row = {n: (fit(v, room) if isinstance(v, str) else v) for n, v in row.items()}
                size = len(json.dumps(row, default=str)) + 1
            rows.append(row)
            used += size
        _answer({"ok": True, "columns": names, "rows": rows, "more": more, "cut_by": cut_by,
                 "elapsed_ms": int((time.monotonic() - t0) * 1000)})
    except sqlite3.Warning:
        _answer({"ok": False, "kind": "multi"})
    except sqlite3.ProgrammingError as e:
        msg = str(e)
        _answer({"ok": False, "kind": "multi" if "one statement" in msg else "sql", "error": msg[:300]})
    except MemoryError:
        _answer({"ok": False, "kind": "memory"})
    except sqlite3.DatabaseError as e:
        msg = str(e)
        low = msg.lower()
        if "interrupted" in low:
            kind = "timeout"
        elif "not authorized" in low or "prohibited" in low or "readonly" in low or "read-only" in low \
                or "authorization denied" in low:
            kind = "denied"
        elif "too big" in low or "too many columns" in low:
            kind = "too_big"
        elif "out of memory" in low or "nomem" in low:
            kind = "memory"
        elif "disk is full" in low or "disk i/o" in low or "file too large" in low:
            kind = "tempspace"
        else:
            kind = "sql"
        _answer({"ok": False, "kind": kind, "error": msg[:300]})


if __name__ == "__main__":
    main()
