import argparse

from config import settings
from core.retriever import retrieve


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--knowledge-base",
        default=settings.knowledge_base,
    )

    parser.add_argument("--source")
    parser.add_argument("--file-type")

    parser.add_argument(
        "--top-k",
        type=int,
        default=settings.top_k,
    )

    args = parser.parse_args()

    filters = {}

    if args.source:
        filters["source"] = args.source

    if args.file_type:
        filters["file_type"] = args.file_type

    print("=" * 50)
    print("RAG Knowledge Search")
    print("=" * 50)

    print(f"当前知识库：{args.knowledge_base}")
    print(f"检索条件：{filters}")
    print("输入 exit 退出")

    while True:

        question = input("\n请输入问题：").strip()

        if question.lower() == "exit":
            break

        if not question:
            continue

        results = retrieve(
            question=question,
            knowledge_base=args.knowledge_base,
            top_k=args.top_k,
            filters=filters,
        )

        if not results:
            print("没有检索到符合条件的文档")
            continue

        for index, result in enumerate(
            results,
            start=1,
        ):

            print("-" * 50)
            print(f"结果 {index}")

            print(
                f"来源："
                f"{result['metadata']['source']}"
            )

            print(
                f"距离："
                f"{result['distance']:.4f}"
            )

            print(result["content"])


if __name__ == "__main__":
    main()