"""Два протоколи: Anthropic Messages API та сумісний з OpenAI Chat Completions (OpenAI, Ollama, LM Studio, vLLM)."""

import json

import httpx

from ..errors import AppError, Unavailable

ANTHROPIC_VERSION = "2026-10-21"
DEFAULT_URL = {"anthropic": "https://api.anthropic.com", "openai": "https://api.openai.com/v1"}
DEFAULT_MODEL = {"anthropic": "claude-sonnet-5-6", "openai": None}

_str = {"type": "string"}


def _obj(**props) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


SCHEMA = _obj(
    answer=_str,
    facts={"type": "array", "items": _obj(text=_str, refs={"type": "array", "items": _str})},
    assumptions={"type": "array", "items": _obj(text=_str, confidence={"type": "string", "enum": ["low", "medium", "high"]}, basis=_str)},
    unknowns={"type": "array", "items": _str},
)


class AiConfig:
    def __init__(self, provider: str | None, api_key: str | None, model: str | None, base_url: str | None, max_tokens: int):
        self.provider, self.api_key, self.max_tokens = provider, api_key, max_tokens
        self.model = model or (DEFAULT_MODEL.get(provider) if provider else None)
        self.base_url = (base_url or DEFAULT_URL.get(provider or "", "")).rstrip("/")

    @property
    def problem(self) -> str | None:
        if not self.provider:
            return "Не вибрано постачальника ШІ"
        if not self.model:
            return "Не вказано модель"
        if not self.api_key and self.base_url in DEFAULT_URL.values():
            return "Не додано ключ API"
        return None


async def ask(cfg: AiConfig, system: str, messages: list[dict]) -> tuple[dict, dict]:
    if cfg.problem:
        raise Unavailable(f"{cfg.problem}. Зробіть це в налаштуваннях")
    if cfg.provider == "anthropic":
        url = cfg.base_url + "/v1/messages"
        headers = {"x-api-key": cfg.api_key or "", "anthropic-version": ANTHROPIC_VERSION}
        body = {"model": cfg.model, "max_tokens": cfg.max_tokens, "system": system, "messages": messages,
                "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}}}
    else:
        url = cfg.base_url + "/chat/completions"
        headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
        body = {"model": cfg.model, "messages": [{"role": "system", "content": system}, *messages],
                "response_format": {"type": "json_schema", "json_schema": {"name": "research", "strict": True, "schema": SCHEMA}}}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=10)) as http:
            r = await http.post(url, json=body, headers=headers)
    except httpx.TimeoutException as exc:
        raise Unavailable("Сервіс ШІ не відповів вчасно") from exc
    except httpx.HTTPError as exc:
        raise Unavailable(f"Немає з'єднання із сервісом ШІ: {httpx.URL(url).host}") from exc
    if r.status_code != 200:
        raise AppError(_explain(r), 502, "ai_error")
    try:
        data = r.json()
        if cfg.provider == "anthropic":
            if data.get("stop_reason") == "max_tokens":
                raise AppError("Відповідь ШІ обірвано через ліміт AI_MAX_TOKENS", 502, "ai_error")
            if data.get("stop_reason") == "refusal":
                raise AppError("Модель відмовилася відповідати на цей запит", 422, "ai_refusal")
            text = "".join(b["text"] for b in data["content"] if b["type"] == "text")
            usage = {"input": data["usage"]["input_tokens"], "output": data["usage"]["output_tokens"]}
        else:
            text = data["choices"][0]["message"]["content"]
            u = data.get("usage") or {}
            usage = {"input": u.get("prompt_tokens"), "output": u.get("completion_tokens")}
        parsed = json.loads(text)
        out = {
            "answer": str(parsed["answer"]),
            "facts": [{"text": str(f["text"]), "refs": [str(x) for x in f.get("refs", [])]} for f in parsed.get("facts", [])],
            "assumptions": [{"text": str(a["text"]), "confidence": a.get("confidence") if a.get("confidence") in ("low", "medium", "high") else "low",
                             "basis": str(a.get("basis", ""))} for a in parsed.get("assumptions", [])],
            "unknowns": [str(u) for u in parsed.get("unknowns", [])],
        }
    except (KeyError, ValueError, TypeError, IndexError, AttributeError) as exc:
        raise AppError("Сервіс ШІ повернув відповідь у неочікуваному форматі", 502, "ai_error") from exc
    return out, {"model": data.get("model", cfg.model), "usage": usage}


def _explain(r: httpx.Response) -> str:
    try:
        err = r.json().get("error")
        detail = err.get("message") if isinstance(err, dict) else str(err)
    except (ValueError, AttributeError):
        detail = None
    reason = {401: "ключ API недійсний", 403: "ключ не має доступу до цієї моделі", 404: "модель або адресу не знайдено",
              429: "вичерпано ліміт запитів або коштів"}.get(r.status_code, f"код {r.status_code}")
    return f"Сервіс ШІ відхилив запит: {reason}" + (f" ({detail[:200]})" if detail else "")
