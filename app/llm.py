"""LLM_MODE=openai uses the real model; LLM_MODE=fake (or no key) uses deterministic stand-ins."""
import os
from functools import lru_cache


def llm_mode() -> str:
    mode = os.getenv("LLM_MODE", "").strip().lower()
    if mode in ("openai", "fake"):
        return mode
    return "openai" if os.getenv("OPENAI_API_KEY") else "fake"


def model_name() -> str:
    return os.getenv("MODEL", "gpt-4o-mini") if llm_mode() == "openai" else "fake-rules-v1"


@lru_cache(maxsize=1)
def get_client():
    from openai import OpenAI
    return OpenAI(timeout=30, max_retries=2)
