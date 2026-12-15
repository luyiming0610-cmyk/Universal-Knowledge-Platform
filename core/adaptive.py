"""Explainable adaptive retrieval; no query-time LLM calls."""
import re
import time
from contextlib import closing
from core.wiki_engine import connect, now
from core.retriever import tokens

def choose(question, requested_k):
    words = tokens(question)
    exact = bool(re.search(r"\b[A-Z]{2,}[-_]?\d{2,}\b|[\w.-]+@[\w.-]+|\b\d{4,}\b",question))
    if exact:
        return {"mode":"keyword","top_k":min(100,max(requested_k,8)),"candidates":30,"rerank":False,"vector_weight":1.0,"keyword_weight":1.5,"reason":"exact_identifier"}
    if len(words) <= 3:
        return {"mode":"hybrid","top_k":min(100,max(requested_k,8)),"candidates":30,"rerank":False,"vector_weight":1.0,"keyword_weight":1.2,"reason":"short_query"}
    return {"mode":"hybrid","top_k":min(100,max(requested_k,requested_k+3)),"candidates":40,"rerank":False,"vector_weight":1.3,"keyword_weight":1.0,"reason":"semantic_query"}

def approved_wiki(question, kb, limit, filters, lookup=None):
    from core.wiki_evidence import EvidenceLookup

    lookup = lookup if lookup is not None else EvidenceLookup.open(kb, filters)
    if lookup.collection is None:
        return []
    with closing(connect()) as db:
        from core.knowledge_graph import init
        from core.feedback import init as init_feedback

        init(db)
        sql = """SELECT c.id,c.subject,c.predicate,c.value,c.evidence,c.chunk_id,r.source,r.version
                 FROM claims c JOIN revisions r ON c.revision_id=r.id
                 WHERE r.knowledge_base=? AND r.state='current' AND c.review_status='approved'
                 AND NOT EXISTS (SELECT 1 FROM graph_impact i WHERE i.knowledge_base=r.knowledge_base AND i.claim_id=c.id AND i.status='pending_revalidation')"""
        args = [kb]
        if filters and filters.get('source'):
            sql += ' AND r.source=?'
            args.append(filters['source'])
        terms = set(tokens(question))
        candidates = []
        for row in db.execute(sql, args):
            content = f"{row['subject']} {row['predicate']} {row['value']}"
            overlap = len(terms & set(tokens(content)))
            if overlap:
                candidates.append((overlap, row, content))
        init_feedback(db)
        curated = []
        for row in db.execute("SELECT * FROM curated_knowledge WHERE knowledge_base=? AND status='approved'", (kb,)):
            if filters and filters.get('source') and filters['source'] != row['evidence_source']:
                continue
            overlap = len(terms & set(tokens(row['content'])))
            if overlap:
                curated.append((overlap, row))

    lookup.load_ids(row['chunk_id'] for _, row, _ in candidates)
    lookup.load_sources(row['evidence_source'] for _, row in curated)
    scored = []
    for overlap, row, content in candidates:
        if lookup.match(row['source'], row['evidence'], row['chunk_id']) is None:
            continue
        scored.append((overlap, {'content': content, 'metadata': {
            'source': row['source'], 'chunk_id': row['chunk_id'], 'knowledge_base': kb,
            'evidence': row['evidence'], 'wiki_claim_id': row['id'], 'wiki_version': row['version'],
            'origin': 'approved_wiki'}, 'distance': None, 'bm25_score': None,
            'rrf_score': None, 'wiki_score': overlap}))
    for overlap, row in curated:
        if lookup.match(row['evidence_source'], row['evidence_text']) is None:
            continue
        scored.append((overlap, {'content': row['content'], 'metadata': {
            'source': row['evidence_source'], 'chunk_id': f"curated:{row['id']}:{row['version']}",
            'knowledge_base': kb, 'evidence': row['evidence_text'], 'curated_id': row['id'],
            'origin': 'human_reviewed'}, 'distance': None, 'bm25_score': None,
            'rrf_score': None, 'wiki_score': overlap}))
    return [item for _, item in sorted(scored, key=lambda pair: pair[0], reverse=True)[:limit]]


