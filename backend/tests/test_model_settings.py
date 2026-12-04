from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app
from app.model_provider import ModelResponse, TokenUsage


def test_model_settings_are_private_and_take_effect(tmp_path, monkeypatch, test_settings):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    get_settings.cache_clear()
    app = create_app(test_settings)
    with TestClient(app) as client:
        saved = client.put("/api/v1/model-settings", json={
            "base_url": "https://example.invalid/v1", "model_name": "test-model",
            "api_key": "never-log-this-key", "enabled": True, "token_budget": 2000,
            "per_call_tokens": 512,
        })
        assert saved.status_code == 200, saved.text
        assert saved.json()["has_api_key"] is True
        assert "model_api_key" not in saved.text and "never-log-this-key" not in saved.text
        stored = tmp_path / "VerbaTrail" / "model-settings.json"
        raw = stored.read_text(encoding="utf-8")
        assert "never-log-this-key" not in raw and "api_key_dpapi" in raw
        assert get_settings().model_api_key == "never-log-this-key"
        disabled = client.put("/api/v1/model-settings", json={
            "base_url": "https://example.invalid/v1", "model_name": "test-model",
            "enabled": False, "token_budget": 0, "per_call_tokens": 64,
        })
        assert disabled.status_code == 200
        assert disabled.json()["has_api_key"] is True
        assert get_settings().allow_remote_model_calls is False
        cleared = client.put("/api/v1/model-settings", json={
            "base_url": "https://example.invalid/v1", "model_name": "test-model",
            "enabled": False, "token_budget": 0, "per_call_tokens": 64, "clear_api_key": True,
        })
        assert cleared.status_code == 200 and not cleared.json()["has_api_key"]
        get_settings.cache_clear()


def test_model_connection_test_sends_only_fixed_health_prompt(tmp_path, monkeypatch, test_settings):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    get_settings.cache_clear()
    from app.api.v1 import model_settings

    class Provider:
        provider_name = "test"
        model_name = "test-model"
        def __init__(self, **kwargs):
            pass
        def generate_structured(self, request, schema):
            assert "learning" not in request.user_prompt.lower()
            return ModelResponse(parsed_output=schema(ok=True), raw_json={"ok": True},
                provider_name="test", model_name="test-model", prompt_version=request.prompt_version,
                usage=TokenUsage(prompt_tokens=3, completion_tokens=2), redacted_summary="health check")

    monkeypatch.setattr(model_settings, "OpenAICompatibleProvider", Provider)
    monkeypatch.setattr(model_settings, "OllamaProvider", Provider)
    app = create_app(test_settings)
    with TestClient(app) as client:
        result = client.post("/api/v1/model-settings/test")
        assert result.status_code == 409
        client.put("/api/v1/model-settings", json={"base_url": "https://example.invalid/v1",
            "model_name": "test-model", "api_key": "temporary", "enabled": True,
            "token_budget": 500, "per_call_tokens": 128}).raise_for_status()
        result = client.post("/api/v1/model-settings/test")
        assert result.status_code == 200, result.text
        assert result.json()["prompt_tokens"] == 3
    get_settings.cache_clear()


def test_read_settings_falls_back_on_empty_or_corrupt_dpapi_and_json(tmp_path, monkeypatch):
    from app.model_provider.local_config import read_settings

    monkeypatch.setenv("APPDATA", str(tmp_path))
    settings_file = tmp_path / "VerbaTrail" / "model-settings.json"
    settings_file.parent.mkdir(parents=True, exist_ok=True)

    settings_file.write_text('{"model_name": "demo", "api_key_dpapi": ""}', encoding="utf-8")
    assert read_settings() == {"model_name": "demo", "model_api_key": ""}

    settings_file.write_text('{"model_name": "demo", "api_key_dpapi": "not-valid-dpapi"}', encoding="utf-8")
    assert read_settings() == {"model_name": "demo", "model_api_key": ""}

    settings_file.write_text("{corrupt-json", encoding="utf-8")
    assert read_settings() == {}


