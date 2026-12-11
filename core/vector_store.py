import hashlib
from functools import lru_cache

from config import VECTOR_DB_DIR, settings
from core.embeddings import get_embeddings

from langchain_chroma import Chroma
from langchain_core.documents import Document


def collection_name_for(knowledge_base: str):
    identity = (
        f"{knowledge_base}:{settings.embedding_model}"
    )

    return "kb_" + hashlib.sha256(
        identity.encode("utf-8")
    ).hexdigest()[:24]


@lru_cache(maxsize=16)
def get_vector_store(
    knowledge_base: str = settings.knowledge_base,
):

    collection_name = collection_name_for(knowledge_base)

    return Chroma(
        collection_name=collection_name,
        persist_directory=str(VECTOR_DB_DIR),
        embedding_function=get_embeddings(),
    )


def sync_documents(
    chunks: list[Document],
    knowledge_base: str = settings.knowledge_base,
) -> dict:

    if not chunks:
        raise ValueError("不能使用空文档覆盖知识库")

    if any(
        chunk.metadata.get("knowledge_base") != knowledge_base
        for chunk in chunks
    ):
        raise ValueError("文档与目标知识库不匹配")

    db = get_vector_store(knowledge_base)

    existing = db.get(include=["metadatas"])
    existing_ids = set(existing["ids"])

    incoming = {
        chunk.metadata["chunk_id"]: chunk
        for chunk in chunks
    }

    incoming_ids = set(incoming)

    added_ids = incoming_ids - existing_ids
    removed_ids = existing_ids - incoming_ids
    unchanged_ids = incoming_ids & existing_ids

    existing_metadata = dict(zip(existing["ids"], existing.get("metadatas") or []))
    changed_metadata_ids = sorted(i for i in unchanged_ids if existing_metadata[i] != incoming[i].metadata)
    if changed_metadata_ids:
        db._collection.update(ids=changed_metadata_ids, metadatas=[incoming[i].metadata for i in changed_metadata_ids])

    # 写入新增或修改后的文本块
    if added_ids:

        ids = sorted(added_ids)

        db.add_documents(
            documents=[incoming[i] for i in ids],
            ids=ids,
        )

    # 清除已经删除或更新的旧文本块
    if removed_ids:

        db.delete(ids=sorted(removed_ids))

    from core.keyword_index import invalidate
    invalidate(knowledge_base)
    return {
        "knowledge_base": knowledge_base,
        "added": len(added_ids),
        "removed": len(removed_ids),
        "unchanged": len(unchanged_ids),
        "metadata_updated": len(changed_metadata_ids),
        "total": len(db.get(include=[])["ids"]),
    }