def record(kb, question, trace):
    from core.privacy import record_event
    with closing(connect()) as db:
        record_event(db, kb, question, trace, now())


def resolve_wiki_evidence(kb, wiki_results, filters, lookup=None):
    from core.wiki_evidence import EvidenceLookup

    if not wiki_results:
        return []
    lookup = lookup if lookup is not None else EvidenceLookup.open(kb, filters)
    if lookup.collection is None:
        return []
    relevant = [wiki for wiki in wiki_results if wiki['metadata'].get('knowledge_base') == kb]
    lookup.load_ids(wiki['metadata'].get('chunk_id') for wiki in relevant
                    if wiki['metadata'].get('origin') != 'human_reviewed')
    lookup.load_sources(wiki['metadata'].get('source') for wiki in relevant
                        if wiki['metadata'].get('origin') == 'human_reviewed')
    grouped = {}
    for wiki in relevant:
        metadata = wiki['metadata']
        source, evidence = metadata.get('source'), metadata.get('evidence')
        chunk_id = metadata.get('chunk_id')
        if not source or not evidence:
            continue
        curated = metadata.get('origin') == 'human_reviewed'
        if not curated and not chunk_id:
            continue
        row = lookup.match(source, evidence, None if curated else chunk_id)
        if row is None:
            continue
        real_id, content, original_meta = row
        match = {'statement': wiki['content'], 'evidence': evidence,
                 'claim_id': metadata.get('wiki_claim_id'), 'version': metadata.get('wiki_version'),
                 'curated_id': metadata.get('curated_id'), 'origin': metadata.get('origin')}
        if real_id not in grouped:
            grouped[real_id] = {'content': content, 'metadata': dict(original_meta),
                                'distance': None, 'bm25_score': None, 'rrf_score': None,
                                'wiki_matches': []}
        if match not in grouped[real_id]['wiki_matches']:
            grouped[real_id]['wiki_matches'].append(match)
    return list(grouped.values())


def fuse_evidence(
    primary,
    wiki,
    retrieval_weight=1.0,
    wiki_weight=1.0,
):

    fused = {}

    for rank, item in enumerate(primary, 1):

        key = item["metadata"]["chunk_id"]

        if key in fused:
            continue

        fused[key] = {
            **item,
            "fusion_score": retrieval_weight / (60 + rank),
            "wiki_matches": [],
            "retrieval_rank": rank,
            "wiki_rank": None,
        }

    seen_wiki = set()

    for rank, item in enumerate(wiki, 1):

        key = item["metadata"]["chunk_id"]

        if key in seen_wiki:
            continue

        seen_wiki.add(key)

        if key not in fused:

            fused[key] = {
                **item,
                "fusion_score": 0.0,
                "retrieval_rank": None,
            }

        fused[key]["fusion_score"] += (
            wiki_weight / (60 + rank)
        )

        fused[key]["wiki_rank"] = rank

        fused[key]["wiki_matches"] = item.get(
            "wiki_matches", []
        )

    return sorted(
        fused.values(),
        key=lambda item: (
            -item["fusion_score"],
            item["metadata"]["chunk_id"],
        ),
    )


