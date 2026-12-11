from functools import lru_cache
from config import CACHE_DIR

@lru_cache(maxsize=2)
def get_reranker(model_name):
    from sentence_transformers import CrossEncoder
    return CrossEncoder(model_name, device="cpu", cache_folder=str(CACHE_DIR))

def rerank(question, results, model_name):
    if not results:
        return results
    scores = get_reranker(model_name).predict([(question, x["content"]) for x in results])
    for item, score in zip(results, scores):
        item["rerank_score"] = float(score)
    return sorted(results, key=lambda x: x["rerank_score"], reverse=True)
