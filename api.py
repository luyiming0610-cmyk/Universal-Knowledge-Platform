import os

from knowledge_api import router as knowledge_router
from conversation_api import router as conversation_router
from evaluation_api import router as evaluation_router
from platform_api import router as platform_router
from wiki_routes import router as wiki_router
from auth_api import router as auth_router
from core import auth
from core.task_center import recover as recover_tasks
from core import conversations

from getpass import getpass

from config import settings
from core.retriever import retrieve
from core.rag import answer_question
from core.rules import load_rules, save_rules

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import uvicorn


app = FastAPI(
    title="Universal RAG Knowledge Platform",
    description="通用知识检索与智能问答服务",
    version="1.0.0",
)

app.include_router(knowledge_router)
app.include_router(conversation_router)
app.include_router(evaluation_router)
app.include_router(platform_router)
app.include_router(wiki_router)
app.include_router(auth_router)

@app.middleware('http')
async def enforce_access(request:Request,call_next):
    path=request.url.path
    from core.backup import maintenance
    if maintenance() and request.method not in {'GET','HEAD'} and path not in {'/platform/backups'}:
        return JSONResponse({'detail':'Maintenance in progress'},status_code=503)
    if path in {'/health','/auth/login','/auth/register','/auth/registration','/openapi.json','/docs','/docs/oauth2-redirect','/redoc'}:
        return await call_next(request)
    header=request.headers.get('authorization','')
    try:
        if not header.startswith('Bearer '): raise ValueError('Bearer token required')
        user=auth.identity(header[7:])
    except ValueError as exc:
        return JSONResponse({'detail':str(exc)},status_code=401)
    request.state.identity=user
    parts=[part for part in path.split('/') if part]
    kb=None
    role='Viewer'
    if parts and parts[0] in {'platform','wiki'} and len(parts)>1:
        kb=parts[1]
        if parts[1] == 'backups':
            kb = None
            role = 'Administrator'

        elif request.method not in {'GET', 'HEAD'}:

            if any(
                action in parts
                for action in (
                    'review',
                    'revalidate',
                    'reopen',
                    'resolve',
                )
            ):
                role = 'Reviewer'

            elif any(
                action in parts
                for action in (
                    'profiles',
                    'apply-strategy',
                )
            ):
                role = 'Administrator'

            elif 'feedback' in parts:
                role = 'Viewer'

            else:
                role = 'Editor'

        elif 'tasks' in parts:
            role = 'Editor'
    elif parts and parts[0]=='knowledge-bases':
        kb=parts[1] if len(parts)>1 else None
        if request.method not in {'GET', 'HEAD'}:

            if (
                len(parts) == 1
                or 'rules' in parts
                or (
                    len(parts) == 2
                    and request.method == 'DELETE'
                )
            ):
                role = 'Administrator'
            else:
                role = 'Editor'

        elif 'rules' in parts:
            role = 'Editor'
    elif parts and parts[0]=='auth':
        role='Viewer'
    elif parts and parts[0] in {'search','ask','evaluation','conversations'}:
        if parts[0]=='evaluation': role='Editor'
        query_kb = request.query_params.get(
            'knowledge_base'
        )

        if request.method in {'GET', 'HEAD'}:
            kb = query_kb

        else:
            try:
                body = await request.json()
                body_kb = (
                    body.get('knowledge_base')
                    if isinstance(body, dict)
                    else None
                )
            except (ValueError, AttributeError):
                body_kb = None

            if (
                query_kb is not None
                and body_kb is not None
                and query_kb != body_kb
            ):
                return JSONResponse(
                    {'detail': 'Knowledge base mismatch'},
                    status_code=400,
                )

            kb = body_kb or query_kb

        if parts[0] == 'evaluation' and not kb:
            return JSONResponse(
                {'detail': 'Knowledge base required'},
                status_code=400,
            )
        if parts[0] in {'search','ask'} and not kb: kb=settings.knowledge_base
    if user['role'] == 'Service':

        allowed_service_routes = {
            ('POST', '/search'),
            ('GET', '/knowledge-bases'),
        }

        if (
            request.method,
            path.rstrip('/'),
        ) not in allowed_service_routes:

            return JSONResponse(
                {'detail': 'Service credential is read-only'},
                status_code=403,
            )
    if role=='Administrator' and user['role']!='Administrator':
        return JSONResponse({'detail':'Administrator required'},status_code=403)
    if kb and not auth.permitted(user,kb,role):
        return JSONResponse({'detail':'Knowledge base access denied'},status_code=403)
    response=await call_next(request)
    if request.method in {'POST','PUT','PATCH','DELETE'} and response.status_code<400 and parts and parts[0] in {'knowledge-bases','platform','wiki','auth'}:
        auth.audit(user['id'],request.method+' '+path,kb)
    return response

@app.on_event("startup")
def start_task_center():
    auth.init()
    recover_tasks()

# 统一请求数据结构
class ChatAttachment(BaseModel):

    filename: str = Field(
        min_length=1,
        max_length=150,
    )

    content_b64: str = Field(
        min_length=1,
        max_length=7000000,
    )