def retrieve_adaptive(
    question,
    kb,
    top_k,
    filters,
    rerank_enabled=None,
    candidate_count=None,
    rerank_model=None,
):

    from core.retriever import retrieve
    from core.rules import load_rules
    from core.rerank import rerank

    rules = load_rules(kb)
    strategy = rules["retrieval"]

    plan = choose(question, top_k)

    configured_candidates = (
        candidate_count
        if candidate_count is not None
        else strategy["candidate_count"]
    )

    if not 1 <= configured_candidates <= 100:
        raise ValueError("Invalid candidate count")

    plan["requested_top_k"] = top_k
    plan["configured_candidates"] = configured_candidates

    # 实际候选数量不得小于最终返回数量。
    plan["candidates"] = max(
        configured_candidates,
        top_k,
    )

    plan["top_k"] = min(
        plan["top_k"],
        plan["candidates"],
    )

    if rerank_enabled is None:

        plan["rerank"] = bool(
            strategy["rerank_enabled"]
        )

    else:

        plan["rerank"] = bool(rerank_enabled)

    if candidate_count is not None:

        if not 1 <= candidate_count <= 100:
            raise ValueError("Invalid candidate count")

        plan["candidates"] = max(
            candidate_count,
            plan["top_k"],
        )

    started = time.perf_counter()

    # 第一阶段：原始资料检索
    # 重排序统一放在融合之后执行
    primary = retrieve(
        question,
        kb,
        plan["candidates"],
        filters,
        mode=plan["mode"],
        rerank_enabled=False,
        candidate_count=plan["candidates"],
        vector_weight=plan["vector_weight"],
        keyword_weight=plan["keyword_weight"],
    )

    fallback = False

    # 第二阶段：有界回退
    available = len(primary)

    if (
        plan["mode"] == "keyword"
        and len(primary) < min(top_k, 3)
    ):

        from core.keyword_index import (
            corpus,
            _generation,
        )

        _, metadata_list, _ = corpus(
            kb,
            _generation.get(kb, 0),
        )

        available = sum(
            bool(metadata)
            and metadata.get("knowledge_base") == kb
            and all(
                metadata.get(key) == value
                for key, value in (filters or {}).items()
            )
            for metadata in metadata_list
        )

    if (
        plan["mode"] == "keyword"
        and len(primary) < min(top_k, 3)
        and len(primary) < available
    ):

        fallback = True

        other = (
            "vector"
            if plan["mode"] == "keyword"
            else "keyword"
        )

        extra = retrieve(
            question,
            kb,
            top_k,
            filters,
            mode=other,
            rerank_enabled=False,
            candidate_count=plan["candidates"],
        )

        seen = {
            item["metadata"]["chunk_id"]
            for item in primary
        }

        for item in extra:

            key = item["metadata"]["chunk_id"]

            if key not in seen:

                primary.append(item)
                seen.add(key)

    # 第三阶段：经过审核的 Wiki 检索
    from core.wiki_evidence import EvidenceLookup

    lookup = EvidenceLookup.open(kb, filters)
    wiki = approved_wiki(
        question,
        kb,
        min(100, plan["candidates"]),
        filters,
        lookup=lookup,
    )

    # 第四阶段：映射并检查原始证据
    wiki_evidence = resolve_wiki_evidence(
        kb,
        wiki,
        filters,
        lookup=lookup,
    )

    # 第五阶段：统一排名融合
    results = fuse_evidence(
        primary,
        wiki_evidence,
    )

    candidate_total = len(results)

    # 第六阶段：可选 Cross-Encoder 重排序
    if plan["rerank"] and results:

        results = rerank(
            question,
            results[:plan["candidates"]],
            rerank_model or strategy["rerank_model"],
        )

    selected = results[:top_k]

    trace = {
        **plan,
        "algorithm": "evidence_aware_rrf_v1",
        "fallback": fallback,
        "raw_candidates": len(primary),
        "wiki_candidates": len(wiki),
        "wiki_evidence_chunks": len(wiki_evidence),
        "candidate_count": candidate_total,
        "wiki_returned": sum(
            bool(item.get("wiki_matches"))
            for item in selected
        ),
        "hit_count": len(selected),
        "elapsed_ms": round(
            (time.perf_counter() - started) * 1000,
            2,
        ),
    }

    record(kb, question, trace)

    for item in selected:

        item["adaptive_trace"] = trace

    return selected
