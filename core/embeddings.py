from functools import lru_cache

from config import CACHE_DIR, settings

from langchain_huggingface import HuggingFaceEmbeddings


@lru_cache(maxsize=1)
def get_embeddings():

    return HuggingFaceEmbeddings(
        model_name=settings.embedding_model,
        cache_folder=str(CACHE_DIR),
        model_kwargs={
            "device": "cpu",
        },
        encode_kwargs={
            "normalize_embeddings": True,
        },
    )


if __name__ == "__main__":

    embeddings = get_embeddings()

    vector = embeddings.embed_query(
        "工业机器人的最大负载是多少？"
    )

    print(f"向量维度：{len(vector)}")
    print(f"向量前10项：{vector[:10]}")
    print("Embedding 验收通过")