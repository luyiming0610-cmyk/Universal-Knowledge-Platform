"""Local management APIs. Existing public search and MCP routes remain unchanged."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from knowledge_api import get_directory
from core import knowledge_graph as graph, feedback, profiles, task_center
from core.local_access import require_local

router=APIRouter(prefix="/platform",tags=["Knowledge Platform"])

@router.get('/backups')
def backups(request:Request):
    local(request)
    if request.state.identity['role']!='Administrator': raise HTTPException(403,'Administrator required')
    from core.backup import list_backups
    return {'backups':list_backups()}

@router.post('/backups')
def create_backup(request:Request):
    local(request)
    if request.state.identity['role']!='Administrator': raise HTTPException(403,'Administrator required')
    raise HTTPException(
        409,
        'Offline backup required. Stop platform services '
        'and use python -m core.backup create',
    )

@router.get('/backups/{backup_id}')
def verify_backup(request:Request,backup_id:str):
    local(request)
    if request.state.identity['role']!='Administrator': raise HTTPException(403,'Administrator required')
    from core.backup import validate
    try: return validate(backup_id)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

class RestoreRequest(BaseModel):
    confirm:str

@router.post('/backups/{backup_id}/schedule-restore')
def schedule_restore(request:Request,backup_id:str,data:RestoreRequest):
    local(request)
    if request.state.identity['role']!='Administrator': raise HTTPException(403,'Administrator required')
    if data.confirm!=backup_id: raise HTTPException(400,'Confirmation must equal backup ID')
    raise HTTPException(
        409,
        'Offline restore required. Stop services '
        'and use python -m core.backup restore <id>',
    )


def local(request: Request):
    require_local(request)

class MergeProposal(BaseModel):
    source_id:int
    target_id:int
class AliasInput(BaseModel):
    alias:str
class Review(BaseModel):
    approve:bool
    reviewer:str|None=None
    reason:str=Field(min_length=1)
class Dependency(BaseModel):
    from_claim:int
    to_claim:int
    evidence:str=Field(min_length=1)
class FeedbackInput(BaseModel):
    kind:str
    question:str=Field(min_length=1)
    content:str=""
    evidence_source:str|None=None
    evidence_text:str|None=None
    claim_id:int|None=None
class FeedbackReview(BaseModel):
    status:str
    reviewer:str|None=None
    reason:str=Field(min_length=1)
class ProfileInput(BaseModel):
    profile:dict
class ProfileImport(BaseModel):
    content:str
    format:str='json'
class TaskInput(BaseModel):
    kind:str
    payload:dict=Field(default_factory=dict)
    idempotency_key:str|None=None

def check(request,kb):
    local(request)
    get_directory(kb)

@router.get('/{kb}/overview')
def overview(kb:str,request:Request):
    check(request,kb)
    from knowledge_api import list_documents
    from core.wiki_governance import list_claims
    documents=list_documents(kb)
    tasks=task_center.list_tasks(kb)
    pending=sum(x['review_status']=='pending' for x in list_claims(kb))
    feedback_pending=sum(x['status']=='pending' for x in feedback.list_feedback(kb))
    return {'knowledge_base':kb,'documents':documents['document_count'],'chunks':documents['chunk_count'],
            'tasks':len(tasks),'running_tasks':sum(x['status']=='running' for x in tasks),
            'pending_claims':pending,'pending_feedback':feedback_pending}

@router.get('/{kb}/graph')
def get_graph(kb:str,request:Request,relation_type:str|None=None):
    check(request,kb);return graph.graph(kb,relation_type)
@router.get('/{kb}/graph/neighbors/{entity_id}')
def get_neighbors(kb:str,entity_id:int,request:Request,direction:str='both'):
    check(request,kb)
    try: return graph.neighbors(kb,entity_id,direction)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
@router.post('/{kb}/graph/build')
def build_graph(kb:str,request:Request):
    check(request,kb);return task_center.submit(kb,'graph_build',{})
@router.get('/{kb}/graph/impact')
def get_impact(kb:str,request:Request,kind:str,identifier:str,depth:int=4,traversal:str='bfs'):
    check(request,kb);return graph.impact(kb,kind,identifier,depth,traversal)
@router.post('/{kb}/graph/dependencies')
def add_dependency(kb:str,request:Request,data:Dependency):
    check(request,kb)
    try: graph.add_dependency(kb,data.from_claim,data.to_claim,data.evidence)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    return {'status':'created'}
@router.post('/{kb}/graph/merges')
def propose_merge(kb:str,request:Request,data:MergeProposal):
    check(request,kb)
    try: return {'review_id':graph.propose_merge(kb,data.source_id,data.target_id)}
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
@router.post('/{kb}/graph/entities/{entity_id}/aliases')
def add_alias(kb:str,entity_id:int,request:Request,data:AliasInput):
    check(request,kb)
    try: return graph.add_alias(kb,entity_id,data.alias)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
@router.post('/{kb}/graph/merges/{review_id}/review')
def review_merge(kb:str,review_id:int,request:Request,data:Review):
    check(request,kb)
    if len(data.reason.strip())<profiles.current(kb).get('review_rules',{}).get('min_reason_length',1):
        raise HTTPException(400,'Review reason too short')
    try: graph.review_merge(kb,review_id,data.approve,request.state.identity['username'],data.reason)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    return {'status':'reviewed'}
@router.post('/{kb}/vaults/{vault_id}/resolve-links')
def resolve_links(kb:str,vault_id:int,request:Request):
    check(request,kb)
    from core.wiki_engine import connect
    db=connect()
    try:
        row=db.execute('SELECT knowledge_base FROM vault_registry WHERE id=?',(vault_id,)).fetchone()
        if not row or row[0]!=kb: raise HTTPException(404,'Vault not found')
    finally: db.close()
    return graph.resolve_vault_links(kb,vault_id)
@router.get('/{kb}/vaults/{vault_id}/links')
def vault_links(kb:str,vault_id:int,request:Request,target_path:str|None=None):
    check(request,kb)
    from core.wiki_engine import connect
    db=connect()
    try:
        row=db.execute('SELECT knowledge_base FROM vault_registry WHERE id=?',(vault_id,)).fetchone()
        if not row or row[0]!=kb: raise HTTPException(404,'Vault not found')
    finally: db.close()
    return {'links':graph.vault_links(kb,vault_id,target_path)}

@router.get('/{kb}/feedback')
def list_feedback(kb:str,request:Request,status:str|None=None):
    check(request,kb);return {'items':feedback.list_feedback(kb,status)}
@router.post('/{kb}/feedback')
def submit_feedback(kb:str,request:Request,data:FeedbackInput):
    check(request,kb)
    try: return feedback.submit(kb,data.kind,data.question,data.content,data.evidence_source,data.evidence_text,data.claim_id)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
@router.post('/{kb}/feedback/strategy-suggestion')
def strategy_suggestion(kb:str,request:Request):
    check(request,kb);return feedback.suggest_strategy(kb)
@router.post('/{kb}/feedback/{item_id}/apply-strategy')
def apply_strategy(kb:str,item_id:int,request:Request):
    check(request,kb)
    if request.state.identity['role']!='Administrator': raise HTTPException(403,'Administrator required')
    try: return feedback.apply_strategy(kb,item_id)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
@router.post('/{kb}/feedback/{item_id}/review')
def review_feedback(kb:str,item_id:int,request:Request,data:FeedbackReview):
    check(request,kb)
    try: return feedback.review(kb,item_id,data.status,request.state.identity['username'],data.reason)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
@router.get('/{kb}/feedback/{item_id}/history')
def feedback_history(kb:str,item_id:int,request:Request):
    check(request,kb);return {'events':feedback.history(kb,item_id)}
@router.post('/{kb}/feedback/{item_id}/reopen')
def reopen_feedback(kb:str,item_id:int,request:Request):
    check(request,kb)
    try: return feedback.reopen_invalidated(kb,item_id,request.state.identity['username'],'Evidence changed')
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@router.get('/{kb}/profiles')
def profile_current(kb:str,request:Request):
    check(request,kb);return {'current':profiles.current(kb),'versions':profiles.versions(kb)}
@router.get('/{kb}/profiles/export')
def profile_export(kb:str,request:Request,format:str='json'):
    check(request,kb)
    import json,yaml
    data=profiles.current(kb)
    if format not in {'json','yaml'}: raise HTTPException(400,'Invalid format')
    return {'format':format,'content':json.dumps(data,ensure_ascii=False,indent=2) if format=='json' else yaml.safe_dump(data,allow_unicode=True)}
@router.post('/{kb}/profiles/import')
def profile_import(kb:str,request:Request,data:ProfileImport):
    check(request,kb)
    try:
        parsed=profiles.parse(data.content,data.format)
        return {'profile':parsed.model_dump(),'diff':profiles.diff(kb,parsed.model_dump())}
    except (ValueError,TypeError) as exc: raise HTTPException(400,str(exc)) from exc
@router.post('/{kb}/profiles/preview')
def profile_preview(kb:str,request:Request,data:ProfileInput):
    check(request,kb)
    try: return {'diff':profiles.diff(kb,data.profile)}
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
@router.post('/{kb}/profiles/apply')
def profile_apply(kb:str,request:Request,data:ProfileInput):
    check(request,kb)
    try: return profiles.apply(kb,data.profile)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
@router.post('/{kb}/profiles/restore/{version}')
def profile_restore(kb:str,version:int,request:Request):
    check(request,kb)
    try: return profiles.restore(kb,version)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@router.get('/{kb}/tasks')
def tasks(kb:str,request:Request):
    check(request,kb);return {'tasks':task_center.list_tasks(kb)}
@router.post('/{kb}/tasks')
def create_task(kb:str,request:Request,data:TaskInput):
    check(request,kb)
    try: return task_center.submit(kb,data.kind,data.payload,data.idempotency_key)
    except ValueError as exc: raise HTTPException(409,str(exc)) from exc
@router.get('/{kb}/tasks/{task_id}')
def get_task(kb:str,task_id:str,request:Request):
    check(request,kb)
    try: return task_center.get(task_id,kb)
    except ValueError as exc: raise HTTPException(404,str(exc)) from exc
@router.post('/{kb}/tasks/{task_id}/cancel')
def cancel_task(kb:str,task_id:str,request:Request):
    check(request,kb)
    try: return task_center.cancel(task_id,kb)
    except ValueError as exc: raise HTTPException(404,str(exc)) from exc
@router.post('/{kb}/tasks/{task_id}/retry')
def retry_task(kb:str,task_id:str,request:Request):
    check(request,kb)
    try: return task_center.retry(task_id,kb)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
class ImpactResolutionInput(BaseModel):

    replacement_claim_id: int
    reviewer: str | None = None
    reason: str = Field(min_length=1)


@router.post("/{kb}/graph/impacts/{impact_id}/resolve")
def resolve_impact(
    kb: str,
    impact_id: int,
    request: Request,
    data: ImpactResolutionInput,
):

    check(request, kb)

    try:

        return graph.resolve_historical_impact(
            kb,
            impact_id,
            data.replacement_claim_id,
            request.state.identity['username'],
            data.reason,
        )

    except ValueError as exc:

        raise HTTPException(
            400, str(exc)
        ) from exc


@router.get("/{kb}/graph/impact-history")
def impact_history(
    kb: str,
    request: Request,
):

    check(request, kb)

    return {
        "events": graph.impact_resolution_history(kb)
    }

class DependencyRevalidationInput(BaseModel):

    replacements: dict[int, int]
    reviewer: str | None = None
    reason: str = Field(min_length=1)


@router.post("/{kb}/graph/impacts/{impact_id}/revalidate")
def revalidate_dependency(
    kb: str,
    impact_id: int,
    request: Request,
    data: DependencyRevalidationInput,
):

    check(request, kb)

    from core.dependency_revalidation import revalidate

    try:

        return revalidate(
            kb,
            impact_id,
            data.replacements,
            request.state.identity['username'],
            data.reason,
        )

    except ValueError as exc:

        raise HTTPException(
            400, str(exc)
        ) from exc


@router.get("/{kb}/graph/dependency-history")
def dependency_history(
    kb: str,
    request: Request,
):

    check(request, kb)

    from core.dependency_revalidation import history

    return {
        "events": history(kb)
    }


@router.get("/{kb}/graph/claims/{claim_id}/dependencies")
def list_claim_dependencies(
    kb: str,
    claim_id: int,
    request: Request,
):

    check(request, kb)

    from contextlib import closing
    from core.wiki_engine import connect

    with closing(connect()) as db:

        graph.init(db)

        rows = db.execute("""
            SELECT d.*,
                   c.subject,
                   c.predicate,
                   c.value,
                   r.source,
                   r.version,
                   r.state AS revision_state,
                   c.review_status

            FROM knowledge_dependencies d

            JOIN claims c
              ON CAST(c.id AS TEXT) = d.to_id

            JOIN revisions r
              ON r.id = c.revision_id

            WHERE d.knowledge_base = ?
              AND r.knowledge_base = ?
              AND d.from_kind = 'claim'
              AND d.from_id = ?
              AND d.to_kind = 'claim'
              AND d.status != 'superseded'

            ORDER BY d.id

        """, (
            kb,
            kb,
            str(claim_id),
        )).fetchall()

        return {
            "dependencies": [
                dict(row)
                for row in rows
            ]
        }
