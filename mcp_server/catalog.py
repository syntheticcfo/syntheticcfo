"""
synthetic cfo MCP server, the tool catalog.

One description of every tool, read by both transports: the stdio server
(server.py, which a client launches on the user's machine) and the hosted
connector at https://app.syntheticcfo.com/mcp (Streamable HTTP, signed in with
the user's own account). Plain data and the standard library only, so the
public copy carries it unchanged and nothing here imports the MCP SDK.

Each tool has a title and all three behaviour hints set explicitly
(readOnlyHint, destructiveHint, openWorldHint), plus idempotentHint, and an
output schema. The two transports differ only in how the read tools name a
package: the stdio server reads a folder on the user's machine (package_dir),
the hosted connector reads one of the signed-in account's own jobs (job_id).
"""

SERVER_NAME = "synthetic-cfo"
SERVER_TITLE = "synthetic cfo"
SERVER_VERSION = "1.4.0"
WEBSITE_URL = "https://syntheticcfo.com"
ICON_BASE = "https://app.syntheticcfo.com/static/"
ICONS = [{"src": ICON_BASE + "icon-%d.png" % s, "mimeType": "image/png", "sizes": ["%dx%d" % (s, s)]}
         for s in (48, 128, 256, 512)]
INSTRUCTIONS = (
    "synthetic cfo makes clean synthetic SAP and Oracle company books, with full ledgers, "
    "subledgers and fraud schemes, for training and testing finance AI. The figures come from "
    "accounting rules. No language model writes any financial value. list_capabilities "
    "shows the accepted values, what this account's plan includes, and the plan ladder with each "
    "plan's name, price, period and what it adds, from the live price list. It also gives the "
    "pricing page, which is where an upgrade starts, and the security page. A refusal names the "
    "plan that adds the missing feature and links that pricing page. Creating a dataset uses the "
    "account's plan, and on the free plan each dataset counts against the monthly allowance. "
    "Each dataset includes an answer key of the labelled fraud, a forensic audit report, a SOX "
    "control matrix, financial statements and a whitepaper.")

