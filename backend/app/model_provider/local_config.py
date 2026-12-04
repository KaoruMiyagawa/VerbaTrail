"""Per-user model settings with Windows DPAPI protection for the API key."""
import base64
import ctypes
import json
import logging
import os
import uuid
from ctypes import wintypes
from pathlib import Path

from app.config import Settings


def _path() -> Path:
    root = Path(os.environ.get("APPDATA") or Path.home() / ".config")
    return root / "VerbaTrail" / "model-settings.json"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _protect(raw: bytes) -> str:
    if os.name != "nt":
        raise RuntimeError("Windows DPAPI is required to save an API key securely.")
    source_buffer = ctypes.create_string_buffer(raw)
    source = _Blob(len(raw), ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = _Blob()
    protect = ctypes.windll.crypt32.CryptProtectData
    protect.argtypes = [ctypes.POINTER(_Blob), wintypes.LPCWSTR, ctypes.POINTER(_Blob), wintypes.LPVOID,
                        wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(_Blob)]
    protect.restype = wintypes.BOOL
    if not protect(ctypes.byref(source), "VerbaTrail model key", None,
            None, None, 0, ctypes.byref(target)):
        raise OSError(ctypes.get_last_error(), "Windows could not protect the model key")
    try:
        return base64.b64encode(ctypes.string_at(target.pbData, target.cbData)).decode("ascii")
    finally:
        ctypes.windll.kernel32.LocalFree(target.pbData)


def _unprotect(encoded: str) -> str:
    if os.name != "nt":
        return ""
    encrypted = base64.b64decode(encoded, validate=True)
    source_buffer = ctypes.create_string_buffer(encrypted)
    source = _Blob(len(encrypted), ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = _Blob()
    unprotect = ctypes.windll.crypt32.CryptUnprotectData
    unprotect.argtypes = [ctypes.POINTER(_Blob), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(_Blob),
                          wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(_Blob)]
    unprotect.restype = wintypes.BOOL
    if not unprotect(ctypes.byref(source), None, None, None, None, 0,
                                                    ctypes.byref(target)):
        raise OSError(ctypes.get_last_error(), "Windows could not unlock the model key")
    try:
        return ctypes.string_at(target.pbData, target.cbData).decode("utf-8")
    finally:
        ctypes.windll.kernel32.LocalFree(target.pbData)


logger = logging.getLogger(__name__)


def read_settings() -> dict:
    try:
        raw_values = json.loads(_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Failed to read local model settings; falling back to defaults: %s", exc)
        return {}
    if not isinstance(raw_values, dict):
        logger.warning("Local model settings payload is not a JSON object; falling back to defaults.")
        return {}
    values = dict(raw_values)
    encoded = values.pop("api_key_dpapi", "")
    if not isinstance(encoded, str) or not encoded.strip():
        values["model_api_key"] = ""
        return values
    try:
        values["model_api_key"] = _unprotect(encoded)
    except (OSError, ValueError) as exc:
        logger.warning("Failed to decrypt saved model API key; falling back to empty key: %s", exc)
        values["model_api_key"] = ""
    return values


def write_settings(values: dict) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {key: value for key, value in values.items() if key != "model_api_key"}
    payload["api_key_dpapi"] = _protect(values.get("model_api_key", "").encode("utf-8"))
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    os.replace(temporary, path)


def effective_settings(base: Settings) -> Settings:
    values = read_settings()
    if not values:
        return base
    return base.model_copy(update=values)


def get_or_create_install_id() -> str:
    path = _path().parent / "install-id.txt"
    try:
        existing = path.read_text(encoding="utf-8").strip()
        if existing:
            uuid.UUID(existing)
            return existing
    except (FileNotFoundError, ValueError, OSError):
        pass
    install_id = str(uuid.uuid4())
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(install_id, encoding="utf-8")
    except OSError as exc:
        logger.warning("Could not persist VerbaTrail install_id: %s", exc)
    return install_id


def safe_view(settings: Settings) -> dict:
    return {
        "access_mode": settings.model_access_mode,
        "managed_gateway_configured": bool(settings.managed_gateway_url.strip()),
        "managed_gateway_model": settings.managed_gateway_model,
        "base_url": settings.model_base_url,
        "model_name": settings.model_name,
        "enabled": settings.allow_remote_model_calls,
        "has_api_key": bool(settings.model_api_key),
        "token_budget": settings.adaptive_study_daily_token_budget,
        "per_call_tokens": settings.model_max_tokens_per_call,
    }
