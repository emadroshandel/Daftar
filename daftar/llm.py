"""Minimal client for a local LLM: Ollama native API or any OpenAI-compatible server (llama.cpp)."""
from __future__ import annotations

import json
import re

import httpx

from .config import LLMConfig

_THINK = re.compile(r"<think>.*?</think>", re.S)
_FENCE = re.compile(r"^```(?:json|markdown|md)?\s*|\s*```$", re.S)


class LLMError(RuntimeError):
    pass


def _clean(text: str) -> str:
    text = _THINK.sub("", text or "").strip()
    return _FENCE.sub("", text).strip()


def _extract_json(text: str) -> dict:
    text = _clean(text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise


class LLMClient:
    def __init__(self, cfg: LLMConfig):
        self.cfg = cfg
        headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
        self.http = httpx.Client(base_url=cfg.base_url.rstrip("/"), timeout=cfg.timeout_s, headers=headers)

    def chat(self, system: str, user: str, schema: dict | None = None, temperature: float | None = None) -> str:
        temp = self.cfg.temperature if temperature is None else temperature
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        try:
            if self.cfg.backend == "ollama":
                body = {
                    "model": self.cfg.model,
                    "messages": msgs,
                    "stream": False,
                    "think": False,
                    "keep_alive": self.cfg.keep_alive,
                    "options": {"temperature": temp, "num_ctx": self.cfg.num_ctx},
                }
                if schema:
                    body["format"] = schema
                r = self.http.post("/api/chat", json=body)
                if r.status_code == 400 and "think" in r.text:  # model without thinking support
                    body.pop("think")
                    r = self.http.post("/api/chat", json=body)
                r.raise_for_status()
                return _clean(r.json()["message"]["content"])
            body = {
                "model": self.cfg.model,
                "messages": msgs,
                "temperature": temp,
                "chat_template_kwargs": {"enable_thinking": False},
            }
            if schema:
                body["response_format"] = {"type": "json_schema", "json_schema": {"name": "out", "schema": schema}}
            r = self.http.post("/v1/chat/completions", json=body)
            r.raise_for_status()
            return _clean(r.json()["choices"][0]["message"]["content"])
        except httpx.HTTPError as e:
            raise LLMError(f"LLM request failed ({self.cfg.backend} @ {self.cfg.base_url}): {e}") from e

    def chat_json(self, system: str, user: str, schema: dict) -> dict:
        last = None
        for attempt in range(2):
            raw = self.chat(system, user, schema=schema, temperature=0 if attempt else None)
            try:
                return _extract_json(raw)
            except (json.JSONDecodeError, ValueError) as e:
                last = e
        raise LLMError(f"LLM did not return valid JSON: {last}")

    def health(self) -> str:
        try:
            if self.cfg.backend == "ollama":
                tags = self.http.get("/api/tags", timeout=10).json()
                names = [m["name"] for m in tags.get("models", [])]
                ok = self.cfg.model in names or any(n.startswith(self.cfg.model) for n in names)
                return f"Ollama up. Model '{self.cfg.model}' {'found' if ok else 'NOT found — run: ollama pull ' + self.cfg.model}"
            models = self.http.get("/v1/models", timeout=10).json()
            return f"OpenAI-compatible server up: {[m.get('id') for m in models.get('data', [])]}"
        except Exception as e:  # noqa: BLE001
            return f"LLM not reachable at {self.cfg.base_url}: {e}"
