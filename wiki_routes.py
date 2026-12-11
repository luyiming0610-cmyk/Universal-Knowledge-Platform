"""Local API facade over existing Wiki, governance, version and vault modules."""
import inspect
import os
from pathlib import Path
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel
from platform_api import check
from core import wiki_governance, wiki_version, obsidian_adapter, wiki_sync

router=APIRouter(prefix='/wiki',tags=['Wiki management'])

def invoke(function,**kwargs):
    signature=inspect.signature(function)
    return function(**{key:value for key,value in kwargs.items() if key in signature.parameters})

class ReviewInput(BaseModel):
    decision:str
    reviewer:str|None=None
    reason:str
class RestoreInput(BaseModel):
    source:str
    version:int
    operator:str|None=None
    reason:str
class VaultInput(BaseModel):
    path:str
    allow_empty:bool=False

def allowed_vault(path):
    roots=[Path(x.strip()).resolve() for x in os.getenv('UKP_VAULT_ROOTS','').split(';') if x.strip()]
    resolved=Path(path).resolve(strict=True)
    if not roots or not any(resolved.is_relative_to(root) for root in roots):
        raise HTTPException(403,'Vault path is outside configured roots')
    return resolved

@router.post('/{kb}/vaults/preview-import')
def preview_vault_import(kb:str,request:Request,data:VaultInput):
    check(request,kb)
    return obsidian_adapter.preview_vault(str(allowed_vault(data.path)),kb)

@router.post('/{kb}/vaults/import')
def import_vault(kb:str,request:Request,data:VaultInput):
    check(request,kb)
    return obsidian_adapter.import_vault(str(allowed_vault(data.path)),kb,allow_empty=data.allow_empty)

@router.post('/{kb}/export')
def export_wiki(kb:str,request:Request):
    check(request,kb)
    from core.wiki_export import export_markdown
    result=export_markdown(kb)
    return {'result':str(result)}

@router.get('/{kb}/claims')
def claims(kb:str,request:Request,status:str|None=None):
    check(request,kb)
    return {'claims':invoke(wiki_governance.list_claims,knowledge_base=kb,status=status)}

@router.post('/{kb}/claims/{claim_id}/review')
def review_claim(kb:str,claim_id:int,request:Request,data:ReviewInput):
    check(request,kb)
    from core.profiles import current
    if len(data.reason.strip())<current(kb).get('review_rules',{}).get('min_reason_length',1):
        raise HTTPException(400,'Review reason too short')
    return invoke(wiki_governance.review_claim,knowledge_base=kb,claim_id=claim_id,decision=data.decision,reviewer=request.state.identity['username'],reason=data.reason)

@router.get('/{kb}/versions')
def versions(kb:str,request:Request,source:str):
    check(request,kb)
    return {'versions':invoke(wiki_version.list_versions,knowledge_base=kb,source=source)}

@router.get('/{kb}/versions/compare')
def compare(kb:str,request:Request,source:str,first:int,second:int):
    check(request,kb)
    return invoke(wiki_version.compare_versions,knowledge_base=kb,source=source,old_version=first,new_version=second)

@router.post('/{kb}/versions/restore')
def restore(kb:str,request:Request,data:RestoreInput):
    check(request,kb)
    return wiki_version.restore_version(kb,data.source,data.version,request.state.identity['username'],data.reason)

@router.get('/{kb}/conflicts')
def conflicts(kb:str,request:Request):
    check(request,kb)
    return {'candidates':wiki_governance.find_conflict_candidates(kb)}

@router.get('/{kb}/vaults')
def vaults(kb:str,request:Request):
    check(request,kb)
    return {'vaults':invoke(obsidian_adapter.list_vaults,knowledge_base=kb)}

@router.get('/{kb}/vaults/{vault_id}/preview')
def vault_preview(kb:str,vault_id:int,request:Request):
    check(request,kb)
    from core.wiki_engine import connect
    db=connect()
    try:
        row=db.execute('SELECT knowledge_base FROM vault_registry WHERE id=?',(vault_id,)).fetchone()
        if not row or row[0]!=kb: raise HTTPException(404,'Vault not found')
    finally: db.close()
    return invoke(wiki_sync.preview_sync,vault_id=vault_id)
