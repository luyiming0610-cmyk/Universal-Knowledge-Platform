import time
import statistics
import math
import json
from contextlib import closing
from core.wiki_engine import connect,now
from fastapi import APIRouter, Depends
from core.local_access import require_local
from pydantic import BaseModel, Field
from core.retriever import retrieve
from knowledge_api import get_directory

router = APIRouter(prefix="/evaluation", tags=["Evaluation"], dependencies=[Depends(require_local)])

class Case(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    expected_sources: list[str] = Field(min_length=1)

class EvaluationRequest(BaseModel):
    knowledge_base: str
    top_k: int = Field(default=5, ge=1, le=100)
    cases: list[Case] = Field(min_length=1, max_length=100)
    modes: list[str] = Field(default_factory=lambda:['vector','keyword','hybrid','rerank','adaptive'])

class DatasetInput(BaseModel):
    knowledge_base:str
    name:str=Field(min_length=1,max_length=100)
    cases:list[Case]=Field(min_length=1,max_length=100)

def init_datasets(db):
    db.execute('CREATE TABLE IF NOT EXISTS evaluation_datasets(id INTEGER PRIMARY KEY,knowledge_base TEXT NOT NULL,name TEXT NOT NULL,cases_json TEXT NOT NULL,created_at TEXT NOT NULL)')

@router.get('/datasets')
def datasets(knowledge_base:str):
    get_directory(knowledge_base)
    with closing(connect()) as db:
        init_datasets(db)
        return {'datasets':[dict(x) for x in db.execute('SELECT id,name,created_at FROM evaluation_datasets WHERE knowledge_base=? ORDER BY id DESC',(knowledge_base,))]}

@router.post('/datasets')
def save_dataset(data:DatasetInput):
    get_directory(data.knowledge_base)
    with closing(connect()) as db:
        init_datasets(db)
        cursor=db.execute('INSERT INTO evaluation_datasets(knowledge_base,name,cases_json,created_at) VALUES(?,?,?,?)',(data.knowledge_base,data.name,json.dumps([x.model_dump() for x in data.cases],ensure_ascii=False),now()))
        db.commit()
        return {'id':cursor.lastrowid,'name':data.name}

@router.get('/datasets/{dataset_id}')
def get_dataset(dataset_id:int,knowledge_base:str):
    with closing(connect()) as db:
        init_datasets(db)
        row=db.execute('SELECT * FROM evaluation_datasets WHERE id=? AND knowledge_base=?',(dataset_id,knowledge_base)).fetchone()
        if not row:
            from fastapi import HTTPException
            raise HTTPException(404,'Dataset not found')
        return {**dict(row),'cases':json.loads(row['cases_json'])}

@router.post("")
def evaluate(request: EvaluationRequest):
    get_directory(request.knowledge_base)
    rows = []
    if not request.modes or set(request.modes)-{'vector','keyword','hybrid','rerank','adaptive'}:
        from fastapi import HTTPException
        raise HTTPException(400,'Invalid modes')
    for selected in dict.fromkeys(request.modes):
        mode='hybrid' if selected=='rerank' else selected
        rerank=selected=='rerank'
        hits = recalls = reciprocal = precision = ndcg = 0.0
        timings=[]
        for case in request.cases:
            start = time.perf_counter()
            results = retrieve(case.question, request.knowledge_base, request.top_k,
                               mode=mode, rerank_enabled=rerank)
            timings.append((time.perf_counter() - start) * 1000)
            expected = set(case.expected_sources)
            found = [x["metadata"].get("source") for x in results]
            matches = expected.intersection(found)
            hits += bool(matches)
            recalls += len(matches) / len(expected)
            reciprocal += next((1 / (i + 1) for i, x in enumerate(found) if x in expected), 0)
            # 评估标签为来源文档，不是单个 Chunk。
            # 同一来源的重复 Chunk 不重复获得相关性分数。

            seen_sources = set()
            relevance = []

            for source in found[:request.top_k]:

                relevant = (
                    source in expected
                    and source not in seen_sources
                )

                relevance.append(int(relevant))
                seen_sources.add(source)

            precision += (
                sum(relevance) / request.top_k
            )

            dcg = sum(
                score / math.log2(rank + 2)
                for rank, score in enumerate(relevance)
            )
            ideal=sum(1/math.log2(i+2) for i in range(min(len(expected),request.top_k)))
            ndcg += dcg/ideal if ideal else 0
        n = len(request.cases)
        ordered=sorted(timings)
        percentile=lambda p: ordered[min(n-1,math.ceil(p*n)-1)]
        rows.append({"mode":selected,"recall_at_k":recalls/n,"mrr":reciprocal/n,
                     "hit_rate":hits/n,"precision_at_k":precision/n,"ndcg_at_k":ndcg/n,
                     "latency_ms":statistics.mean(timings),"p50_ms":percentile(.50),"p95_ms":percentile(.95)})
    return {"knowledge_base": request.knowledge_base, "top_k": request.top_k, "cases": len(request.cases), "results": rows}