# ---- generate_dataset's arguments (JSON Schema) ----
_GEN_PROPS = {
    "platform": {"type": "string",
                 "enum": ["SAP_ECC", "SAP_S4HANA", "ORACLE", "SAP_MIGRATION_PAIR", "INTERCOMPANY_GROUP"],
                 "description": ("Which ERP to emulate. Default SAP_ECC. SAP_MIGRATION_PAIR and "
                                 "INTERCOMPANY_GROUP are the two combined environments (Team plan and above).")},
    "modules": {"type": "array", "items": {"type": "string",
                "enum": ["P2P", "O2C", "CE", "R2R", "HR", "MM", "FA"]},
                "description": ("Which business cycles to include. Default all seven "
                                "(P2P, O2C, CE, R2R, HR, MM, FA), held to the cycles your plan includes.")},
    "industry": {"type": "string",
                 "enum": ["TMT", "PHARMA", "MANUFACTURING", "FINANCIAL_SERVICES", "RETAIL"]},
    "jurisdiction": {"type": "string",
                     "description": ("Country code, one of those list_capabilities returns (e.g. US, DE, ZA, GB, JP, IN). "
                                     "Sets currency, framework and tax regime.")},
    "region": {"type": "string", "enum": ["AMERICAS", "APAC", "EMEA", "GLOBAL"],
               "description": ("A multi-country region instead of one jurisdiction: the vendors and customers "
                               "follow the region's mix of countries. A jurisdiction given as well wins, and "
                               "the region is cleared.")},
    "fraud_intensity": {"type": "string", "enum": ["none", "low", "medium", "high"],
                        "description": "How much labelled fraud to inject. 'none' is a clean baseline."},
    "num_rows": {"type": "integer",
                 "description": ("The scale: base transactions per cycle, the setting the plans call rows (not a "
                                 "count of the rows the tables end up holding). Up to your plan's limit and the "
                                 "platform's ceiling, which list_capabilities shows; a value outside the platform's "
                                 "range is first brought into it, and one then above your plan's limit is refused. "
                                 "Omit it to take the volume tier's size, or your plan's limit when the plan allows "
                                 "less.")},
    "volume_tier": {"type": "string", "enum": ["proof_of_concept", "standard", "professional", "enterprise"],
                    "description": "The preset scale used when num_rows is omitted. Default standard."},
    "size_band": {"type": "string", "enum": ["startup", "smb", "mid_market", "enterprise", "global"],
                  "description": ("The company's size band, which sets its headcount and the size of its "
                                  "vendor and customer masters. Omit it to have the size inferred from the "
                                  "scale.")},
    "fiscal_year": {"type": "integer", "description": ("Fiscal year, 2023 to 2028. Default 2025. With num_years "
                                                       "above 1 it is the LAST year of the arc: num_years 3 and "
                                                       "fiscal_year 2023 cover FY2021, FY2022 and FY2023.")},
    "num_years": {"type": "integer",
                  "description": ("1 for a single year; 2 to 5 for a multi-year fraud arc of consecutive years "
                                  "(Team plan and above; 3 at most on the intercompany group, one year on the "
                                  "migration pair).")},
    "seed": {"type": "integer",
             "description": ("Fix the seed: the same seed and configuration on the same engine version give "
                             "identical tables, rows and answer key (on another engine version the tables can "
                             "differ). Omit it for a fresh world.")},
    "company_code": {"type": "string",
                     "description": ("The SAP company code on every document: one to four letters or digits. "
                                     "Default the platform's own. The intercompany group keeps its "
                                     "subsidiaries' own codes.")},
    "evaluation_mode": {"type": "boolean",
                        "description": ("Withhold the ground-truth marker columns from the shipped database and "
                                        "workbooks and move the annotation layer out, so no column names a scheme "
                                        "on its own rows (the answer key still ships). On when omitted, the platform's "
                                        "default since engine 1.15.1; false asks for the annotated form, with the "
                                        "annotations on the rows, each the note an ordinary row of its kind "
                                        "carries, and since engine 1.17.0 the marker columns withheld there too.")},
    "blind_track": {"type": "integer", "enum": [0, 1],
                    "description": ("1 adds the blind evaluation track (Team plan and above): extra fraud "
                                    "schemes whose answer key stays sealed outside the package, for the "
                                    "platform's scoring. evaluation_mode stays on with it unless that is given as "
                                    "false. Default 0.")},
    "entropy_level": {"type": "integer", "enum": [0, 1, 2, 3],
                      "description": ("Operational noise from 0 (none, the default) to 3: legitimate mess such as "
                                      "late reversals and duplicate vendor masters, labelled apart from the fraud "
                                      "answer key.")},
    "world_pack": {"type": "boolean",
                   "description": ("Add the company world folder and the grader index. Off when omitted. "
                                   "Team plan and above. A single year on one platform. An arc, a group "
                                   "and a migration pair leave it off.")},
    "foreign_currency_share": {"type": "number", "minimum": 0, "maximum": 1,
                               "description": ("The share of vendors and customers abroad, invoicing in their own "
                                               "currency: a fraction from 0 (the default) to 1. A region already "
                                               "mixes currencies, so with a region it is cleared.")},
}


# the documents get_deliverable reads (mcp_server/tools.py DELIVERABLE_KINDS,
# kept equal by tools/connector_tests.py)
DELIVERABLE_KINDS = ("list", "brief", "audit_report", "answer_key_summary", "financial_statements",
                     "control_results", "tax_filing", "realism_report", "manifest", "certificate", "workbook",
                     "archive_brief", "database", "company_world", "world_links")

# ---- what the read tools take to name a package ----
_PACKAGE_DIR = {"type": "string", "description": "The package_dir returned by generate_dataset."}
_JOB_ID = {"type": "string",
           "description": ("The job_id returned by generate_dataset or reproduce: one of the signed-in "
                           "account's own datasets.")}
# one condition of read_table's filter (mcp_server/tools._WHERE_OPS)
_WHERE_COND = {"type": "object", "properties": {
    "column": {"type": "string"}, "equals": {}, "not_equals": {}, "lt": {}, "lte": {}, "gt": {}, "gte": {},
    "like": {"type": "string"}, "in": {"type": "array", "maxItems": 1000}},
    "required": ["column"], "additionalProperties": False}
_LEG = {"type": "string",
        "description": ("Optional: a leg of a multi-leg package (inspect_package lists them, e.g. "
                        "SAP_ECC / SAP_S4HANA on a migration pair).")}


def _hints(read_only, idempotent):
    return {"readOnlyHint": read_only, "destructiveHint": False,
            "idempotentHint": idempotent, "openWorldHint": False}


