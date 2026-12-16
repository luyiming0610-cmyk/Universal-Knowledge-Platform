"""Bounded per-knowledge-base BM25 cache with explicit invalidation."""
from functools import lru_cache
from threading import RLock
import time
import chromadb
from rank_bm25 import BM25Okapi
from config import VECTOR_DB_DIR
from core.vector_store import collection_name_for

LOCK=RLock()
_generation={}
LOAD_DIAGNOSTICS={}

@lru_cache(maxsize=1)
def client():
    return chromadb.PersistentClient(path=str(VECTOR_DB_DIR))

def invalidate(kb):
    with LOCK:
        _generation[kb]=_generation.get(kb,0)+1
        corpus.cache_clear()

@lru_cache(maxsize=8)
def corpus(kb,generation):
    try: collection=client().get_collection(collection_name_for(kb))
    except chromadb.errors.NotFoundError: return [],[],None
    from core.retriever import tokens
    started=time.perf_counter()
    total=collection.count()
    page_size=256
    offset=0
    pages=0
    downgrades=0
    seen=set()
    docs=[]
    metas=[]
    while offset<total:
        try:
            records=collection.get(limit=min(page_size,total-offset),offset=offset,
                                   include=['documents','metadatas'])
        except Exception as exc:
            if 'too many SQL variables' not in str(exc) or page_size<=32:
                raise
            page_size//=2
            downgrades+=1
            continue
        ids=records.get('ids') or []
        batch_docs=records.get('documents') or []
        batch_metas=records.get('metadatas') or []
        if not ids or len(ids)!=len(batch_docs) or len(ids)!=len(batch_metas):
            raise RuntimeError('Incomplete Chroma BM25 page')
        if any(doc is None for doc in batch_docs) or any(meta is None for meta in batch_metas):
            raise RuntimeError('Missing Chroma BM25 document or metadata')
        if len(ids)!=len(set(ids)) or seen.intersection(ids):
            raise RuntimeError('Duplicate Chroma BM25 ID')
        seen.update(ids)
        docs.extend(batch_docs)
        metas.extend(batch_metas)
        offset+=len(ids)
        pages+=1
    if collection.count()!=total or len(docs)!=total or len(seen)!=total:
        raise RuntimeError('Chroma BM25 corpus changed or is incomplete')
    read_seconds=time.perf_counter()-started
    build_started=time.perf_counter()
    index=BM25Okapi([tokens(d) or [''] for d in docs]) if docs else None
    LOAD_DIAGNOSTICS[kb]={'records':total,'pages':pages,'page_size':page_size,
                          'downgrades':downgrades,'read_seconds':read_seconds,
                          'build_seconds':time.perf_counter()-build_started}
    return docs,metas,index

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
