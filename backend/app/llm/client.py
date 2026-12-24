"""Provider-agnostic LLM client.

Talks to any OpenAI-compatible chat-completions endpoint (Gemini, Groq,
OpenRouter, a local Ollama), so changing provider is a settings change:
LLM_PROVIDER / LLM_MODEL / LLM_API_KEY (or LLM_BASE_URL for anything else).

The only operation the outreach agent needs is "answer with JSON matching
this schema". The model is given no tools, so text it reads (websites,
later: replies) cannot make it do anything except produce a draft.
"""
from __future__ import annotations

import copy
import json
import time
from typing import Any, Callable, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import settings

PROVIDER_BASE_URLS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "http://localhost:11434/v1",
}

RETRY_STATUS = {429, 500, 502, 503, 504}
# Waits between tries of one call. Kept short: a lead needs three to five
# calls, and a person is watching a "Preparing" badge the whole time.
BACKOFF_SECONDS = (5, 20)
MAX_RETRY_AFTER = 60

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """The model call failed or returned something unusable."""


class LLMNotConfigured(LLMError):
    pass


class LLMUnavailable(LLMError):
    """Overloaded, timing out or out of quota: worth trying another model."""


class LLMRateLimited(LLMUnavailable):
    pass


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic's schema, reshaped to what strict structured-output modes
    accept: `$ref`s inlined, every property required, no extra properties."""
    schema = copy.deepcopy(model.model_json_schema())
    defs = schema.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return walk(copy.deepcopy(defs[node["$ref"].rsplit("/", 1)[-1]]))
        node = {k: walk(v) for k, v in node.items() if k not in ("title", "default")}
        if node.get("type") == "object":
            node["required"] = list(node.get("properties", {}))
            node["additionalProperties"] = False
        return node

    return walk(schema)


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return text.strip()


class LLMClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        model: str,
        fallback_model: str | None = None,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._fallback_model = fallback_model if fallback_model != model else None
        self.calls = 0
        self._api_key = api_key
        self._http = http or httpx.Client(timeout=60.0)
        self._sleep = sleep
        # Flipped off the first time a provider rejects a JSON-schema
        # response format; we then ask for a plain JSON object instead.
        self._schema_mode = True

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> T:
        json_schema = strict_json_schema(schema)
        system_text = (
            f"{system}\n\nAnswer with one JSON object and nothing else. It must match this JSON schema:\n"
            f"{json.dumps(json_schema)}"
        )
        messages = [{"role": "system", "content": system_text}, {"role": "user", "content": user}]

        last_error = ""
        for _attempt in range(2):
            content = self._chat(messages, schema.__name__, json_schema)
            try:
                return schema.model_validate_json(_strip_code_fence(content))
            except ValidationError as exc:
                last_error = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:5])
                messages = messages + [
                    {"role": "assistant", "content": content},
                    {
                        "role": "user",
                        "content": f"That did not match the schema ({last_error}). Send the corrected JSON object only.",
                    },
                ]
        raise LLMError(f"The model's answer did not match the expected format ({last_error}).")

    def _chat(self, messages: list[dict[str, str]], name: str, json_schema: dict[str, Any]) -> str:
        try:
            return self._chat_with(self.model, messages, name, json_schema)
        except LLMUnavailable:
            if not self._fallback_model:
                raise
            # Stay on the fallback for the rest of this job rather than
            # waiting out the main model's backoff on every call.
            self.model, self._fallback_model = self._fallback_model, None
            return self._chat_with(self.model, messages, name, json_schema)

    def _chat_with(self, model: str, messages: list[dict[str, str]], name: str, json_schema: dict[str, Any]) -> str:
        payload: dict[str, Any] = {"model": model, "messages": messages}
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

        # With a fallback model waiting, give up on a struggling model sooner.
        retries = 1 if self._fallback_model and model == self.model else len(BACKOFF_SECONDS)
        for attempt in range(retries + 1):
            last_attempt = attempt == retries
            if self._schema_mode:
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": name, "schema": json_schema, "strict": True},
                }
            else:
                payload["response_format"] = {"type": "json_object"}

            self.calls += 1
            try:
                res = self._http.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
            except httpx.TimeoutException as exc:
                if last_attempt:
                    raise LLMUnavailable("The model took too long to answer. Try again later.") from exc
                self._sleep(BACKOFF_SECONDS[attempt])
                continue
            except httpx.RequestError as exc:
                raise LLMError(f"Could not reach the model provider ({type(exc).__name__}).") from exc

            if res.status_code == 400 and self._schema_mode:
                self._schema_mode = False
                continue
            if res.status_code in RETRY_STATUS:
                if last_attempt:
                    if res.status_code == 429:
                        raise LLMRateLimited("The model's free usage limit was reached. Try again later.")
                    raise LLMUnavailable("The model is overloaded right now. Try again later.")
                self._sleep(self._retry_delay(res, attempt))
                continue
            if res.status_code in (401, 403):
                raise LLMNotConfigured("The model provider rejected the API key.")
            if res.status_code == 404:
                raise LLMNotConfigured(f"The model provider does not know the model '{model}'.")
            if res.status_code >= 400:
                raise LLMError(f"The model provider returned HTTP {res.status_code}.")

            try:
                choice = res.json()["choices"][0]
                content = choice["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise LLMError("The model provider sent an answer in an unexpected shape.") from exc
            if choice.get("finish_reason") == "length":
                raise LLMError("The model's answer was cut off.")
            if not isinstance(content, str) or not content.strip():
                raise LLMError("The model returned an empty answer.")
            return content

        raise LLMError("The model provider kept rejecting the request.")

    @staticmethod
    def _retry_delay(res: httpx.Response, attempt: int) -> float:
        try:
            return min(float(res.headers.get("retry-after", "")), MAX_RETRY_AFTER)
        except ValueError:
            return BACKOFF_SECONDS[attempt]


def llm_configured() -> bool:
    return bool(settings.llm_key) or settings.llm_provider == "ollama" or bool(settings.llm_base_url and settings.llm_api_key)


def get_llm() -> LLMClient:
    base_url = settings.llm_base_url or PROVIDER_BASE_URLS.get(settings.llm_provider)
    if not base_url:
        raise LLMNotConfigured(f"Unknown LLM_PROVIDER '{settings.llm_provider}' and no LLM_BASE_URL set.")
    if not llm_configured():
        raise LLMNotConfigured("No model API key is configured.")
    return LLMClient(
        base_url=base_url,
        api_key=settings.llm_key,
        model=settings.llm_model,
        fallback_model=settings.llm_fallback_model,
    )
