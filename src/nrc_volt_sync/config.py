from __future__ import annotations

import fcntl
import json
import os
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

APP_DIR = Path.home() / "Library" / "Application Support" / "NRCVoltSync"
CONFIG_PATH = APP_DIR / "config.json"
GARMIN_TOKEN_DIR = APP_DIR / "garmin"
STATE_PATH = APP_DIR / "state.sqlite3"
LOCK_PATH = APP_DIR / "sync.lock"
FIT_DIR = APP_DIR / "fit"
LOG_DIR = APP_DIR / "logs"
KEYCHAIN_SERVICE = "io.github.nrcvoltsync"
SECRET_KEYS = frozenset(
    {
        "strava_client_secret",
        "strava_access_token",
        "strava_refresh_token",
    }
)


def ensure_app_dirs() -> None:
    for path in (APP_DIR, GARMIN_TOKEN_DIR, FIT_DIR, LOG_DIR):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.chmod(0o700)


def explicit_backend() -> str | None:
    choice = os.environ.get("NRC_VOLT_SYNC_SECRET_BACKEND", "").strip().lower()
    if choice in {"file", "keychain"}:
        return choice
    return None


def saved_backend() -> str | None:
    if not CONFIG_PATH.exists() or CONFIG_PATH.is_symlink():
        return None
    try:
        loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return None
    if not isinstance(loaded, dict):
        return None
    value = str(loaded.get("secret_backend") or "").strip().lower()
    return value if value in {"file", "keychain"} else None


def secret_backend() -> str:
    choice = explicit_backend()
    if choice:
        return choice
    saved = saved_backend()
    if saved:
        return saved
    secrets = _secrets_path()
    if secrets.exists() and not secrets.is_symlink():
        return "file"
    if sys.platform == "darwin":
        return "keychain"
    return "file"


def _secrets_path() -> Path:
    return CONFIG_PATH.parent / "secrets.json"


def _read_private_json(path: Path) -> dict[str, Any]:
    if path.is_symlink():
        raise PermissionError(f"Refusing to read a symlinked file: {path.name}")
    if not path.exists():
        return {}
    mode = path.stat().st_mode & 0o777
    if mode & 0o077:
        raise PermissionError(f"Configuration permissions are too broad: {oct(mode)}")
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return loaded


def _write_private_json(path: Path, payload: dict[str, Any]) -> None:
    if path.is_symlink():
        raise PermissionError(f"Refusing to write a symlinked file: {path.name}")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary_path = Path(temporary_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        temporary_path.replace(path)
        path.chmod(0o600)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def _keychain_backend() -> Any:
    try:
        from keyring.backends.macOS import Keyring
    except Exception:
        raise PermissionError("macOS Keychain is unavailable") from None
    return Keyring()


def _keychain_get(key: str) -> str | None:
    try:
        value = _keychain_backend().get_password(KEYCHAIN_SERVICE, key)
    except Exception:
        raise PermissionError("macOS Keychain could not be read") from None
    return str(value) if value else None


def _keychain_set(key: str, value: str) -> None:
    try:
        _keychain_backend().set_password(KEYCHAIN_SERVICE, key, value)
    except Exception:
        raise PermissionError("macOS Keychain could not store a credential") from None


def _keychain_delete(key: str) -> None:
    backend = _keychain_backend()
    try:
        backend.delete_password(KEYCHAIN_SERVICE, key)
    except Exception as error:
        if type(error).__name__ != "PasswordDeleteError":
            raise PermissionError("macOS Keychain could not delete a credential") from None
    try:
        remaining = backend.get_password(KEYCHAIN_SERVICE, key)
    except Exception:
        raise PermissionError("macOS Keychain could not be read") from None
    if remaining:
        raise PermissionError("macOS Keychain could not delete a credential")


def _file_secrets() -> dict[str, str]:
    raw = _read_private_json(_secrets_path())
    return {
        key: str(raw[key])
        for key in SECRET_KEYS
        if key in raw and raw[key] not in (None, "")
    }


def _write_file_secrets(values: dict[str, str]) -> None:
    _write_private_json(_secrets_path(), {key: values[key] for key in sorted(values)})


def _store_secret_values(values: dict[str, str]) -> None:
    if secret_backend() == "keychain":
        for key, value in values.items():
            _keychain_set(key, value)
        return
    current = _file_secrets() if _secrets_path().exists() else {}
    current.update(values)
    _write_file_secrets(current)


def _load_secret_values() -> dict[str, str]:
    if secret_backend() == "keychain":
        loaded: dict[str, str] = {}
        for key in SECRET_KEYS:
            value = _keychain_get(key)
            if value:
                loaded[key] = value
        return loaded
    if _secrets_path().exists():
        return _file_secrets()
    return {}


@contextmanager
def _secrets_lock() -> Iterator[None]:
    ensure_app_dirs()
    path = APP_DIR / "secrets.lock"
    if path.is_symlink():
        raise PermissionError("Refusing to lock through a symlink")
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)


def _stage_file_into_keychain() -> dict[str, str]:
    """Copy the file store into Keychain. Caller holds the secrets lock. Does not delete."""
    for _attempt in range(5):
        path = _secrets_path()
        if not path.exists():
            return {}
        if path.is_symlink():
            raise PermissionError("Refusing to delete a symlinked secrets file")
        original = _file_secrets()
        if not original:
            return {}
        for key, value in original.items():
            _keychain_set(key, value)
        for key, value in original.items():
            if _keychain_get(key) != value:
                raise PermissionError("macOS Keychain could not be read")
        if _secrets_path().exists() and _file_secrets() == original:
            return original
    raise PermissionError("Strava credential file changed during Keychain migration")


