import json
import os
import re
from threading import RLock
from config import DATA_DIR

ROOT = DATA_DIR / "knowledge_bases" / "_rules"
ROOT.mkdir(parents=True, exist_ok=True)
LOCK = RLock()
DEFAULT = {"retrieval": {"mode": "vector", "top_k": 5, "candidate_count": 20, "rerank_enabled": False,
                         "rerank_model": "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"},
           "metadata_fields": [], "required_filters": {}, "prompt": "", "refusal": "", "require_citations": True}

def path_for(name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name):
        raise ValueError("Invalid knowledge base")
    return ROOT / f"{name}.json"

def load_rules(name):
    with LOCK:
        path = path_for(name)
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return {**DEFAULT, **saved, "retrieval": {**DEFAULT["retrieval"], **saved.get("retrieval", {})}}

def save_rules(name, rules):
    path = path_for(name)
    if not isinstance(rules, dict) or set(rules) - set(DEFAULT):
        raise ValueError("Invalid rules")
    merged = {**DEFAULT, **rules, "retrieval": {**DEFAULT["retrieval"], **rules.get("retrieval", {})}}
    strategy = merged["retrieval"]

    reserved = {
        'source',
        'filename',
        'file_type',
        'knowledge_base',
        'document_id',
        'content_hash',
        'page',
        'start_index',
        'chunk_id',
        'chunk_index',
        'chunk_length',
        'origin',
        'wiki_claim_id',
        'wiki_version',
        'curated_id',
        'evidence',
    }

    fields = merged["metadata_fields"]

    if (
        not isinstance(fields, list)
        or not all(isinstance(x, str) for x in fields)
        or any(x in reserved for x in fields)
    ):
        raise ValueError("Invalid custom metadata fields")

    if (set(strategy) - set(DEFAULT["retrieval"]) or strategy["mode"] not in {"vector", "keyword", "hybrid", "adaptive"}
            or not isinstance(strategy["top_k"], int) or not 1 <= strategy["top_k"] <= 100
            or not isinstance(strategy["candidate_count"], int) or not 1 <= strategy["candidate_count"] <= 100
            or not isinstance(strategy["rerank_enabled"], bool) or not isinstance(strategy["rerank_model"], str)
            or not isinstance(merged["metadata_fields"], list)
            or not all(isinstance(x, str) and re.fullmatch(r"[a-zA-Z][\w-]{0,63}", x) for x in merged["metadata_fields"])
            or not isinstance(merged["required_filters"], dict)
            or not set(merged["required_filters"]).issubset({"source", "filename", "file_type", "document_id", "page", "category", "tags"} | set(merged["metadata_fields"]))
            or not all(isinstance(x, str) and isinstance(v, (str, int, float, bool)) for x, v in merged["required_filters"].items())
            or not all(isinstance(merged[x], str) for x in ("prompt", "refusal"))
            or not isinstance(merged["require_citations"], bool)):
        raise ValueError("Invalid rules")
    with LOCK:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    return merged
