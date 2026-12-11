import hashlib

from config import settings

from langchain_core.documents import Document
from langchain_text_splitters import (
    RecursiveCharacterTextSplitter,
)


def split_documents(
    documents: list[Document],
) -> list[Document]:

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
        length_function=len,
        add_start_index=True,
        separators=[
            "\n\n",
            "\n",
            "。",
            "！",
            "？",
            "；",
            " ",
            "",
        ],
    )

    chunks = splitter.split_documents(documents)

    for index, chunk in enumerate(chunks):

        metadata = chunk.metadata

        identity = (
            f"{metadata['document_id']}:"
            f"{metadata['content_hash']}:"
            f"{metadata.get('page', 0)}:"
            f"{metadata.get('start_index', 0)}:"
            f"{chunk.page_content}"
        )

        chunk_id = hashlib.sha256(
            identity.encode("utf-8")
        ).hexdigest()

        chunk.metadata["chunk_id"] = chunk_id
        chunk.metadata["chunk_index"] = index
        chunk.metadata["chunk_length"] = len(
            chunk.page_content
        )

    return chunks