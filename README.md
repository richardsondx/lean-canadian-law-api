# Lean Canadian Law API

Search the pinned federal formalization and run supported rule checks over
HTTP or MCP. The registry is generated from the model's Lean rule modules
and evaluates their formulas and typed conditions through Lean. Both
interfaces share the same catalogue and evaluator.

## Run locally

Install Git, Python 3.11 or later, uv, and Lean's elan toolchain manager.

```sh
uv sync --locked
./build.sh
uv run uvicorn service:app --host 127.0.0.1 --port 8000
```

The first build compiles the rule modules and can take several minutes.
If you already have a trusted checkout containing the pinned commit, pass
it to the build script with `./build.sh /path/to/lean-canadian-law`.

| Interface | Address |
| --- | --- |
| OpenAPI | `http://127.0.0.1:8000/docs` |
| MCP over Streamable HTTP | `http://127.0.0.1:8000/mcp` |
| MCP over stdio | `uv run --directory /absolute/path/to/lean-canadian-law-api python service.py` |

The MCP tools are `search_law`, `get_law_rule`, `evaluate_law`, and
`list_model_sources`. REST clients can start with
`GET /v1/rules?executable=true` or browse the full rule catalogue with
`GET /v1/rules`. Add `query`, `offset`, and `limit` to search and page
through either catalogue. `GET /v1/sources` lists pinned source modules and
semantic evidence. `GET /v1/rules/{key}` returns the rule's check metadata.

Send `key`, `check`, and `facts` to `POST /v1/evaluate`. Use the
check IDs returned by the catalogue. Formula arguments and results use
exact fractions with integer strings.

```json
{
  "key": "CaLaw.Rules.GstHstCredit:ITA-122.5-1-AI",
  "check": "formula",
  "facts": {
    "inc": {"num": "8500", "den": "1"},
    "incQR": {"num": "23500", "den": "1"}
  }
}
```

Typed condition checks use the case type listed in the rule metadata.
Supply all listed case fields. Lean's derived JSON representation uses
constructor names for cases with no arguments and tagged objects for
constructors with arguments. For a check with the single required
field `value`, pass the underlying input inside that field.

An evaluation returns the pinned model revision, the statutory provision
and quotation encoded on the rule, and one of `evaluated`, `needs_facts`,
`invalid_facts`, or `unsupported`. A result describes the selected
formula or condition. Questions spanning multiple provisions, legal
interpretations, dates, or factual determinations can require further
analysis. `model-revision` pins the formalization commit for reproducibility.

Executable coverage includes the common typed Rule representations.
Other Lean artifacts and semantic evidence are discoverable through
the source index. Custom evaluators outside the common Rule interface
can be added with additional adapters.

Run `uv run python smoke.py` against the local server to check REST and MCP
against the same Income Tax Act, Criminal Code, and Excise Tax Act checks.

The source index covers the federal model repository pinned here. Separately maintained provincial
and municipal repositories need their own registered snapshots.

This configuration listens locally. For remote deployment, put the
service behind your HTTPS and access-control infrastructure.

For browser forms served from other origins, set `LAW_API_FORM_ORIGINS` to
a comma-separated list of allowed origins.
