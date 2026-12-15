FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PIP_NO_CACHE_DIR=1
ENV UKP_DATA_DIR=/data
ENV UKP_VAULT_ROOTS=/vaults
ENV TOKENIZERS_PARALLELISM=false

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgomp1 \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.docker.txt /app/

RUN python -m pip install --upgrade pip && \
    python -m pip install "torch==2.15.0" \
    --index-url https://download.pytorch.org/whl/cpu && \
    python -m pip install -r requirements.docker.txt

COPY core/ /app/core/
COPY profiles/ /app/profiles/

COPY api.py auth_api.py config.py /app/
COPY conversation_api.py evaluation_api.py /app/
COPY knowledge_api.py platform_api.py wiki_routes.py /app/
COPY dashboard.py knowledge_ui.py workbench_ui.py /app/
COPY platform_ui.py ui_glass.py mcp_server.py /app/
COPY docker_entrypoint.py /app/
COPY scripts/privacy_admin.py /app/scripts/

RUN useradd --create-home --uid 10001 knowledge && \
    mkdir -p /data /vaults && \
    chown -R knowledge:knowledge /data /app /vaults

USER knowledge

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s \
  CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health', timeout=3); u.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=3)"

ENTRYPOINT ["python", "/app/docker_entrypoint.py"]
