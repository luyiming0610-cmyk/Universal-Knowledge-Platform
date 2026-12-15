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

from fastapi import Depends, FastAPI, HTTPException, Request
from core.access_policy import BoundedBodyMiddleware, enforce_access, require_declared_route
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import uvicorn


app = FastAPI(
    title="Universal RAG Knowledge Platform",
    description="通用知识检索与智能问答服务",
    version="1.1.0",
    dependencies=[Depends(require_declared_route)],
)

app.include_router(knowledge_router)
app.include_router(conversation_router)
app.include_router(evaluation_router)
app.include_router(platform_router)
app.include_router(wiki_router)
app.include_router(auth_router)

app.middleware("http")(enforce_access)
app.add_middleware(BoundedBodyMiddleware)

@app.on_event("startup")
def start_task_center():
    auth.init()
    from core.privacy import startup_cleanup
    startup_cleanup()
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
        "version": "1.1.0",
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
        from core.privacy import enabled
        if (
            result.get("status") == "no_evidence"
            and not request.attachments
            and enabled("UKP_AUTO_GAP_FEEDBACK")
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