def test_model_connection_selects_provider_by_parsed_loopback_host(tmp_path, monkeypatch, test_settings):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    get_settings.cache_clear()
    from app.api.v1 import model_settings

    selected: list[str] = []

    class FakeProvider:
        kind = "base"

        def __init__(self, **kwargs):
            selected.append(self.kind)

        def generate_structured(self, request, schema):
            return ModelResponse(parsed_output=schema(ok=True), raw_json={"ok": True},
                provider_name=self.kind, model_name="test-model", prompt_version=request.prompt_version,
                usage=TokenUsage(prompt_tokens=1, completion_tokens=1), redacted_summary="ok")

    class FakeOllama(FakeProvider):
        kind = "ollama"

    class FakeOpenAI(FakeProvider):
        kind = "openai"

    monkeypatch.setattr(model_settings, "OllamaProvider", FakeOllama)
    monkeypatch.setattr(model_settings, "OpenAICompatibleProvider", FakeOpenAI)
    app = create_app(test_settings)
    with TestClient(app) as client:
        client.put("/api/v1/model-settings", json={
            "base_url": "http://[::1]:11434", "model_name": "qwen3",
            "enabled": True, "token_budget": 500, "per_call_tokens": 128,
        }).raise_for_status()
        assert client.post("/api/v1/model-settings/test").status_code == 200

        client.put("/api/v1/model-settings", json={
            "base_url": "https://localhost.example.invalid/v1", "model_name": "deepseek-chat",
            "api_key": "secret-key", "enabled": True, "token_budget": 500, "per_call_tokens": 128,
        }).raise_for_status()
        assert client.post("/api/v1/model-settings/test").status_code == 200

    assert selected == ["ollama", "openai"]
    get_settings.cache_clear()


def test_recent_and_model_calls_sort_by_created_at_descending(tmp_path, monkeypatch, test_settings):
    from datetime import datetime, timezone
    from app.api.v1.dependencies import get_or_create_engine_and_factory
    from app.persistence.migrations_runner import upgrade_database
    from app.persistence.models import ModelCall

    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", test_settings.database_url)
    get_settings.cache_clear()
    engine, factory = get_or_create_engine_and_factory(test_settings)
    upgrade_database(database_url=test_settings.database_url, engine=engine)
    app = create_app(test_settings)
    with TestClient(app) as client:
        with factory() as db:
            db.add_all([
                ModelCall(
                    id="call_older_null_latency",
                    provider_name="deepseek",
                    model_name="older-model",
                    prompt_version="v1",
                    status="failed",
                    latency_ms=None,
                    prompt_tokens=0,
                    completion_tokens=0,
                    total_tokens=0,
                    error_code="TIMEOUT",
                    redacted_summary="timeout",
                    created_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc),
                ),
                ModelCall(
                    id="call_newer_fast",
                    provider_name="deepseek",
                    model_name="newer-model",
                    prompt_version="v1",
                    status="succeeded",
                    latency_ms=120,
                    prompt_tokens=10,
                    completion_tokens=5,
                    total_tokens=15,
                    error_code=None,
                    redacted_summary="ok",
                    created_at=datetime(2026, 12, 2, 10, 0, 0, tzinfo=timezone.utc),
                ),
            ])
            db.commit()

        recent = client.get("/api/v1/model-settings").json()["recent_calls"]
        assert [item["model"] for item in recent[:2]] == ["newer-model", "older-model"]
        all_calls = client.get("/api/v1/model-settings/calls").json()
        assert [item["model"] for item in all_calls[:2]] == ["newer-model", "older-model"]
    get_settings.cache_clear()


def test_managed_gateway_mode_requires_no_user_api_key_and_sends_install_id(tmp_path, monkeypatch, test_settings):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("MANAGED_GATEWAY_URL", "https://gateway.example.invalid/v1")
    monkeypatch.setenv("MANAGED_GATEWAY_MODEL", "deepseek-chat")
    get_settings.cache_clear()
    from app.api.v1 import model_settings

    captured: dict = {}

    class FakeManagedProvider:
        def __init__(self, *, install_id, base_url, model_name, **kwargs):
            captured["install_id"] = install_id
            captured["base_url"] = base_url
            captured["model_name"] = model_name

        def generate_structured(self, request, schema):
            return ModelResponse(parsed_output=schema(ok=True), raw_json={"ok": True},
                provider_name="managed_gateway", model_name=captured["model_name"],
                prompt_version=request.prompt_version,
                usage=TokenUsage(prompt_tokens=2, completion_tokens=1), redacted_summary="ok")

    monkeypatch.setattr(model_settings, "ManagedGatewayProvider", FakeManagedProvider)
    app = create_app(test_settings)
    with TestClient(app) as client:
        saved = client.put("/api/v1/model-settings", json={"access_mode": "managed"})
        assert saved.status_code == 200, saved.text
        body = saved.json()
        assert body["access_mode"] == "managed"
        assert body["managed_gateway_configured"] is True
        assert body["has_api_key"] is False
        assert body["enabled"] is True

        ping = client.post("/api/v1/model-settings/test")
        assert ping.status_code == 200, ping.text
        assert captured["base_url"] == "https://gateway.example.invalid/v1"
        assert len(captured["install_id"]) == 36

        offline = client.put("/api/v1/model-settings", json={"access_mode": "offline"})
        assert offline.status_code == 200
        assert offline.json()["access_mode"] == "offline"
        assert offline.json()["enabled"] is False
    get_settings.cache_clear()