def _commit_keychain_migration(stored: dict[str, Any], choice: str | None) -> dict[str, str]:
    """Read Keychain back and record it before deleting the file store."""
    with _secrets_lock():
        staged = _stage_file_into_keychain()
        loaded = _load_secret_values()
        if staged and any(loaded.get(key) != value for key, value in staged.items()):
            raise PermissionError("macOS Keychain could not be read")
        if choice and loaded and stored.get("secret_backend") != choice:
            stored["secret_backend"] = choice
            _write_private_json(CONFIG_PATH, stored)
        if staged and _secrets_path().exists() and _file_secrets() == staged:
            _remove_secret_file()
        return loaded


def _remove_secret_file() -> None:
    path = _secrets_path()
    if path.is_symlink():
        raise PermissionError("Refusing to delete a symlinked secrets file")
    path.unlink(missing_ok=True)


def load_public_config() -> dict[str, Any]:
    ensure_app_dirs()
    stored = _read_private_json(CONFIG_PATH)
    return {key: value for key, value in stored.items() if key not in SECRET_KEYS}


def load_config() -> dict[str, Any]:
    ensure_app_dirs()
    stored = _read_private_json(CONFIG_PATH)
    choice = explicit_backend()
    leaked = {key: str(stored.pop(key)) for key in list(stored) if key in SECRET_KEYS}
    if leaked:
        # Keep the plaintext copy until the new store accepts the values.
        _store_secret_values(leaked)
        _write_private_json(CONFIG_PATH, stored)
    if secret_backend() == "keychain":
        loaded = _commit_keychain_migration(stored, choice)
    else:
        loaded = _load_secret_values()
        if choice and loaded and stored.get("secret_backend") != choice:
            stored["secret_backend"] = choice
            _write_private_json(CONFIG_PATH, stored)
    stored.update(loaded)
    return stored


def save_config(config: dict[str, Any]) -> None:
    ensure_app_dirs()
    with _secrets_lock():
        _save_config_locked(config)


def _save_config_locked(config: dict[str, Any]) -> None:
    existing = _read_private_json(CONFIG_PATH)
    public = {key: value for key, value in config.items() if key not in SECRET_KEYS}
    choice = explicit_backend()
    if "secret_backend" in existing and "secret_backend" not in public:
        public["secret_backend"] = existing["secret_backend"]
    for key in SECRET_KEYS:
        if key not in config and key in existing:
            public[key] = existing[key]
    secrets = {
        key: str(config[key])
        for key in SECRET_KEYS
        if key in config and config[key] not in (None, "")
    }
    if secrets:
        _store_secret_values(secrets)
        for key in secrets:
            public.pop(key, None)
        if choice:
            public["secret_backend"] = choice
    _write_private_json(CONFIG_PATH, public)


def clear_secrets() -> None:
    with _secrets_lock():
        _clear_secrets_locked()


def _clear_secrets_locked() -> None:
    path = _secrets_path()
    if path.is_symlink():
        raise PermissionError("Refusing to delete a symlinked secrets file")
    keychain_error: PermissionError | None = None
    if sys.platform == "darwin":
        for key in SECRET_KEYS:
            try:
                _keychain_delete(key)
            except PermissionError as error:
                keychain_error = error
    path.unlink(missing_ok=True)
    if CONFIG_PATH.exists():
        stored = _read_private_json(CONFIG_PATH)
        if any(key in stored for key in SECRET_KEYS):
            for key in SECRET_KEYS:
                stored.pop(key, None)
            _write_private_json(CONFIG_PATH, stored)
    if keychain_error is not None:
        raise keychain_error


def restrict_private_tree(path: Path) -> None:
    if path.is_symlink():
        raise PermissionError("Refusing to change permissions through a symlink")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)
    for child in path.rglob("*"):
        if child.is_symlink():
            raise PermissionError("Refusing to change permissions through a symlink")
        child.chmod(0o700 if child.is_dir() else 0o600)


def credential_files_are_private(
    config_path: Path | None = None, token_dir: Path | None = None
) -> bool:
    config_path = CONFIG_PATH if config_path is None else config_path
    token_dir = GARMIN_TOKEN_DIR if token_dir is None else token_dir
    for path in (config_path, config_path.parent / "secrets.json"):
        if path.is_symlink():
            return False
        if not path.exists():
            continue
        if path.stat().st_mode & 0o077:
            return False
    if config_path.exists() and not config_path.is_symlink():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeError):
            return False
        if isinstance(data, dict) and any(key in data for key in SECRET_KEYS):
            return False
    if not token_dir.exists():
        return True
    if token_dir.is_symlink() or not token_dir.is_dir():
        return False
    if token_dir.stat().st_mode & 0o077:
        return False
    for child in token_dir.rglob("*"):
        if child.is_symlink() or child.stat().st_mode & 0o077:
            return False
    return True


def redact_config(config: dict[str, Any]) -> dict[str, Any]:
    # Treat every persisted account field as private. This keeps future config
    # additions safe by default when users paste `status` output into an issue.
    return {key: "<stored>" for key in config}