def _out(props, required=("ok",)):
    """A permissive output schema: every result is a JSON object carrying ok,
    an error result carries error, and the known fields are typed. Results
    may carry further fields (additionalProperties true)."""
    base = {"ok": {"type": "boolean"}, "error": {"type": "string"}}
    base.update(props)
    return {"type": "object", "properties": base, "required": list(required),
            "additionalProperties": True}


def _target(remote):
    """The read tools' package argument: job_id on the hosted connector,
    package_dir on the stdio server."""
    return ("job_id", _JOB_ID) if remote else ("package_dir", _PACKAGE_DIR)


def tool_definitions(remote=False):
    """Every tool as a plain dict in the shape of an MCP Tool (name, title,
    description, inputSchema, outputSchema, annotations). remote=True gives
    the hosted connector's form."""
    key, key_schema = _target(remote)
    where_files = ("a link that opens the dataset in the app, where it can be downloaded (a signed-out "
                   "visitor signs in first and comes back to it)" if remote
                   else "the folder the package was extracted to")
    gen_desc = (
        "Create a clean synthetic SAP or Oracle company, with full ledgers, subledgers and fraud "
        "schemes, for training and testing finance AI. The figures come from accounting rules alone "
        "(no real company data; no language model writes any financial value). The package has four "
        "layers: an executive brief, audit evidence including a ground-truth fraud answer key, a SQLite "
        "database, and source workbooks that mirror the real ERP tables. Uses the account's plan: on the "
        "free plan each dataset counts against the monthly allowance. Returns the job id, the seed, a "
        "summary of the package and %s; a large run that has not finished within the wait comes back "
        "with its job id and status running. The same seed and configuration on the same engine version "
        "give identical tables, rows and answer key. The package includes an answer key of the "
        "labelled fraud, a forensic audit report, a SOX control matrix, financial statements and "
        "a whitepaper, so a detector can be scored against known records. Blind evaluation, which "
        "keeps further fraud cases out of the package, is a higher plan. list_capabilities names "
        "the prices and which plan adds it." % where_files)
    defs = [
        {
            "name": "list_capabilities",
            "title": "List capabilities",
            "description": ("List the values generate_dataset accepts: ERP platforms and the combined "
                            "environments, business-cycle modules, industries, jurisdictions and regions, "
                            "fraud levels, volume tiers and size bands, and the limits of the signed-in "
                            "account's plan. On the hosted connector it also returns which cycles, years, "
                            "scale and noise this plan includes, which plan adds each one it does not, "
                            "and the public plan ladder with names, prices and periods. The pricing page "
                            "is where an upgrade starts. The same reply says what an account can do with "
                            "the answer key, the labelled fraud, the forensic audit report, the SOX "
                            "control matrix, the financial statements, the whitepaper and blind evaluation."),
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "outputSchema": _out({"platforms": {"type": "array"}, "modules": {"type": "array"},
                                  "plan": {"type": ["string", "null"]}}, required=()),
            "annotations": _hints(True, True),
        },
        {
            "name": "generate_dataset",
            "title": "Create a dataset",
            "description": gen_desc,
            "inputSchema": {"type": "object", "properties": _GEN_PROPS, "additionalProperties": False},
            "outputSchema": _out({"job_id": {"type": "string"}, "status": {"type": "string"},
                                  "seed": {"type": ["integer", "null"]},
                                  "download_url": {"type": "string"}, "package_dir": {"type": "string"},
                                  "summary": {"type": "object"}, "warnings": {"type": "array"}}),
            "annotations": _hints(False, False),
        },
        {
            "name": "inspect_package",
            "title": "Inspect a package",
            "description": ("Summarise a dataset: its shape (single world, multi-year arc, "
                            "intercompany group, group arc, migration pair) and legs, the database that "
                            "represents it with its tables and row counts, the fraud answer key broken down "
                            "by module, control and vector, the financial-statement headline and whether a "
                            "tax filing shipped." + (" A dataset still in progress reports its status and "
                                                     "progress." if remote else "")),
            "inputSchema": {"type": "object", "properties": {key: key_schema},
                            "required": [key], "additionalProperties": False},
            "outputSchema": _out({"status": {"type": "string"}, "shape": {"type": "string"},
                                  "tables": {"type": "object"}, "fraud_answer_key": {"type": "object"}}),
            "annotations": _hints(True, True),
        },
        {
            "name": "query_answer_key",
            "title": "Read the answer key",
            "description": ("Return the ground-truth fraud labels of a package as rows, for training or "
                            "scoring a fraud detector. Each row names the module, control id, fraud vector, "
                            "source table and the record id of one fraud scheme in the answer key. Optionally filtered by "
                            "module or control_id."),
            "inputSchema": {"type": "object", "properties": {
                key: key_schema,
                "module": {"type": "string", "description": "Optional filter, e.g. P2P, O2C, HR, MM, FA."},
                "control_id": {"type": "string", "description": "Optional filter, e.g. C-01, C-TAX-01."},
                "limit": {"type": "integer", "description": "Max rows to return (default 200, max 2000 a page)."},
                "offset": {"type": "integer", "description": ("Rows to skip, for the next page: the answer "
                                                              "carries next_offset while rows remain.")},
                "leg": dict(_LEG, description=_LEG["description"] + (
                    " Reads that leg's own key; a pair returns both legs' rows, tagged with their leg, "
                    "when no leg is named."))},
                "required": [key], "additionalProperties": False},
            "outputSchema": _out({"total_matching": {"type": "integer"}, "returned": {"type": "integer"},
                                  "labels": {"type": "array", "items": {"type": "object"}},
                                  "columns": {"type": "array"}}),
            "annotations": _hints(True, True),
        },
        {
            "name": "read_table",
            "title": "Read a table",
            "description": ("Read rows from a named table in a dataset's database. An optional "
                            "filter via where: one condition {\"column\": \"...\", \"equals\": \"...\"} or "
                            "a list of them joined by AND, each with one of equals, not_equals, lt, lte, gt, "
                            "gte, like or in (a list). total_rows counts the rows the filter matches and "
                            "table_rows the whole table; offset pages through them (next_offset while "
                            "rows remain)."),
            "inputSchema": {"type": "object", "properties": {
                key: key_schema,
                "table": {"type": "string", "description": "Table name (inspect_package lists them)."},
                "limit": {"type": "integer", "description": "Max rows (default 50, max 500 a page)."},
                "offset": {"type": "integer", "description": "Rows to skip, for the next page."},
                "where": {"anyOf": [_WHERE_COND, {"type": "array", "items": _WHERE_COND, "maxItems": 20}]},
                "leg": dict(_LEG, description=_LEG["description"] + (
                    " Reads that leg's own database instead of the package's representative one."))},
                "required": [key, "table"], "additionalProperties": False},
            "outputSchema": _out({"table": {"type": "string"}, "total_rows": {"type": "integer"},
                                  "returned": {"type": "integer"},
                                  "rows": {"type": "array", "items": {"type": "object"}}}),
            "annotations": _hints(True, True),
        },
        {
            "name": "run_sql",
            "title": "Query the database with SQL",
            "description": ("Run one read-only SQL SELECT (SQLite dialect; WITH ... SELECT is fine) over a "
                            "dataset's database, to group, join and aggregate: do two vendors share "
                            "a bank account, what share of invoices post at a weekend, which payments have no "
                            "invoice. With no sql it returns the schema: every table with its columns. Only "
                            "reading is possible: a statement that writes, attaches a file or sets a PRAGMA is "
                            "refused. At most 1,000 rows come back a call (default 100) and about 350,000 characters "
                            "in all (truncated says more matched). Each statement runs in a process of its own "
                            "with limits on memory (sorts and temporary tables included) and time, and one that "
                            "passes the time limit is stopped. Dates are text: YYYYMMDD in SAP tables (the "
                            "trial balance's As_At is YYYY-MM-DD), YYYY-MM-DD in Oracle tables."),
            "inputSchema": {"type": "object", "properties": {
                key: key_schema,
                "sql": {"type": "string", "maxLength": 20000,
                        "description": "One SELECT statement. Omit it to get the schema."},
                "limit": {"type": "integer", "description": "Max rows to return (default 100, max 1000)."},
                "leg": dict(_LEG, description=_LEG["description"] + (
                    " Queries that leg's own database instead of the package's representative one."))},
                "required": [key], "additionalProperties": False},
            "outputSchema": _out({"columns": {"type": "array"}, "returned": {"type": "integer"},
                                  "rows": {"type": "array", "items": {"type": "object"}},
                                  "schema": {"type": "object"}, "truncated": {"type": "string"},
                                  "timed_out": {"type": "boolean"}, "elapsed_ms": {"type": "integer"}}),
            "annotations": _hints(True, True),
        },
        {
            "name": "reproduce",
            "title": "Reproduce a dataset",
            "description": ("Make a package again and report the engine version and the SHA-256 file "
                            "hashes from its certificate. With the job_id of an earlier dataset it uses the "
                            "platform's Reproduce: free on the engine version of that job, and on "
                            "another engine version it counts as one new dataset on a metered plan. With a "
                            "config and seed it is a new dataset under the plan. The same seed and "
                            "configuration on the same engine version give identical tables, rows and "
                            "answer key; on another engine version they can come out as a different dataset."),
            "inputSchema": {"type": "object", "properties": {
                "job_id": {"type": "string", "description": "The job_id of an earlier dataset."},
                "config": {"type": "object", "description": "The config object to reproduce."},
                "seed": {"type": "integer"}},
                "additionalProperties": False},
            "outputSchema": _out({"job_id": {"type": "string"}, "status": {"type": "string"},
                                  "engine_version": {"type": "string"},
                                  "file_hashes": {"type": ["array", "null"]}}),
            "annotations": _hints(False, False),
        },
        {
            "name": "get_deliverable",
            "title": "Read a deliverable",
            "description": ("Return one of a dataset's documents: the executive brief (the whitepaper "
                            "with the reproducibility certificate), the forensic audit report, the financial "
                            "statements with their workpaper, the control results, the answer-key summary, the tax "
                            "filing, the realism report, a module manifest, one sheet of a source workbook, the "
                            "SQLite database file (kind database), or a multi-leg archive's brief. The reply "
                            "names the real files (PDF, XLSX, CSV, SQLite or text) "
                            "with their type and size; on the hosted connector each comes with a download link "
                            "that lasts one hour and works only for the account's own dataset. It also carries a "
                            "short preview: a PDF's text, cut at a paragraph or sentence with an offset for the "
                            "next part, or a table's first rows. kind 'list' (the default) names every document "
                            "this package holds, with its files. On a multi-leg package with no leg named, the "
                            "certificate and the answer key are the archive's, and other documents come from the "
                            "last leg, which the reply names. The forensic audit report, the SOX control matrix, "
                            "the financial statements and the whitepaper sit with the answer key. The tax "
                            "workbook and the treasury workbook are part of cash and the close, not extra cycles."),
            "inputSchema": {"type": "object", "properties": {
                key: key_schema,
                "kind": {"type": "string", "enum": list(DELIVERABLE_KINDS),
                         "description": "Which document. Default list."},
                "workbook": {"type": "string",
                             "description": "For kind workbook: the file name, as kind list names it."},
                "sheet": {"type": "string", "description": "For kind workbook: the sheet name."},
                "module": {"type": "string", "description": "For kind manifest: the module, e.g. P2P."},
                "limit": {"type": "integer",
                          "description": "Rows of a table (default 50, max 200)."},
                "offset": {"type": "integer",
                           "description": ("Where to start: a row for a table, a character for text "
                                           "(from next_offset).")},
                "leg": dict(_LEG, description=_LEG["description"] + (
                    " Most documents of a multi-leg package sit in each leg; with none named, the last leg."))},
                "required": [key], "additionalProperties": False},
            "outputSchema": _out({"kind": {"type": "string"}, "title": {"type": "string"},
                                  "format": {"type": "string"}, "leg": {"type": "string"},
                                  "files": {"type": "array", "items": {"type": "object", "properties": {
                                      "name": {"type": "string"}, "path": {"type": "string"},
                                      "type": {"type": "string"}, "size_bytes": {"type": "integer"},
                                      "url": {"type": "string"}, "expires_at": {"type": "string"}}}},
                                  "next_offset": {"type": "integer"},
                                  "documents": {"type": "array", "items": {"type": "object"}},
                                  "available": {"type": "array", "items": {"type": "object"}},
                                  "open_in_app": {"type": "string"}}),
            "annotations": _hints(True, True),
        },
    ]
    defs.extend(_WORLD_TOOLS)
    defs.extend(_fs_world_tools())
    for d in defs:
        d["annotations"] = dict(d["annotations"], title=d["title"])
    return defs


