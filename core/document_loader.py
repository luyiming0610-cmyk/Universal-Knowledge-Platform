from pathlib import Path
import hashlib
import json

from config import DOCUMENTS_DIR, settings

from langchain_core.documents import Document
from pypdf import PdfReader
from core.structured_loader import parse


SYSTEM_METADATA_FIELDS = {
    "source",
    "filename",
    "file_type",
    "knowledge_base",
    "document_id",
    "content_hash",
    "page",
    "start_index",
    "chunk_id",
    "chunk_index",
    "chunk_length",
    "origin",
    "wiki_claim_id",
    "wiki_version",
    "curated_id",
    "evidence",
}


def is_metadata_sidecar(path):
    return Path(path).name.casefold().endswith(
        ".metadata.json"
    )


def load_documents(
    directory: Path = DOCUMENTS_DIR,
    knowledge_base: str = settings.knowledge_base,
) -> list[Document]:

    directory = Path(directory).resolve()

    if not directory.is_dir():
        raise FileNotFoundError(directory)

    documents = []

    for path in sorted(directory.rglob("*")):

        if (
            not path.is_file()
            or path.is_symlink()
            or is_metadata_sidecar(path)
            or not path.resolve().is_relative_to(directory)
        ):
            continue

        extension = path.suffix.lower()

        if extension not in settings.supported_extensions:
            continue

        source = path.relative_to(directory).as_posix()

        document_id = hashlib.sha256(
            f"{knowledge_base}:{source}".encode("utf-8")
        ).hexdigest()

        metadata = {
            "source": source,
            "filename": path.name,
            "file_type": extension,
            "knowledge_base": knowledge_base,
            "document_id": document_id,
            "content_hash": hashlib.sha256(
                path.read_bytes()
            ).hexdigest(),
        }
        sidecar = path.with_name(path.name + ".metadata.json")
        if sidecar.exists():

            if sidecar.is_symlink():
                raise ValueError(
                    "不允许符号链接元数据文件"
                )

            custom = json.loads(
                sidecar.read_text(encoding="utf-8")
            )

            if not isinstance(custom, dict):
                raise ValueError(
                    "元数据必须是JSON对象"
                )

            if set(custom) & SYSTEM_METADATA_FIELDS:
                raise ValueError(
                    "自定义元数据不能覆盖系统字段"
                )

            if any(
                not isinstance(v, (str, int, float, bool))
                for v in custom.values()
            ):
                raise ValueError(
                    "不支持的元数据值类型"
                )

            metadata.update(custom)

        file_documents = []

        try:
            if extension in (".txt", ".md"):

                content = path.read_text(
                    encoding="utf-8-sig"
                ).strip()

                if content:
                    file_documents.append(
                        Document(
                            page_content=content,
                            metadata=metadata.copy(),
                        )
                    )

            elif extension == ".pdf":

                reader = PdfReader(str(path))

                for page_number, page in enumerate(
                    reader.pages,
                    start=1,
                ):

                    content = (
                        page.extract_text() or ""
                    ).strip()

                    if content:
                        file_documents.append(
                            Document(
                                page_content=content,
                                metadata={
                                    **metadata,
                                    "page": page_number,
                                },
                            )
                        )

            elif extension in {".docx", ".xlsx", ".csv", ".json", ".html", ".htm"}:
                for text, structure in parse(path):
                    if text.strip():
                        file_documents.append(Document(page_content=text, metadata={**metadata, **structure}))


            if not file_documents:
                print(f"[跳过空文档] {source}")
                continue

            documents.extend(file_documents)

            print(f"[读取成功] {source}")

        except Exception as exc:
            raise RuntimeError(
                f"文档读取失败：{source}"
            ) from exc

    return documents
