import os
import argparse
import traceback

from pathlib import Path
from getpass import getpass

from config import settings
from core.rag import answer_question


def configure_api_key():

    key = os.getenv("DEEPSEEK_API_KEY", "").strip()

    while True:

        if not key:
            key = getpass(
                "请输入 DeepSeek API Key："
            ).strip()

        if (
            key
            and key.isascii()
            and all(33 <= ord(c) <= 126 for c in key)
        ):
            break

        print("API Key 格式异常，请重新输入。")
        key = ""

    os.environ["DEEPSEEK_API_KEY"] = key

    print("API Key 格式检查通过")


def main():

    parser = argparse.ArgumentParser(
        description="Universal RAG Knowledge Assistant"
    )

    parser.add_argument(
        "--knowledge-base",
        default=settings.knowledge_base,
    )

    parser.add_argument(
        "--top-k",
        type=int,
        default=settings.top_k,
    )

    parser.add_argument(
        "--max-distance",
        type=float,
        default=None,
    )

    parser.add_argument("--source")
    parser.add_argument("--file-type")

    args = parser.parse_args()

    # 检查检索参数
    if not 1 <= args.top_k <= 100:
        parser.error("top-k 必须在 1 到 100 之间")

    if (
        args.max_distance is not None
        and args.max_distance < 0
    ):
        parser.error("max-distance 不能小于 0")

    # 配置 API Key
    configure_api_key()

    # 构建检索限定条件
    filters = {}

    if args.source:
        filters["source"] = args.source

    if args.file_type:
        filters["file_type"] = args.file_type

    print("=" * 50)
    print("Universal RAG Knowledge Assistant")
    print("=" * 50)

    print(f"知识库：{args.knowledge_base}")
    print(f"模型：{settings.llm_model}")
    print(f"限定条件：{filters}")
    print(f"检索数量：{args.top_k}")
    print(f"距离限制：{args.max_distance}")

    print("输入 exit 退出")

    while True:

        try:
            question = input("\n用户：").strip()

        except (KeyboardInterrupt, EOFError):
            print("\n已退出知识库问答系统")
            break

        if question.lower() == "exit":
            print("已退出知识库问答系统")
            break

        if not question:
            continue

        try:

            result = answer_question(
                question=question,
                knowledge_base=args.knowledge_base,
                top_k=args.top_k,
                filters=filters,
                max_distance=args.max_distance,
            )

            print("\nAI：", result["answer"])

            print(f"\n状态：{result['status']}")

            print(
                "检索数量：",
                result["retrieved_count"],
            )

            if result["sources"]:

                print("\n引用来源：")

                for source in result["sources"]:

                    print(
                        f"[{source['id']}] "
                        f"{source['source']} "
                        f"距离={source['distance']:.4f}"
                    )

                    if source["page"] is not None:

                        print(
                            f"页码：{source['page']}"
                        )

        except KeyboardInterrupt:

            print("\n本次问答已取消")

        except Exception as exc:

            print(
                f"\n执行失败：{type(exc).__name__}"
            )

            if isinstance(exc, UnicodeEncodeError):

                print(f"编码类型：{exc.encoding}")
                print(f"异常原因：{exc.reason}")
                print(f"异常字符位置：{exc.start}")

            print("\n异常位置：")

            for frame in traceback.extract_tb(
                exc.__traceback__
            ):

                print(
                    f"{Path(frame.filename).name}:"
                    f"{frame.lineno} "
                    f"in {frame.name}"
                )


if __name__ == "__main__":
    main()