"""Bounded per-knowledge-base BM25 cache with explicit invalidation."""
from functools import lru_cache
from threading import RLock
import chromadb
from rank_bm25 import BM25Okapi
from config import VECTOR_DB_DIR
from core.vector_store import collection_name_for

LOCK=RLock()
_generation={}

@lru_cache(maxsize=1)
def client():
    return chromadb.PersistentClient(path=str(VECTOR_DB_DIR))

def invalidate(kb):
    with LOCK:
        _generation[kb]=_generation.get(kb,0)+1
        corpus.cache_clear()

@lru_cache(maxsize=8)
def corpus(kb,generation):
    try: records=client().get_collection(collection_name_for(kb)).get(include=['documents','metadatas'])
    except chromadb.errors.NotFoundError: return [],[],None
    from core.retriever import tokens
    docs=records.get('documents') or []
    metas=records.get('metadatas') or []
    return docs,metas,BM25Okapi([tokens(d) or [''] for d in docs]) if docs else None

def search(kb,query,where_filters,count):
    from core.retriever import tokens
    with LOCK: generation=_generation.get(kb,0)
    docs,metas,index=corpus(kb,generation)
    if where_filters:
        pairs=[(d,m) for d,m in zip(docs,metas) if all(m.get(k)==v for k,v in where_filters.items())]
        docs=[d for d,_ in pairs];metas=[m for _,m in pairs]
        index=BM25Okapi([tokens(d) or [''] for d in docs]) if docs else None
    if index is None:return []
    query_tokens=tokens(query)
    scores=index.get_scores(query_tokens or [''])
    ranked=sorted(range(len(docs)),key=lambda i:scores[i],reverse=True)
    return [{'content':docs[i],'metadata':metas[i],'distance':None,'bm25_score':float(scores[i]),'rrf_score':None}
            for i in ranked if set(query_tokens)&set(tokens(docs[i]))][:count]
