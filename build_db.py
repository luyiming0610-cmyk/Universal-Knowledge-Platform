import argparse
from pathlib import Path

from config import DOCUMENTS_DIR, settings
from core.document_loader import load_documents
from core.text_splitter import split_documents
from core.vector_store import sync_documents


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--knowledge-base",
        default=settings.knowledge_base,
    )

    parser.add_argument(
        "--directory",
        type=Path,
        default=None,
    )

    args = parser.parse_args()

    if (
        args.knowledge_base != settings.knowledge_base
        and args.directory is None
    ):
        parser.error(
            "非默认知识库必须指定文档目录"
        )

    directory = args.directory or DOCUMENTS_DIR

    print("=" * 50)
    print("RAG Knowledge Platform")
    print("=" * 50)

    print(f"知识库：{args.knowledge_base}")
    print(f"文档目录：{directory}")

    print("\n[1] 加载文档")

    documents = load_documents(
        directory=directory,
        knowledge_base=args.knowledge_base,
    )

    if not documents:
        raise RuntimeError("没有找到有效文档")

    print(f"文档单元数量：{len(documents)}")

    print("\n[2] 文本分块")

    chunks = split_documents(documents)

    print(f"文本块数量：{len(chunks)}")

    print("\n[3] 向量化与数据库同步")

    result = sync_documents(
        chunks,
        knowledge_base=args.knowledge_base,
    )

    print("\n[4] 同步结果")

    for key, value in result.items():
        print(f"{key}: {value}")

    print("\n知识库构建成功")


if __name__ == "__main__":
    main()