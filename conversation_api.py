from fastapi import APIRouter, HTTPException, Depends, Request
from core.local_access import require_local
from pydantic import BaseModel, Field
from knowledge_api import get_directory
from core import conversations as store

router = APIRouter(prefix="/conversations", tags=["Conversations"], dependencies=[Depends(require_local)])

class CreateSession(BaseModel):
    knowledge_base: str
    title: str = Field(default="New conversation", min_length=1, max_length=120)

class RenameSession(BaseModel):
    knowledge_base: str
    title: str = Field(min_length=1, max_length=120)

@router.get("")
def list_conversations(knowledge_base: str, context: Request):
    get_directory(knowledge_base)
    return {"sessions": store.list_sessions(knowledge_base,context.state.identity['id'])}

@router.post("")
def create_conversation(request: CreateSession, context: Request):
    get_directory(request.knowledge_base)
    return store.create(request.knowledge_base, request.title,context.state.identity['id'])

@router.get("/{session_id}")
def get_conversation(session_id: str, knowledge_base: str, context: Request):
    try:
        store.get_session(session_id,knowledge_base,context.state.identity['id'])
        return {"session": store.get_session(session_id, knowledge_base),
                "messages": store.messages(session_id, knowledge_base)}
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc

@router.patch("/{session_id}")
def rename_conversation(session_id: str, request: RenameSession, context: Request):
    try:
        store.get_session(session_id,request.knowledge_base,context.state.identity['id'])
        return store.rename(session_id, request.knowledge_base, request.title)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc

@router.delete("/{session_id}")
def delete_conversation(session_id: str, knowledge_base: str, context: Request):
    try:
        store.get_session(session_id,knowledge_base,context.state.identity['id'])
        store.delete(session_id, knowledge_base)
        return {"status": "success"}
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
