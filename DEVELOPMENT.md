# Local development

Install the pinned uv tool (`python -m pip install uv==0.10.0`) and run `uv sync --locked`. See [CONTRIBUTING.md](CONTRIBUTING.md).

Run API: `python api.py`. Run the existing UI separately: `streamlit run dashboard.py`. Local stdio MCP: `python mcp_server.py`.

Management routes under `/platform`, `/wiki`, `/conversations`, `/evaluation`, and knowledge-base document/rule writes check for a loopback client and local Host header. Keep the API bound to `127.0.0.1`. Do not expose these routes through a public tunnel. Existing read-only MCP tools are unchanged.

`wiki_data/knowledge.sqlite3` gains graph, feedback, adaptive trace and profile version tables lazily. `tasks.sqlite3` stores the task queue. Existing rows and databases are retained. The task worker runs locally, recovers interrupted tasks on API startup, and logs failures. SQLite, files and ChromaDB do not share a transaction; inspect failed tasks and retry after checking source and index state. Cancellation of a running operation is best effort: if it finishes before interruption, the task is recorded as succeeded.

Profiles use strict JSON or YAML schema validation. `profiles/blank.json` is a portable generic template. No credentials belong in profiles. Configuration versions are stored in SQLite; restoring one creates a new version. Existing per-knowledge-base rules remain readable.

Adaptive retrieval chooses a fixed plan from query features, falls back once when results are sparse, and records a trace. Approved Wiki claims are included only while their revision is current, their original chunk contains the evidence, and no revalidation flag is pending. Human-reviewed corrections have the same original-evidence check. Wikilinks are tracked separately from semantic relationships.

Focused checks: `python -m compileall -q api.py platform_api.py wiki_routes.py core dashboard.py platform_ui.py` and `python -m unittest tests/test_platform_core.py`. Later manual validation should proceed through API health, knowledge base selection, graph build, impact analysis, profile preview/apply/restore, feedback review, task retry, adaptive search, and UI pages. Model-backed Wiki compilation and reranking require their configured models and should be validated by the owner.
