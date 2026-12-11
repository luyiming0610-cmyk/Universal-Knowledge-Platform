# Universal Knowledge Platform

## Architecture

A standalone knowledge infrastructure platform.

- FastAPI
- Streamlit
- SQLite
- ChromaDB
- Adaptive RAG
- Wiki and knowledge lifecycle
- Knowledge graph
- Knowledge Profile
- Authentication and scoped authorization
- Optional MCP integration

## Docker deployment

Copy `.env.docker.example` to `.env.docker`.

Build:

```powershell
docker compose --env-file .env.docker build
```

Initialize the first administrator:

```powershell
docker compose --env-file .env.docker run --rm --no-deps --entrypoint python knowledge -m core.auth init-admin --username admin
```

Start:

```powershell
docker compose --env-file .env.docker up -d
```

Workspace:

http://127.0.0.1:18501

Check services:

```powershell
docker compose --env-file .env.docker ps
docker compose --env-file .env.docker logs --tail 100
```

Stop:

```powershell
docker compose --env-file .env.docker stop
```

## Persistent data

Docker uses a dedicated named volume mounted at `/data`.

The Windows knowledge bases and databases are not
automatically copied into this volume.

Do not run `docker compose down -v` unless you intend
to permanently delete container-managed data.

## Offline backup

Stop the platform first:

```powershell
docker compose --env-file .env.docker stop
docker compose --env-file .env.docker run --rm --no-deps --entrypoint python knowledge -m core.backup create
```

List backups:

```powershell
docker compose --env-file .env.docker run --rm --no-deps --entrypoint python knowledge -m core.backup list
```

Backups are stored in `/data/backups`.
Export backup copies outside Docker for disaster recovery.

## Security

The UI port is bound to the local host only.

API and optional MCP services remain internal to
the container.

Public deployment requires a separate secure ingress
configuration, TLS and access controls.

MCP credentials must be issued by the administrator
of this deployment.

This container configuration does not expose MCP
directly to external clients.

Open registration is optional and disabled by default.

## Model configuration

The application can operate without an LLM key for
document indexing and retrieval.

LLM configuration is required for generation and
knowledge compilation.

The embedding model may need to be downloaded during
the first indexing or retrieval operation.

Models are cached in the persistent data volume.