_WORLD_KEY = {"type": "string", "description": "A world:solve or world:grade key issued for this account."}
_WORLD_ID = {"type": "string", "description": "The world id returned when the world was created."}


def _world_tool(name, title, description, props, required):
    return {
        "name": name,
        "title": title,
        "description": description,
        "inputSchema": {"type": "object", "properties": props, "required": required,
                         "additionalProperties": False},
        "outputSchema": _out({"world_id": {"type": "string"}, "files": {"type": "array"},
                              "path": {"type": "string"}, "text": {"type": "string"},
                              "columns": {"type": "array"}, "rows": {"type": "array"},
                              "schema": {"type": "object"}, "table": {"type": "string"}}),
        "annotations": _hints(True, True),
    }


_WORLD_TOOLS = [
    _world_tool(
        "list_world_files", "List world files",
        "List the solver files of one world. Requires a world:solve key. Paths are under world/. "
        "Grader files are not listed.",
        {"key": _WORLD_KEY, "world_id": _WORLD_ID}, ["key", "world_id"]),
    _world_tool(
        "read_world_file", "Read a world file",
        "Read one solver file from a world. Requires a world:solve key. The path is relative to world/. "
        "A grader path is not opened.",
        {"key": _WORLD_KEY, "world_id": _WORLD_ID,
         "path": {"type": "string", "description": "Path under world/, such as tasks/W1/prompt.md."}},
        ["key", "world_id", "path"]),
    _world_tool(
        "read_world_table", "Read a world table",
        "Read rows from the solver view of the world ledger. Overlay journal lines are ordinary rows. "
        "Requires a world:solve key. Grader columns are not in this view.",
        {"key": _WORLD_KEY, "world_id": _WORLD_ID,
         "table": {"type": "string"},
         "limit": {"type": "integer"},
         "offset": {"type": "integer"}},
        ["key", "world_id", "table"]),
    _world_tool(
        "run_world_sql", "Query a world ledger",
        "Run one read-only SQL SELECT over the solver view of the world ledger. With no sql, the schema "
        "is returned. Requires a world:solve key. A statement that writes, attaches a file, or names the "
        "grader is refused.",
        {"key": _WORLD_KEY, "world_id": _WORLD_ID,
         "sql": {"type": "string", "maxLength": 20000},
         "limit": {"type": "integer"}},
        ["key", "world_id"]),
    _world_tool(
        "get_world_grader", "Read the world grader",
        "Read the grader for one world. Requires a world:grade key on a paid tier. A world:solve key is "
        "refused and no grader file is opened. With no path, the file names are returned under _grader/.",
        {"key": _WORLD_KEY, "world_id": _WORLD_ID,
         "path": {"type": "string", "description": "Optional path under the grader, such as tasks/W1/task.json."}},
        ["key", "world_id"]),
]



