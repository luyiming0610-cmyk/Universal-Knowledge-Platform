# Universal Knowledge Platform (UKP)

**English** | [简体中文](README.zh-CN.md)

Self-hosted RAG workbench with knowledge lifecycle governance and MCP tool access.

[![Release](https://img.shields.io/github/v/release/luyiming0610-cmyk/Universal-Knowledge-Platform)](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/releases)
[![License](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Engineering CI](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/ci.yml)
[![Container CI](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/container.yml/badge.svg?branch=main)](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/container.yml)
[![Model Benchmark](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/benchmark.yml/badge.svg?branch=main)](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/benchmark.yml)

**Version:** V1.2.0 — retrieval reliability and public benchmark evidence. See [Releases](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/releases) for published tags. Claim-level verification is not implemented yet.

![V1.1.0 workbench with the public synthetic corpus](docs/screenshots/01-workbench.png)

*Actual V1.1.0 workbench, isolated demo knowledge base: 20 synthetic documents and 26 indexed chunks. No live customer data or LLM credentials are required.*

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
    G --> W[Approved Wiki evidence]
    W --> F
    AUTH --> P[Scoped audit and privacy controls]
    P --> S
    V --> C[(ChromaDB)]
    AUTH --> G[Human-reviewed knowledge records]
    G --> S[(SQLite: revisions and dependencies)]
```

- **Query-Aware Hybrid Retrieval & Rule Routing:** a regular expression detects identifiers, email addresses and long numbers for keyword-first routing. Short queries increase the keyword weight; other queries use a higher vector weight. Sparse keyword results can trigger one bounded vector fallback. RRF combines rankings, and cross-encoder reranking is optional. This is a rule-driven approach, not a learned confidence model.
- **Human-reviewed knowledge lifecycle management:** source-linked knowledge records, manual review, revision history and dependency invalidation markers. Approved Wiki evidence is mapped back to the source chunks before retrieval fusion.
- **Citation-checked RAG and MCP:** context-constrained generation, citation ID checks, refusal when retrieval produces no evidence, and scoped read-only MCP tools for external applications. Retrieval does not require a generative LLM API.

## External evaluation | V1.2.0

**MIRACL-zh closed-pool benchmark:** 240 queries (120 development / 60 validation / 60 holdout), 55,129 passages, five production retrieval modes, **1,200/1,200 successful records**, zero execution failures. The shared pool combines all 15,243 unique train/dev judged document IDs with a fixed 40,000-passage background sample, deduplicated. No generative LLM calls were made.

| Mode | nDCG@10 | MRR@10 | Recall@100 | Mean ms | P95 ms |
|---|---:|---:|---:|---:|---:|
| Vector | 0.4673 | 0.4617 | 0.8917 | 285.49 | 299.22 |
| BM25 | 0.3072 | 0.3051 | 0.7691 | 31,605.49 | 32,049.58 |
| Hybrid RRF | 0.4509 | 0.4308 | 0.9589 | 31,673.96 | 32,222.35 |
| Hybrid + Rerank | 0.7470 | 0.7450 | 0.9589 | 35,757.00 | 36,892.23 |
| Query-Aware | 0.4499 | 0.4383 | 0.9497 | 31,817.61 | 32,435.58 |

![MIRACL-zh retrieval quality](docs/screenshots/17-miracl-retrieval-quality.png)

![MIRACL-zh warm-query CPU latency](docs/screenshots/18-miracl-retrieval-latency.png)

![MIRACL-zh quality and latency trade-off](docs/screenshots/19-miracl-quality-latency-tradeoff.png)

- **Recall versus ranking:** Hybrid RRF improved Recall@100 over Vector by +0.0672 (paired 95% CI [+0.0327, +0.1028]); its nDCG@10 difference of -0.0164 has a CI spanning zero [-0.0609, +0.0275]. The current fusion is not uniformly better at top ranks.
- **Optional reranking:** Hybrid + Rerank achieved nDCG@10 0.7470 overall and 0.7572 on holdout. Its mean end-to-end increment over Hybrid RRF is 4.083 s, not an isolated reranker timing. Reranking remains opt-in.
- **Known bottlenecks:** BM25 averages 31.6 s on this Windows CPU run. The lexical filter re-tokenizes the corpus during queries; the next version will profile and optimize that path without changing the ranking contract. Actual runtime routing branch counts were not recorded.
- **Boundaries:** The holdout shares a candidate pool containing its judged documents. One successful BM25 query returned 77 documents, not 100; its list is preserved without padding. This is not the official full-corpus MIRACL leaderboard result. The separate 393-query BM25 anchor remains unreproduced. Neither answer correctness nor claim-level evidence support was measured.

**Public evidence:** [archive and provenance](benchmarks/results/v1.2.0-miracl-zh-p104r2/README.md) · [formal report](benchmarks/results/v1.2.0-miracl-zh-p104r2/report.md) · [metrics and confidence intervals](benchmarks/results/v1.2.0-miracl-zh-p104r2/metrics.json) · [all 1,200 rankings](benchmarks/results/v1.2.0-miracl-zh-p104r2/per_case_results.jsonl) · [offline analysis](benchmarks/results/v1.2.0-miracl-zh-p104r2/offline-analysis/report.md) · [reproduction and limitations](docs/V1.2_EXTERNAL_BENCHMARK.md).

```sh
python scripts/verify_miracl_publication.py
python scripts/plot_miracl_publication.py
```

Both commands operate on saved public results and require no inference or network. The historical frozen index and private runtime are not distributed. Latency is warm-cache, single-process and machine-specific; the published ranking and metric artifacts are independently verifiable.


<details>
<summary>Historical V1.1.0 internal evaluation (80 synthetic questions)</summary>

## Reproducible internal evaluation

The V1 five-question demo was not reproducible from its release because its corpus was not published. V1.1.0 establishes a separate, frozen internal baseline: 20 synthetic documents, 26 chunks, 80 questions (40 development / 12 validation / 28 holdout), including 13 unanswerable cases. Retrieval quality excludes those 13 cases; latency includes all 80. The corpus and labels were constructed together, with no independent blind review. All modes search the same corpus.

**Final release benchmark:** [`7d1dbcb`](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/commit/7d1dbcb967a4ea584b3059e3ad6e15a347a2c2f9), [Linux CPU Model Benchmark #3](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/runs/49509613575), locked Python dependencies and model revisions. The earlier Windows run is retained separately. No generated QA was run in this CI experiment.

| Mode | Recall@5 | Full evidence@5 | MRR@5 | nDCG@5 | P95 ms |
|---|---:|---:|---:|---:|---:|
| Vector | 0.9627 | 0.9104 | 0.8368 | 0.8616 | 14.05 |
| BM25 | 0.9925 | 0.9851 | 0.9627 | 0.9652 | 10.76 |
| Hybrid RRF | 0.9925 | 0.9851 | 0.9403 | 0.9487 | 26.28 |
| Hybrid + Rerank | 1.0000 | 1.0000 | 0.9701 | 0.9736 | 1262.21 |
| Query-Aware | 0.9925 | 0.9851 | 0.9179 | 0.9326 | 33.49 |

![Retrieval quality at K=5](docs/screenshots/14-retrieval-quality.png)

![Retrieval P95 latency on a logarithmic scale](docs/screenshots/15-retrieval-latency.png)

### Engineering trade-offs and failure analysis

- **Sparse retrieval is a strong baseline.** BM25 MRR@5 (0.9627) exceeds Hybrid RRF (0.9403) and Query-Aware (0.9179). Hit@1 is 92.54%, 88.06%, and 83.58%, respectively. The synthetic corpus contains identifier-heavy product specifications and exact policy terms. A plausible explanation is that equal-weight RRF (k=60) introduces dense candidates that sometimes displace lexical first hits. This is a hypothesis, not a causal finding: V1.3 will test RRF k, channel weights and candidate counts using development/validation splits, preserving holdout.
- **Quality versus latency.** Cross-encoder reranking achieved 100.00% Recall@5 and 100.00% full evidence, with MRR@5 0.9701. Its P95 was 1262.21 ms versus BM25 10.76 ms and Hybrid RRF 26.28 ms (about 117x and 48x). On holdout it did not improve MRR over BM25 or hybrid. Keep the cross-encoder opt-in for queries/workloads that need its coverage rather than enabling it universally.

The locked Linux and historical Windows experiments reproduced the reported retrieval quality values; latency is machine-specific and excludes indexing/generation. No blanket superiority or real-world production performance claim is supported.

### Refusal and citation limitations

The historical Windows QA run (`654533b`) used the same frozen dataset and an external LLM. Holdout contains 24 answerable and only 4 unanswerable questions. These are application refusal statuses, not semantic answer accuracy.

| Mode | Correct refusals (of 4) | False refusal (of 24) | Citation-ID gate pass |
|---|---:|---:|---:|
| Vector | 1/4 (25%) | 0% | 100% |
| BM25 | 1/4 (25%) | 0% | 100% |
| Hybrid RRF | 1/4 (25%) | 0% | 100% |
| Hybrid + Rerank | 2/4 (50%) | 0% | 100% |
| Query-Aware | 0/4 (0%) | 0% | 100% |

![Correct refusal counts from historical local QA](docs/screenshots/16-refusal-evaluation.png)

Valid citation IDs do not establish factual support. Query-Aware refused none of the four unanswerable holdout questions; no semantic answer accuracy or unsupported-answer rate was measured. V1.3 will investigate evidence sufficiency, claim-level checking and calibration on more varied data.

**Evidence and reproduction:** [final CI report](benchmarks/results/v1.1.0-linux-ci/report.md) · [manifest](benchmarks/results/v1.1.0-linux-ci/manifest.json) · [metrics and confidence intervals](benchmarks/results/v1.1.0-linux-ci/metrics.json) · [failed cases](benchmarks/results/v1.1.0-linux-ci/failed_cases.json) · [per-case results](benchmarks/results/v1.1.0-linux-ci/per_case_results.jsonl) · [model lock](benchmarks/model-lock.json) · [historical local QA](benchmarks/results/p0-c-local/report.md) · [reproduction guide](benchmarks/README.md).

```powershell
uv run --no-sync python scripts/reproduce_eval.py --suite all --model-lock benchmarks/model-lock.json
python scripts/plot_benchmark.py
```

The figure script reads the two archived `metrics.json` files and does not rerun inference. The retrieval reproduction command uses real models and does not enable paid generative QA.

</details>

## Engineering validation

- V1.2 baseline: 74 regression tests and 7 standalone P104 hardening checks passed locally before archival. The prior V1.1.0 release CI validated 40 regression tests.
- Default-deny route policies, cross-knowledge-base and read-only MCP restrictions, request-body limits, cycle detection and deterministic ranking were tested.
- Docker image build, health checks and administrator account persistence across container recreation passed; this is not a comprehensive disaster-recovery test.
- On the fixed mocked Wiki fixture, batched evidence lookup preserved 10 records and 6 mapped chunks while reducing collection reads from 24 to 2 (91.7%). The fixture timings were 5.239 ms vs 5.373 ms; this is not a measured real ChromaDB speedup.
- Privacy inventory, retention and explicit offline purge are documented in [PRIVACY.md](docs/PRIVACY.md). No automatic deletion of legacy user content occurs.

[Engineering CI](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/runs/49500454477) · [Container CI](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/runs/49500454442) · [Model Benchmark](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/runs/49509613575) — historical V1.1.0 release evidence (not a new V1.2 CI run).

## Current limitations

- Currently validates citation IDs only; claim-level verification is planned for V1.3. A valid citation ID is not proof that its source supports a statement.
- Rule routing and evidence fusion are not learned confidence estimation. Retrieval can return irrelevant text, even for an unanswerable query.
- Knowledge lifecycle management is human-reviewed. SQLite and ChromaDB do not share an atomic transaction; index consistency under failures is a future engineering focus.
- The system is a single-instance engineering prototype for local or self-hosted use. No production security audit or full-corpus generalization claim has been made.
- Generation and knowledge extraction send configured context to an external model provider if one is used. See [data inventory, retention and offline purge](docs/PRIVACY.md) for the current privacy controls and their limitations.

## Quick start

Python 3.12 is required. Initial embedding model use requires a download or a compatible local cache.

```powershell
git clone --branch v1.2.0 https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform.git
cd Universal-Knowledge-Platform
python -m pip install uv==0.10.0
uv sync --locked
.\.venv\Scripts\Activate.ps1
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

Multi-format document ingestion, temporary chat attachments, conversations, human-reviewed Wiki, entity relationships, version history, Knowledge Profiles, feedback, Obsidian synchronization, background tasks, and offline backup/restore remain available.

<details>
<summary>Historical V1.0 interface examples (not V1.1 benchmark evidence)</summary>

[Chat and source citations](docs/screenshots/04-intelligent-chat.png) · [Knowledge graph](docs/screenshots/06-knowledge-graph.png) · [Knowledge governance](docs/screenshots/07-knowledge-governance.png).

The complete original screenshot collection, including the old evaluation and Docker screenshots, remains available under the versioned [V1.0.0 tag](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/tree/v1.0.0/docs/screenshots). These historical screenshots are not current performance or security evidence.

</details>

## Roadmap

- **V1.1.0 — released:** reproducible evaluation, locked dependencies, CI, privacy and access-control hardening.
- **V1.2.0:** frozen MIRACL-zh closed-pool retrieval baseline, BM25 pagination hardening, offline metrics and publication evidence. Full-corpus BM25 anchor remains outstanding.
- **V1.3 — planned:** retrieval observability and performance, controlled fusion/routing ablations, evidence verification and refusal threshold evaluation.
- **V1.4 — planned:** adaptive reranking and candidate depth, claim revalidation on document changes.
- **V2.0 — planned:** incremental index consistency, invalidation propagation and failure recovery.

## 中文介绍

UKP 是支持知识生命周期治理与 MCP 工具接入的自托管 RAG 工作台。核心能力是基于查询特征的混合检索与规则路由、人工审核的知识版本与依赖管理、来源编号校验问答。V1.2 新增 55,129 段候选池、240 条 MIRACL 中文查询、五种检索策略的 1,200 条外部闭池实验记录；不是官方全语料排行榜。当前为单实例工程原型，引用检查只验证编号，不代表事实已经得到语义验证。

## License

UKP source code is provided under [Apache-2.0](LICENSE). External models and third-party packages retain their own licenses. See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
