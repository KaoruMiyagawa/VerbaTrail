"""Local model configuration and privacy-safe provider checks."""
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, SecretStr, model_validator, field_validator
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy import inspect
from sqlalchemy.orm import Session
from urllib.parse import urlparse

from app.api.v1.dependencies import get_db
from app.config import Settings, get_settings
from app.model_provider import ModelProviderError, OpenAICompatibleProvider, OllamaProvider, ModelRequest
from app.model_provider.local_config import read_settings, safe_view, write_settings
from app.model_provider.schemas import ModelResponse
from app.persistence.models import AdaptiveStudyDecision, ModelCall

router = APIRouter(prefix="/model-settings", tags=["model-settings"])


class ModelSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_url: HttpUrl
    model_name: str = Field(min_length=1, max_length=100)
    api_key: SecretStr | None = None
    clear_api_key: bool = False
    enabled: bool
    token_budget: int = Field(ge=0, le=100_000)
    per_call_tokens: int = Field(ge=64, le=8192)

    @field_validator("base_url")
    @classmethod
    def reject_url_credentials(cls, value):
        if value.username or value.password:
            raise ValueError("API Base URL must not contain credentials. Save the API Key in its own field.")
        return value


class PingResponse(BaseModel):
    ok: bool
    model: str
    latency_ms: int
    prompt_tokens: int
    completion_tokens: int


@router.get("")
def get_model_settings(settings: Settings = Depends(get_settings)):
    values = safe_view(settings)
    values["recent_calls"] = _recent(settings)
    return values


def _recent(settings):
    from app.api.v1.dependencies import get_or_create_engine_and_factory
    _, factory = get_or_create_engine_and_factory(settings)
    with factory() as db:
        rows = db.scalars(select(ModelCall).order_by(ModelCall.created_at.desc()).limit(30)).all()
        has_decisions = inspect(db.get_bind()).has_table(AdaptiveStudyDecision.__tablename__)
        decisions = (db.scalars(select(AdaptiveStudyDecision).where(AdaptiveStudyDecision.mode == "model")
                     .order_by(AdaptiveStudyDecision.created_at.desc()).limit(30)).all() if has_decisions else [])
        merged = [
            (
                row.created_at.isoformat() if row.created_at else "",
                {"provider": row.provider_name, "model": row.model_name, "status": row.status,
                 "latency_ms": row.latency_ms, "total_tokens": row.total_tokens,
                 "failure": row.error_code},
            )
            for row in rows
        ]
        merged.extend(
            (
                row.created_at.isoformat() if row.created_at else "",
                {"provider": "A1", "model": row.model_audit.get("model", "configured model"),
                 "status": row.state, "latency_ms": row.model_audit.get("latency_ms", 0),
                 "total_tokens": row.charged_tokens,
                 "failure": row.model_audit.get("fallback")},
            )
            for row in decisions
        )
        merged.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in merged[:30]]


@router.put("")
def update_model_settings(payload: ModelSettingsUpdate):
    old = read_settings()
    key = payload.api_key.get_secret_value().strip() if payload.api_key else ""
    saved_key = "" if payload.clear_api_key else key or old.get("model_api_key", "")
    base_url = str(payload.base_url).rstrip("/")
    local = urlparse(base_url).hostname in {"localhost", "127.0.0.1", "::1"}
    settings = {"model_provider": "ollama" if local else "openai_compatible", "model_base_url": base_url,
        "model_name": payload.model_name.strip(), "model_api_key": saved_key,
        "allow_remote_model_calls": payload.enabled, "adaptive_study_daily_token_budget": payload.token_budget,
        "model_max_tokens_per_call": payload.per_call_tokens}
    if not payload.enabled:
        settings["allow_remote_model_calls"] = False
    write_settings(settings)
    get_settings.cache_clear()
    result = safe_view(get_settings())
    result["recent_calls"] = _recent(get_settings())
    return result


@router.post("/test", response_model=PingResponse)
def test_model_connection(settings: Settings = Depends(get_settings)):
    local = urlparse(settings.model_base_url).hostname in {"localhost", "127.0.0.1", "::1"}
    if not local and not settings.model_api_key.strip():
        raise HTTPException(409, "请先保存 API Key，再测试连接。")
    provider = (OllamaProvider(base_url=settings.model_base_url, model_name=settings.model_name,
        api_key=settings.model_api_key, timeout_seconds=settings.model_timeout_seconds,
        max_tokens_per_call=settings.model_max_tokens_per_call, allow_remote_calls=True)
        if local
        else OpenAICompatibleProvider(base_url=settings.model_base_url, model_name=settings.model_name,
        api_key=settings.model_api_key, timeout_seconds=settings.model_timeout_seconds,
        max_tokens_per_call=settings.model_max_tokens_per_call, allow_remote_calls=True))
    class Ping(BaseModel):
        ok: bool
    try:
        response = provider.generate_structured(ModelRequest(prompt_version="settings-ping-v1",
            system_prompt="Return JSON with ok set to true.", user_prompt="Connection check. Do not include other data.",
            max_tokens=min(64, settings.model_max_tokens_per_call), max_attempts=1), Ping)
    except ModelProviderError as error:
        raise HTTPException(502, error.redacted_message) from error
    if not response.parsed_output.ok:
        raise HTTPException(502, "模型连接成功，但健康检查响应未通过验证。")
    return PingResponse(ok=True, model=response.model_name, latency_ms=response.latency_ms,
        prompt_tokens=response.usage.prompt_tokens, completion_tokens=response.usage.completion_tokens)


@router.get("/calls")
def model_calls(db: Session = Depends(get_db)):
    rows = db.scalars(select(ModelCall).order_by(ModelCall.created_at.desc()).limit(100)).all()
    merged = [
        (
            row.created_at.isoformat() if row.created_at else "",
            {"provider": row.provider_name, "model": row.model_name, "prompt_version": row.prompt_version,
             "status": row.status, "latency_ms": row.latency_ms, "prompt_tokens": row.prompt_tokens,
             "completion_tokens": row.completion_tokens, "total_tokens": row.total_tokens,
             "failure": row.error_code},
        )
        for row in rows
    ]
    has_decisions = inspect(db.get_bind()).has_table(AdaptiveStudyDecision.__tablename__)
    decisions = (db.scalars(select(AdaptiveStudyDecision).where(AdaptiveStudyDecision.mode == "model")
                 .order_by(AdaptiveStudyDecision.created_at.desc()).limit(100)).all() if has_decisions else [])
    merged.extend(
        (
            row.created_at.isoformat() if row.created_at else "",
            {"provider": "A1", "model": row.model_audit.get("model", "configured model"),
             "prompt_version": "adaptive-study-v1", "status": row.state,
             "latency_ms": row.model_audit.get("latency_ms", 0), "prompt_tokens": row.model_audit.get("reported_tokens", 0),
             "completion_tokens": 0, "total_tokens": row.charged_tokens,
             "failure": row.model_audit.get("fallback")},
        )
        for row in decisions
    )
    merged.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in merged[:100]]
