
# Universal Knowledge Platform (UKP)

A configurable, self-hosted knowledge infrastructure platform
for AI applications, enterprise knowledge management and
external AI agents.

![Version](https://img.shields.io/badge/version-1.0.0-blue)
![Python](https://img.shields.io/badge/Python-3.12-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-blue)
![Streamlit](https://img.shields.io/badge/Streamlit-Frontend-blue)
![Docker](https://img.shields.io/badge/Docker-Deployment-blue)
![MCP](https://img.shields.io/badge/MCP-Integration-blue)

## Overview

Universal Knowledge Platform is an independently developed
knowledge infrastructure project designed to support reusable,
configurable and domain-independent AI applications.

Unlike a conventional document-based RAG chatbot, UKP combines
knowledge retrieval, evidence-grounded generation, knowledge
governance, lifecycle management, configurable retrieval policies,
background tasks and external agent integration.

The platform is designed to accommodate different business
domains through knowledge bases and configurable profiles,
rather than hard-coded industry-specific logic.

![Workbench](docs/screenshots/01-workbench.png)

## Core Features

| Module | Capabilities |
|---|---|
| Knowledge Management | Multiple knowledge bases, document ingestion, metadata and incremental indexing |
| Hybrid Retrieval | Dense vector retrieval, BM25 keyword retrieval and Reciprocal Rank Fusion |
| Adaptive RAG | Evidence-aware retrieval strategy selection and configurable candidate limits |
| Intelligent Q&A | Evidence-grounded answers, citations, conversation history and insufficient-evidence handling |
| Chat Attachments | Temporary document processing without automatic ingestion into shared knowledge bases |
| Knowledge Wiki | Structured knowledge compilation and source-linked knowledge records |
| Knowledge Graph | Entity relationships, dependencies and knowledge impact analysis |
| Knowledge Governance | Human review, approval, conflict candidates and revalidation |
| Knowledge Lifecycle | Source fingerprinting, revision history, invalidation and restoration |
| Knowledge Profiles | Configurable retrieval policies, metadata filters, prompts and review rules |
| Retrieval Evaluation | Algorithm comparison using quality and latency metrics |
| Task Center | Background task execution, status tracking, retry and recovery |
| Access Control | Authentication, role-based access and knowledge-base permissions |
| Obsidian Integration | Vault registration, Markdown synchronization and export |
| MCP Integration | Scoped read-only knowledge access for external AI agents |
| Deployment | Windows service scripts, Docker and persistent storage |
| Backup and Recovery | Offline backups, checksum validation and restoration |

## System Architecture

```mermaid
flowchart TD
    User[User / Administrator] --> UI[Streamlit Workspace]
    Agent[External AI Agent] --> MCP[MCP Server]
    UI --> API[FastAPI Service]
    MCP --> API

    API --> AUTH[Authentication and Access Control]
    AUTH --> RAG[Retrieval and RAG Engine]
    AUTH --> GOV[Knowledge Governance]
    AUTH --> TASK[Background Task Center]

    RAG --> VECTOR[Dense Vector Retrieval]
    RAG --> BM25[BM25 Keyword Retrieval]
    VECTOR --> FUSION[RRF Fusion]
    BM25 --> FUSION
    FUSION --> ADAPT[Adaptive Retrieval]
    ADAPT --> LLM[Configured Language Model]

    GOV --> WIKI[Knowledge Wiki]
    GOV --> GRAPH[Knowledge Graph]
    GOV --> VERSION[Revision and Dependency Tracking]

    TASK --> INDEX[Incremental Indexing]
    TASK --> EVAL[Retrieval Evaluation]

    VECTOR --> CHROMA[(ChromaDB)]
    GOV --> SQLITE[(SQLite)]
    AUTH --> SQLITE
    TASK --> SQLITE
    INDEX --> DOCS[(Source Documents)]
```

## Retrieval Pipeline

```mermaid
flowchart LR
    Q[User Query] --> P[Knowledge Profile]
    P --> A[Strategy Selection]
    A --> V[Vector Search]
    A --> B[BM25 Search]
    V --> R[RRF Fusion]
    B --> R
    R --> E[Evidence Selection]
    E --> G[Grounded Generation]
    G --> C[Answer with Citations]
```

Supported retrieval modes:

- Vector retrieval
- Keyword retrieval
- Hybrid retrieval
- Adaptive retrieval
- Optional cross-encoder reranking

Retrieval can operate independently of a language model API.
An external model is required for generative question answering
and automatic knowledge compilation.

## Knowledge Lifecycle

```mermaid
flowchart LR
    D[Source Document] --> F[Fingerprint and Revision]
    F --> K[Knowledge Compilation]
    K --> R[Human Review]
    R --> A[Approved Knowledge]
    A --> G[Knowledge Graph]
    F --> U[Source Update]
    U --> I[Impact Analysis]
    I --> V[Revalidation]
    V --> A
```

Knowledge records are associated with source evidence and
revision history. Source changes can trigger invalidation and
dependency impact analysis.

Human review is used to distinguish approved knowledge from
unverified candidates.

## Technology Stack

| Layer | Technologies |
|---|---|
| Language | Python 3.12 |
| Frontend | Streamlit, Pandas, custom CSS |
| Backend | FastAPI, Uvicorn, Pydantic |
| AI Framework | LangChain |
| Vector Storage | ChromaDB |
| Structured Storage | SQLite |
| Embeddings | Multilingual Sentence Transformers |
| Keyword Retrieval | BM25, Jieba |
| Retrieval Fusion | Reciprocal Rank Fusion |
| Reranking | Optional Cross-Encoder |
| LLM | Configurable API, including DeepSeek |
| Knowledge Integration | Markdown, Obsidian |
| Agent Integration | Model Context Protocol |
| Deployment | Docker, Docker Compose, PowerShell |
| Testing | Python unittest, FastAPI TestClient |

## Product Demonstration

### Authentication

![Authentication](docs/screenshots/02-authentication.png)

### Knowledge Base Management

Document ingestion, indexing, metadata management and
knowledge base administration.

![Knowledge Management](docs/screenshots/03-knowledge-management.png)

### Evidence-Grounded Question Answering

The following example demonstrates source-grounded answering
when product-specific information conflicts with general policy.

The system identifies insufficient evidence instead of inventing
a rule for resolving the inconsistency.

![Intelligent Chat](docs/screenshots/04-intelligent-chat.png)

### Knowledge Retrieval

![Retrieval](docs/screenshots/05-hybrid-retrieval.png)

### Knowledge Graph

![Knowledge Graph](docs/screenshots/06-knowledge-graph.png)

### Knowledge Governance

![Governance](docs/screenshots/07-knowledge-governance.png)

### Retrieval Evaluation

![Evaluation](docs/screenshots/08b-retrieval-evaluation.png)

### Background Tasks

![Task Center](docs/screenshots/09-task-center.png)

### Knowledge Revision Management

![Knowledge Versions](docs/screenshots/11-knowledge-versions.png)

### Configurable Knowledge Profiles

![Knowledge Profile](docs/screenshots/12-knowledge-profile.png)

### External Agent Integration

UKP exposes scoped, read-only knowledge retrieval capabilities
through MCP.

The following screenshots demonstrate a ChatGPT integration
retrieving product information from the knowledge base.

![MCP Integration](docs/screenshots/13a-mcp-integration.png)

![MCP Query](docs/screenshots/13b-mcp-query-result.png)

### Docker Deployment

![Docker Deployment](docs/screenshots/10-docker-deployment.png)

## Retrieval Evaluation Results

The following results were obtained from a small demonstration
dataset containing four source documents and five evaluation
questions, with K set to 2.

| Mode | Recall@2 | Precision@2 | MRR | Hit Rate | NDCG@2 | Mean Latency |
|---|---:|---:|---:|---:|---:|---:|
| Vector | 1.00 | 0.70 | 1.00 | 1.00 | 1.00 | 91.99 ms |
| Keyword | 1.00 | 0.70 | 1.00 | 1.00 | 1.00 | 165.60 ms |
| Hybrid | 1.00 | 0.70 | 1.00 | 1.00 | 1.00 | 26.31 ms |
| Adaptive | 1.00 | 0.70 | 1.00 | 1.00 | 1.00 | 50.96 ms |

These results demonstrate the evaluation pipeline on a small
controlled corpus. They are not production-scale benchmarks.

All four retrieval modes achieved the same quality metrics in
this particular run. Latency measurements may be influenced by
model initialization, caching and the execution environment.

## Quick Start

### Requirements

- Python 3.12
- Windows PowerShell for local service scripts
- Docker and Docker Compose for container deployment
- Internet access for the initial embedding model download,
  unless a compatible model is already cached

### Local Installation

```powershell
git clone https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform.git
cd Universal-Knowledge-Platform

python -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install -r requirements.txt
```

Initialize the first administrator:

```powershell
python -m core.auth init-admin --username admin
```

Set a password when prompted. No default administrator
password is provided.

Start the platform:

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

Check services:

```powershell
powershell -ExecutionPolicy Bypass -File .\status.ps1
```

Stop services:

```powershell
powershell -ExecutionPolicy Bypass -File .\stop.ps1
```

### Local Service Endpoints

| Service | Address |
|---|---|
| Streamlit Workspace | http://127.0.0.1:8501 |
| FastAPI | http://127.0.0.1:8000 |
| API Documentation | http://127.0.0.1:8000/docs |
| Optional MCP HTTP | http://127.0.0.1:8001/mcp |

### Language Model Configuration

To enable generative question answering, configure the
appropriate model API credentials in the process environment.

For PowerShell:

```powershell
$env:DEEPSEEK_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "API Key" -AsSecureString)).Password
```

Restart the platform after configuring the environment.

Retrieval and document indexing can operate without a
paid language model API.

### Registration

Administrator-managed accounts are the default.

Optional self-registration can be enabled before starting
the platform:

```powershell
$env:UKP_REGISTRATION_MODE = "open"
```

New users receive restricted Viewer accounts and require
administrator-granted knowledge base access.

### Docker Deployment

```powershell
Copy-Item .env.docker.example .env.docker

docker compose --env-file .env.docker build

docker compose --env-file .env.docker run --rm --no-deps --entrypoint python knowledge -m core.auth init-admin --username admin

docker compose --env-file .env.docker up -d

docker compose --env-file .env.docker ps
```

Open:

http://127.0.0.1:18501

Docker uses an independent persistent data volume.
Existing Windows knowledge bases and user accounts are not
automatically migrated into the container.

The supplied Docker configuration binds the web interface
to the local host. API and MCP services remain internal to
the container.

See [DEPLOYMENT.md](DEPLOYMENT.md) for more details.

## MCP Integration

Initialize an administrator and issue a read-only service
credential scoped to a knowledge base:

```powershell
python -m core.auth issue-service --username admin --knowledge-base default
```

Set the returned credential as `MCP_API_TOKEN` in the
process environment before starting the platform.

The MCP service is optional. The platform can operate
independently without MCP credentials.

Remote integrations require additional secure connectivity
and appropriate client configuration.

Never commit service tokens or API credentials.

## Backup and Recovery

V1.0 uses offline backups rather than live database copying.

Stop all platform services and other data writers before
creating or restoring backups.

```powershell
python -m core.backup create
python -m core.backup list
python -m core.backup verify BACKUP_ID
python -m core.backup restore BACKUP_ID
```

Backups include source documents, structured knowledge data,
vector indexes and relevant application databases.

Recovery requires explicit local execution.

Restoration revokes existing sessions and service credentials.
Users must sign in again, and MCP credentials must be reissued.

## Testing and Validation

Run the isolated core regression suite:

```powershell
python acceptance_v1_final.py
```

Development validation completed:

- Python syntax checks
- Dependency consistency checks
- Six core regression tests passed
- Knowledge graph cycle protection
- Task idempotency and restart recovery
- Authentication and knowledge base access checks
- Offline file and SQLite database restoration
- Windows service startup and health checks
- Docker image build and container health checks
- Demonstration retrieval evaluation
- Evidence-grounded question answering

The project is a V1.0 engineering prototype.

Large-scale retrieval benchmarks, production security
assessment, complete end-to-end registration and attachment
validation, and container persistence testing remain areas
for further validation.

## Project Structure

```text
Universal-Knowledge-Platform/
├── core/                       # Knowledge infrastructure
│   ├── adaptive.py
│   ├── auth.py
│   ├── backup.py
│   ├── chat_attachments.py
│   ├── document_loader.py
│   ├── embeddings.py
│   ├── feedback.py
│   ├── keyword_index.py
│   ├── knowledge_graph.py
│   ├── profiles.py
│   ├── rag.py
│   ├── retriever.py
│   ├── rerank.py
│   ├── task_center.py
│   ├── vector_store.py
│   ├── wiki_engine.py
│   ├── wiki_governance.py
│   ├── wiki_sync.py
│   └── wiki_version.py
├── profiles/
│   └── blank.json
├── tests/
├── docs/
│   └── screenshots/
├── api.py
├── auth_api.py
├── dashboard.py
├── knowledge_api.py
├── knowledge_ui.py
├── platform_api.py
├── platform_ui.py
├── conversation_api.py
├── evaluation_api.py
├── workbench_ui.py
├── wiki_routes.py
├── mcp_server.py
├── ui_glass.py
├── docker_entrypoint.py
├── Dockerfile
├── compose.yaml
├── requirements.txt
├── requirements.docker.txt
├── acceptance_v1_final.py
├── start.ps1
├── status.ps1
├── stop.ps1
├── DEPLOYMENT.md
└── README.md
```

## Security Boundaries

- Authentication is required for protected application endpoints.
- Knowledge base access is scoped by user permissions.
- MCP credentials are intended for restricted read-only access.
- Credentials and runtime databases are excluded from the
  public repository.
- Temporary chat attachments are not automatically indexed
  into shared knowledge bases.
- External model providers may receive retrieved evidence
  and attachment text during generation.
- The default deployment is intended for local, single-instance
  operation rather than unrestricted public internet exposure.

A production deployment requires additional security review,
network protection, monitoring and operational controls.

## Future Directions

- Larger and more diverse retrieval evaluation datasets
- More comprehensive integration and security tests
- Improved multilingual retrieval and reranking
- Additional external knowledge connectors
- Distributed background processing
- Production deployment hardening

## 中文介绍

Universal Knowledge Platform（UKP）是一个独立开发的
通用智能知识基础设施平台。

项目以 RAG 知识检索与生成能力为基础，进一步实现知识编译、
知识图谱、知识审核、知识版本管理、依赖影响分析、自适应检索、
算法评估、后台任务管理、权限控制及 MCP 外部 Agent 接入。

系统支持通过知识库与 Knowledge Profile 配置适配不同业务场景，
而不是针对某个固定行业进行硬编码。

目前已完成 Windows 本地运行、Docker 镜像构建与健康检查、
核心回归测试、演示知识检索评估及实际问答验证。

## Author

Eamon Lu

Independent AI application and knowledge infrastructure project.

Version: V1.0.0
