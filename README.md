# Universal Knowledge Platform (UKP)

Self-hosted RAG workbench with knowledge lifecycle governance and MCP tool access.

[![Engineering CI](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/ci.yml)
[![Container CI](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/container.yml/badge.svg)](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/container.yml)

**Development status:** V1.1 hardening in progress. The last published release is V1.0.0. Workflow badges report GitHub's actual status; they are not a release assertion.

## Problem

Document Q&A needs exact identifier lookup as well as semantic retrieval. Users also need to trace a retrieved answer to source text, review extracted knowledge, and manage the effects of changing documents.

## Architecture and approach

```mermaid
flowchart TD
    UI[Streamlit workbench] --> API[FastAPI]
    MCP[Read-only MCP tools] --> API
    API --> AUTH[Access policies and knowledge-base grants]
    AUTH --> R[Query-aware retrieval]
    R --> V[Dense vector search]
    R --> B[BM25 keyword search]
    V --> F[RRF and optional cross-encoder]
    B --> F
    F --> Q[Citation-checked Q&A]
    V --> C[(ChromaDB)]
    AUTH --> G[Human-reviewed knowledge records]
    G --> S[(SQLite: revisions and dependencies)]
```

- **Query-Aware Hybrid Retrieval & Rule Routing:** a regular expression detects identifiers, email addresses and long numbers for keyword-first routing. Short queries increase the keyword weight; other queries use a higher vector weight. Sparse keyword results can trigger one bounded vector fallback. RRF combines rankings, and cross-encoder reranking is optional. This is a rule-driven approach, not a learned confidence model.
- **Human-reviewed knowledge lifecycle management:** source-linked knowledge records, manual review, revision history and dependency invalidation markers. Approved Wiki evidence is mapped back to the source chunks before retrieval fusion.
- **Citation-checked RAG and MCP:** context-constrained generation, citation ID checks, refusal when retrieval produces no evidence, and scoped read-only MCP tools for external applications. Retrieval does not require a generative LLM API.

## Reproducible evaluation

The original V1 evaluation used four documents and five questions. The original corpus was not published with that release, all reported retrieval modes tied on the quality metrics, and the latency measurements were from a local demonstration. See the [original release](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/releases/tag/v1.0.0) for the historical results, not a comparative benchmark.

The V1.1 benchmark includes a new synthetic 20-document corpus and 80 questions (40 development, 12 validation, 28 holdout), with 13 unanswerable cases. These are internally constructed, same-distribution data without independent blinded review, not an external generalization test. The original V1 source documents remain unavailable in the release repository.

```powershell
python scripts/reproduce_eval.py --validate-only
python scripts/reproduce_eval.py --suite smoke
python scripts/reproduce_eval.py --suite all
```

See [benchmark protocol and metrics](benchmarks/README.md). Real model results will be published after a completed run; no new quality or latency figure is asserted yet. CI smoke uses deterministic test doubles; full evaluation uses actual CPU embedding and Cross-Encoder models. Optional `--qa` runs actual application refusal/citation-ID checks on the holdout; claim-level verification remains planned for V1.2.

The V1/P0-B Wiki comparison on a fixed mocked collection fixture preserved output (10 Wiki records, 6 mapped chunks) and reduced collection reads from 24 to 2 (91.7% fewer). Fixture timings were 5.239 ms vs 5.373 ms: this demonstrates fewer calls, **not** measured real ChromaDB latency improvement.

## Current limitations

- Currently validates citation IDs only; claim-level verification is planned for V1.2. A valid citation ID is not proof that its source supports a statement.
- Rule routing and evidence fusion are not learned confidence estimation. Retrieval can return irrelevant text, even for an unanswerable query.
- Knowledge lifecycle management is human-reviewed. SQLite and ChromaDB do not share an atomic transaction; index consistency under failures is a future engineering focus.
- The system is a single-instance engineering prototype for local or self-hosted use. No production security audit or external-corpus generalization claim has been made.
- Generation and knowledge extraction send configured context to an external model provider if one is used. See [data inventory, retention and offline purge](docs/PRIVACY.md) for the current privacy controls and their limitations.

## Quick start

Python 3.12 is required. Initial embedding model use requires a download or a compatible local cache.

```powershell
git clone https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform.git
cd Universal-Knowledge-Platform
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m core.auth init-admin --username admin
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

No default administrator password is provided. The local workbench runs on `http://127.0.0.1:8501`; API documentation is at `http://127.0.0.1:8000/docs`. Use `status.ps1` and `stop.ps1` to inspect and stop services. For Docker, persistent volumes and offline backup instructions, see [DEPLOYMENT.md](DEPLOYMENT.md).

Set the configured LLM provider credentials in the process environment only when generation is required. Do not commit credentials, runtime databases or private knowledge documents.

## MCP tools

Initialize an administrator, then issue a scoped service credential:

```powershell
python -m core.auth issue-service --username admin --knowledge-base default
```

Set `MCP_API_TOKEN` in the environment before starting the service. The MCP tools are `list_knowledge_bases` and `search_knowledge`. Remote use requires secure connectivity and appropriate client configuration.

## Tests

```powershell
python acceptance_v1_final.py
```

Run CI tests in an isolated `UKP_DATA_DIR`, not in a personal knowledge directory. See the workflow definitions for the exact commands and check scope. Model evaluation is not implied by the offline regression suite.

## Other built-in features

<details>
<summary>Document management, conversations, profiles, background tasks and backups</summary>

- Multi-format document ingestion, metadata and knowledge-base filtering.
- Temporary chat attachments and conversation history.
- Knowledge Wiki, entity relationships, feedback and configurable Knowledge Profiles.
- Obsidian synchronization, task recovery and offline backup/restore.
- Streamlit management workbench and Docker deployment.

![Workbench](docs/screenshots/01-workbench.png)

</details>

## Roadmap

V1.1: reproducible evaluation, engineering CI, privacy and access-control hardening. V1.2: retrieval experiments and claim-level citation verification. V2.0: incremental index consistency and invalidation propagation. No additional feature areas are in scope for V1.1.

## 中文介绍

UKP 是支持知识生命周期治理与 MCP 工具接入的自托管 RAG 工作台。核心能力是基于查询特征的混合检索与规则路由、人工审核的知识版本与依赖管理、来源编号校验问答。当前为单实例工程原型，引用检查只验证编号，不代表事实已经得到语义验证。