class SearchRequest(BaseModel):

    question: str = Field(
        min_length=1,
        max_length=10000,
    )

    knowledge_base: str = Field(
        default=settings.knowledge_base,
        min_length=1,
        max_length=100,
    )

    top_k: int | None = Field(
        default=None,
        ge=1,
        le=100,
    )

    filters: dict[str, str | int | float | bool] = Field(
        default_factory=dict
    )

    max_distance: float | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
    )
    mode: str | None = None
    rerank_enabled: bool | None = None
    candidate_count: int | None = Field(default=None, ge=1, le=100)
    rerank_model: str | None = None
    session_id: str | None = None

    attachments: list[ChatAttachment] = Field(
        default_factory=list,
        max_length=3,
    )


# 服务健康检查
@app.get("/health")
def health():

    return {
        "status": "running",
        "service": "RAG Knowledge Platform",
        "version": "1.0.0",
        "embedding_model": settings.embedding_model,
        "llm_model": settings.llm_model,
        "llm_key_configured": bool(
            os.getenv("DEEPSEEK_API_KEY") or os.getenv("LLM_API_KEY")
        ),
    }


# 纯知识检索
@app.post("/search")
def search(request: SearchRequest):

    if request.attachments:
        raise HTTPException(
            400,
            "Attachments are supported by /ask only",
        )

    try:

        results = retrieve(
            question=request.question,
            knowledge_base=request.knowledge_base,
            top_k=request.top_k or load_rules(request.knowledge_base)["retrieval"]["top_k"],
            filters=request.filters,
            mode=request.mode,
            rerank_enabled=request.rerank_enabled,
            candidate_count=request.candidate_count,
            rerank_model=request.rerank_model,
        )

        if request.max_distance is not None:

            results = [
                item for item in results
                if item["distance"] is None or item["distance"] <= request.max_distance
            ]

        return {
            "status": (
                "success" if results
                else "no_evidence"
            ),
            "question": request.question,
            "knowledge_base": request.knowledge_base,
            "count": len(results),
            "strategy_trace": results[0].get("adaptive_trace") if results else None,
            "results": results,
        }

    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="检索参数不合法",
        )

    except Exception as exc:

        print(
            f"检索失败：{type(exc).__name__}"
        )

        raise HTTPException(
            status_code=500,
            detail="知识检索失败",
        )


# 完整RAG问答
@app.post("/ask")
def ask(request: SearchRequest, context: Request):

    if not (os.getenv("DEEPSEEK_API_KEY") or os.getenv("LLM_API_KEY")):

        raise HTTPException(
            status_code=503,
            detail="尚未配置大模型 API Key",
        )

    try:
        if request.session_id:
            conversations.get_session(request.session_id,request.knowledge_base,context.state.identity['id'])

        attachment_results = []

        if request.attachments:

            rules = load_rules(request.knowledge_base)

            # 不允许临时附件绕过知识库强制过滤策略。

            if rules["required_filters"] or request.filters:

                raise HTTPException(
                    400,
                    "Attachments unavailable for filtered queries",
                )

            from core.chat_attachments import parse_attachments

            try:

                attachment_results = parse_attachments(
                    request.attachments,
                    request.knowledge_base,
                )

            except ValueError as exc:

                raise HTTPException(
                    400,
                    str(exc),
                ) from exc

        result = answer_question(
            question=request.question,
            knowledge_base=request.knowledge_base,
            top_k=request.top_k or load_rules(request.knowledge_base)["retrieval"]["top_k"],
            filters=request.filters,
            max_distance=request.max_distance,
            mode=request.mode,
            rerank_enabled=request.rerank_enabled,
            candidate_count=request.candidate_count,
            session_id=request.session_id,
            rerank_model=request.rerank_model,
            attachment_results=attachment_results,
        )
        if (
            result.get("status") == "no_evidence"
            and not request.attachments
        ):
            from core.feedback import submit as submit_feedback
            submit_feedback(request.knowledge_base,"gap",request.question)
        if request.session_id:
            conversations.append_pair(request.session_id, request.knowledge_base,
                                      request.question, result["answer"], result["sources"],result.get('retrieval_trace'))
        return result

    except HTTPException:

        raise

    except ValueError:

        raise HTTPException(
            status_code=400,
            detail="问答参数不合法",
        )

    except Exception as exc:

        print(
            f"问答失败：{type(exc).__name__}"
        )

        raise HTTPException(
            status_code=500,
            detail="知识库问答失败",
        )


# 本地启动
if __name__ == "__main__":

    key = os.getenv(
        "DEEPSEEK_API_KEY", ""
    ).strip()

    if not key:

        key = getpass(
            "请输入 DeepSeek API Key"
            "（直接回车仅启用检索）："
        ).strip()

    if key:

        if (
            not key.isascii()
            or not all(
                33 <= ord(c) <= 126
                for c in key
            )
        ):
            raise ValueError(
                "API Key 格式异常"
            )

        os.environ["DEEPSEEK_API_KEY"] = key

    print("知识库 API 服务启动")
    print("接口文档：http://127.0.0.1:8000/docs")

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8000,
    )
