"""LLM provider abstraction — OpenAI-compatible API.

Supports any endpoint that implements the OpenAI chat-completions contract
(OpenAI, Azure, Ollama, vLLM, LM Studio, etc.). The provider never sees
database passwords or connection strings.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from backend.models import UsageStats
from backend.utils.logger import get_logger

log = get_logger("llm")


class LLMConfig(BaseModel):
    api_key: str = ""
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    temperature: Optional[float] = Field(0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(2048, ge=64, le=16384)
    timeout_s: float = Field(60.0, ge=5.0, le=300.0)

    @classmethod
    def from_settings(cls, s: Any) -> "LLMConfig":
        return cls(
            api_key=s.llm_api_key or "",
            base_url=(s.llm_base_url or "").strip() or "https://api.openai.com/v1",
            model=s.llm_model,
            temperature=s.llm_temperature,
            max_tokens=s.llm_max_tokens,
            timeout_s=getattr(s, "llm_timeout_s", 60.0),
        )

    @property
    def configured(self) -> bool:
        return bool(self.api_key) or "localhost" in self.base_url or "127.0.0.1" in self.base_url


@dataclass
class LLMResponse:
    content: str
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    raw: Dict[str, Any] = field(default_factory=dict)


def _openai():
    try:
        import openai  # type: ignore

        return openai
    except ImportError:
        return None


def call_llm(cfg: LLMConfig, system: str, user: str) -> LLMResponse:
    """Send a chat-completion request. Falls back to ``httpx`` if ``openai`` is not installed."""
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]

    openai = _openai()
    if openai is not None:
        return _call_via_openai(cfg, messages, openai)
    return _call_via_httpx(cfg, messages)


def _call_via_openai(cfg: LLMConfig, messages: List[Dict], openai: Any) -> LLMResponse:
    client = openai.OpenAI(
        api_key=cfg.api_key or "not-needed",
        base_url=cfg.base_url,
        timeout=cfg.timeout_s,
    )
    kwargs: Dict[str, Any] = {
        "model": cfg.model,
        "messages": messages,
        "max_tokens": cfg.max_tokens,
    }
    if cfg.temperature is not None:
        kwargs["temperature"] = cfg.temperature
    start = time.perf_counter()
    resp = client.chat.completions.create(**kwargs)
    latency = (time.perf_counter() - start) * 1000
    choice = resp.choices[0]
    usage = resp.usage
    return LLMResponse(
        content=choice.message.content or "",
        model=resp.model or cfg.model,
        prompt_tokens=usage.prompt_tokens if usage else 0,
        completion_tokens=usage.completion_tokens if usage else 0,
        latency_ms=latency,
        raw=resp.model_dump() if hasattr(resp, "model_dump") else {},
    )


def _call_via_httpx(cfg: LLMConfig, messages: List[Dict]) -> LLMResponse:
    """Pure-httpx fallback for environments without the openai package."""
    import httpx  # type: ignore

    url = f"{cfg.base_url.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key}"
    body: Dict[str, Any] = {
        "model": cfg.model,
        "messages": messages,
        "max_tokens": cfg.max_tokens,
    }
    if cfg.temperature is not None:
        body["temperature"] = cfg.temperature
    start = time.perf_counter()
    r = httpx.post(url, json=body, headers=headers, timeout=cfg.timeout_s)
    latency = (time.perf_counter() - start) * 1000
    r.raise_for_status()
    data = r.json()
    choice = data["choices"][0]
    usage = data.get("usage", {})
    return LLMResponse(
        content=choice["message"]["content"],
        model=data.get("model", cfg.model),
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        latency_ms=latency,
        raw=data,
    )
