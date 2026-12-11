from functools import lru_cache

from config import settings
import os

from langchain_deepseek import ChatDeepSeek


@lru_cache(maxsize=1)
def get_llm():

    if os.getenv("LLM_API_BASE"):
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=os.getenv("LLM_MODEL", settings.llm_model),
                          base_url=os.environ["LLM_API_BASE"],
                          api_key=os.environ.get("LLM_API_KEY", ""), temperature=0)

    return ChatDeepSeek(
        model=os.getenv("LLM_MODEL", settings.llm_model),
        temperature=0,
        max_tokens=2048,
        timeout=60,
        max_retries=2,
    )
