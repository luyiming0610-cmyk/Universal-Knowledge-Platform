import re
import jieba
from config import settings
from core.rules import load_rules
from core.vector_store import get_vector_store
from core.rerank import rerank
from knowledge_api import get_directory

BASE_FILTERS = {"source", "filename", "file_type", "document_id", "page", "category", "tags"}

def tokens(text):
    return [x.lower() for x in jieba.lcut(text) if re.search(r"[\w\u4e00-\u9fff]", x)]

def fuse_ranked_lists(lists, weights, k=60):
    """Weighted RRF; one contribution per chunk per channel, stable ties."""
    fused = {}
    for ranked, weight in zip(lists, weights, strict=True):
        seen = set()
        rank = 0
        for item in ranked:
            key = item["metadata"]["chunk_id"]
            if key in seen:
                continue
            seen.add(key)
            rank += 1
            if key not in fused:
                fused[key] = item.copy()
                fused[key]["rrf_score"] = 0.0
            fused[key]["rrf_score"] += weight / (k + rank)
            for metric in ("distance", "bm25_score"):
                if item.get(metric) is not None:
                    fused[key][metric] = item[metric]
    return sorted(fused.values(), key=lambda item: (-item["rrf_score"], item["metadata"]["chunk_id"]))


def retrieve(question, knowledge_base=settings.knowledge_base, top_k=settings.top_k,
             filters=None, mode=None, rerank_enabled=None, candidate_count=None,
             vector_weight=1.0, keyword_weight=1.0, rerank_model=None):
    question = question.strip()
    get_directory(knowledge_base)
    if not question or not 1 <= top_k <= 100:
        raise ValueError("Invalid query")
    rules = load_rules(knowledge_base)
    strategy = rules["retrieval"]
    mode = mode or strategy["mode"]
    if mode not in {"vector", "keyword", "hybrid", "adaptive"}:
        raise ValueError("Invalid retrieval mode")
    filters = dict(filters or {})
    for key, value in rules["required_filters"].items():
        if key in filters and filters[key] != value:
            raise ValueError("Required filter conflict")
        filters[key] = value
    allowed = BASE_FILTERS | set(rules["metadata_fields"])
    if set(filters) - allowed or any(not isinstance(v, (str, int, float, bool)) for v in filters.values()):
        raise ValueError("Invalid filters")
    if mode == "adaptive":
        from core.adaptive import retrieve_adaptive

        return retrieve_adaptive(
            question,
            knowledge_base,
            top_k,
            filters,
            rerank_enabled=rerank_enabled,
            candidate_count=candidate_count,
            rerank_model=rerank_model,
        )

    conditions = [{"knowledge_base": {"$eq": knowledge_base}}]
    conditions += [{k: {"$eq": v}} for k, v in filters.items()]
    where = conditions[0] if len(conditions) == 1 else {"$and": conditions}
    db = get_vector_store(knowledge_base) if mode in {"vector", "hybrid"} else None
    count = candidate_count or strategy["candidate_count"]
    if not 1 <= count <= 100:
        raise ValueError("Invalid candidate count")
    count = max(count, top_k)
    lists = []
    if mode in {"vector", "hybrid"}:
        vector = []
        for doc, distance in db.similarity_search_with_score(question, k=count, filter=where):
            vector.append({"content": doc.page_content, "metadata": doc.metadata,
                           "distance": float(distance), "bm25_score": None, "rrf_score": None})
        lists.append(vector)
    if mode in {"keyword", "hybrid"}:
        from core.keyword_index import search as keyword_search
        keyword=keyword_search(knowledge_base,question,filters,count)
        lists.append(keyword)
    if mode == "hybrid":
        results = fuse_ranked_lists(lists, [vector_weight, keyword_weight])
    else:
        results = lists[0]
    if rerank_enabled if rerank_enabled is not None else strategy["rerank_enabled"]:
        results = rerank(question, results[:count], rerank_model or strategy["rerank_model"])
    return results[:top_k]
