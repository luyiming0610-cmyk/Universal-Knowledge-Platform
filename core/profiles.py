"""Portable, versioned knowledge profiles with strict validation."""
import json
import re
from contextlib import closing
from typing import Literal
import yaml
from pydantic import BaseModel, ConfigDict, Field
from core.wiki_engine import connect, now
from core.rules import load_rules, save_rules

class Retrieval(BaseModel):
    model_config=ConfigDict(extra="forbid")
    mode: Literal["vector","keyword","hybrid","adaptive"]="hybrid"
    top_k: int=Field(default=5,ge=1,le=100)
    candidate_count: int=Field(default=20,ge=1,le=100)
    rerank_enabled: bool=False
    rerank_model: str="cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"

class Profile(BaseModel):
    model_config=ConfigDict(extra="forbid")
    schema_version: Literal[1]=1
    name: str=Field(min_length=1,max_length=100)
    metadata_fields: list[str]=Field(default_factory=list)
    required_filters: dict[str,str|int|float|bool]=Field(default_factory=dict)
    entity_types: list[str]=Field(default_factory=list)
    relation_types: list[str]=Field(default_factory=list)
    retrieval: Retrieval=Field(default_factory=Retrieval)
    prompt: str=""
    refusal: str=""
    require_citations: bool=True
    review_rules: dict[str,int]=Field(default_factory=dict)
    task_rules: dict[str,int]=Field(default_factory=dict)

def validate(data):
    def scan(obj):
        if isinstance(obj,dict):
            for key,value in obj.items():
                if re.search(r"api.?key|token|password|secret|credential",str(key),re.I):
                    raise ValueError("Credentials cannot be stored in profiles")
                scan(value)
        elif isinstance(obj,list):
            for value in obj: scan(value)
    scan(data)
    profile=Profile.model_validate(data)
    if set(profile.review_rules)-{'min_reason_length'} or set(profile.task_rules)-{'max_wiki_compilations_per_hour','max_wiki_chunks'}:
        raise ValueError('Unsupported review_rules or task_rules field')
    if not 1<=profile.review_rules.get('min_reason_length',1)<=500 or not 1<=profile.task_rules.get('max_wiki_compilations_per_hour',5)<=50 or not 1<=profile.task_rules.get('max_wiki_chunks',8)<=8:
        raise ValueError('Rule limit out of range')
    for field in profile.metadata_fields+profile.entity_types+profile.relation_types:
        if not re.fullmatch(r"[\w-]{1,64}",field):
            raise ValueError("Invalid field or type")
    return profile

def parse(text,format="json"):
    if len(text)>200_000: raise ValueError("Profile too large")
    data=json.loads(text) if format=="json" else yaml.safe_load(text) if format=="yaml" else None
    return validate(data)

def init(db):
    db.executescript("""CREATE TABLE IF NOT EXISTS profile_versions(id INTEGER PRIMARY KEY,knowledge_base TEXT NOT NULL,version INTEGER NOT NULL,profile_json TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(knowledge_base,version));""")

def versions(kb):
    with closing(connect()) as db:
        init(db)
        return [dict(x) for x in db.execute("SELECT id,version,created_at FROM profile_versions WHERE knowledge_base=? ORDER BY version DESC",(kb,))]

def current(kb):
    with closing(connect()) as db:
        init(db)
        row=db.execute("SELECT profile_json FROM profile_versions WHERE knowledge_base=? ORDER BY version DESC LIMIT 1",(kb,)).fetchone()
        if row:
            result=json.loads(row[0])
            rules=load_rules(kb)
            result.update(metadata_fields=rules['metadata_fields'],required_filters=rules['required_filters'],prompt=rules['prompt'],refusal=rules['refusal'],require_citations=rules['require_citations'])
            result['retrieval']={**result['retrieval'],**rules['retrieval']}
            return result
        rules=load_rules(kb)
        return Profile(name=kb,metadata_fields=rules['metadata_fields'],required_filters=rules['required_filters'],retrieval=Retrieval(**rules['retrieval']),prompt=rules['prompt'],refusal=rules['refusal'],require_citations=rules['require_citations']).model_dump()

def diff(kb,data):
    old=current(kb); new=validate(data).model_dump()
    return {key:{"before":old.get(key),"after":new[key]} for key in new if old.get(key)!=new[key]}

def apply(kb,data):
    profile=validate(data)
    rules={"retrieval":{"mode":profile.retrieval.mode,"top_k":profile.retrieval.top_k,"candidate_count":profile.retrieval.candidate_count,"rerank_enabled":profile.retrieval.rerank_enabled,"rerank_model":profile.retrieval.rerank_model},"metadata_fields":profile.metadata_fields,"required_filters":profile.required_filters,"prompt":profile.prompt,"refusal":profile.refusal,"require_citations":profile.require_citations}
    with closing(connect()) as db:
        init(db)
        from core.rules import path_for, LOCK

        path = path_for(kb)

        with LOCK:

            db.commit()
            db.execute("BEGIN IMMEDIATE")

            version = db.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 "
                "FROM profile_versions "
                "WHERE knowledge_base = ?",
                (kb,),
            ).fetchone()[0]

            previous = (
                path.read_bytes()
                if path.exists()
                else None
            )
            try:
                save_rules(kb,rules)
                db.execute("INSERT INTO profile_versions(knowledge_base,version,profile_json,created_at) VALUES(?,?,?,?)",(kb,version,profile.model_dump_json(),now()))
                db.commit()
            except Exception:
                db.rollback()
                if previous is None: path.unlink(missing_ok=True)
                else: path.write_bytes(previous)
                raise
        return {"version":version,"profile":profile.model_dump()}

def restore(kb,version):
    with closing(connect()) as db:
        init(db)
        row=db.execute("SELECT profile_json FROM profile_versions WHERE knowledge_base=? AND version=?",(kb,version)).fetchone()
        if not row: raise ValueError("Profile version not found")
        return apply(kb,json.loads(row[0]))
