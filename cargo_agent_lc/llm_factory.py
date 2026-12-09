"""模型装配：有 key 走 LangChain ChatOpenAI（兼容任意 OpenAI 协议网关），没有就返回 None。

返回 None 不代表不可用——确定性路由会接管（见 agent.py 的双路径设计）。
"""
from __future__ import annotations

import os


def build_chat_model():
    try:
        from langchain_openai import ChatOpenAI
    except ImportError:  # pragma: no cover
        return None
    deepseek_key = os.getenv("DEEPSEEK_API_KEY")
    api_key = os.getenv("LLM_API_KEY") or deepseek_key or os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    base_url = os.getenv("LLM_BASE_URL")
    if not base_url and deepseek_key:
        base_url = "https://api.deepseek.com"
    is_deepseek = bool(deepseek_key or (base_url and "deepseek" in base_url.lower()))
    kwargs: dict = {
        "model": os.getenv("LLM_MODEL") or (
            "deepseek-flash" if is_deepseek else "gpt-4o-mini"),
        "api_key": api_key,
        "temperature": 0,
        "timeout": 30,
    }
    if base_url:
        kwargs["base_url"] = base_url
    try:
        return ChatOpenAI(**kwargs)
    except Exception:
        return None
