import os
from pathlib import Path
from dataclasses import dataclass

# 项目根目录
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv('UKP_DATA_DIR') or str(BASE_DIR)).expanduser().resolve()

# 存储路径
DOCUMENTS_DIR = DATA_DIR / "documents"
VECTOR_DB_DIR = DATA_DIR / "vector_db"
MODELS_DIR = DATA_DIR / "models"
CACHE_DIR = MODELS_DIR / "huggingface"

# 模型缓存放在项目目录，避免占用 C 盘
os.environ["HF_HOME"] = str(CACHE_DIR)
os.environ["HF_HUB_CACHE"] = str(CACHE_DIR / "hub")

for directory in (
    DOCUMENTS_DIR,
    VECTOR_DB_DIR,
    MODELS_DIR,
    CACHE_DIR,
):
    directory.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class RAGConfig:
    # 知识库配置
    knowledge_base: str = "default"

    # 文本分块配置
    chunk_size: int = 500
    chunk_overlap: int = 100

    # 检索配置
    top_k: int = 5

    # 本地向量模型
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")

    # 大语言模型
    llm_model: str = "deepseek-flash"

    # 支持的文件类型
    supported_extensions: tuple[str, ...] = (
        ".txt",
        ".md",
        ".pdf",
        ".docx", ".xlsx", ".csv", ".json", ".html", ".htm",
    )


settings = RAGConfig()