def _fs_world_tools():
    """The financial statements tool of a world, listed only while SCFO_WORLDS_FS is on (read from the environment,
    as the platform reads it: 1, true, yes or on), so with the flag off the catalog is the one above."""
    import os
    if str(os.environ.get("SCFO_WORLDS_FS") or "").strip().lower() not in ("1", "true", "yes", "on"):
        return []
    tool = _world_tool(
        "worlds_financial_statements", "Read a world's financial statements",
        "Read the financial statements of one world, compiled from its ledger: profit or loss, other "
        "comprehensive income, financial position, changes in equity and cash flows, with the tie-out of every "
        "invariant, the coverage list and the drafts notice. Requires a world:grade key on a paid tier (the "
        "statements show the task postings beside the base ledger, so a world:solve key is refused). Amounts are "
        "integer minor units. part summary (default) gives every statement; statement gives one; pack gives the "
        "whole pack (fs_pack.v2); lines gives one account's journal lines.",
        {"key": _WORLD_KEY, "world_id": _WORLD_ID,
         "framework": {"type": "string", "enum": ["ifrs", "ifrs18", "us_gaap", "both"],
                       "description": "ifrs (IAS 1), ifrs18 (IFRS 18 early adopted), us_gaap, or both with the "
                                      "framework bridge. Default the world's own framework."},
         "part": {"type": "string", "enum": ["summary", "statement", "pack", "lines"],
                  "description": "What to return. Default summary."},
         "statement": {"type": "string", "enum": ["sopl", "oci", "sofp", "soce", "socf"],
                       "description": "For part statement: which statement."},
         "account": {"type": "string", "description": "For part lines: the account whose journal lines to read."}},
        ["key", "world_id"])
    tool["outputSchema"] = _out({"world_id": {"type": "string"}, "framework": {"type": "string"},
                                 "status": {"type": "string"}, "currency": {"type": "string"},
                                 "statements": {"type": "object"}, "tieout": {"type": "object"},
                                 "coverage": {"type": "array"}, "drafts": {"type": "boolean"},
                                 "drafts_notice": {"type": "string"}, "rows": {"type": "array"},
                                 "lines": {"type": "array"}, "bridge": {"type": "object"}})
    return [tool]


TOOL_NAMES = tuple(d["name"] for d in tool_definitions())
