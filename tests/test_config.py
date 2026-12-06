import json

import pytest

from nrc_volt_sync import config


def _use_temp_paths(monkeypatch, tmp_path) -> None:
    app = tmp_path / "NRCVoltSync"
    monkeypatch.setattr(config, "APP_DIR", app)
    monkeypatch.setattr(config, "CONFIG_PATH", app / "config.json")
    monkeypatch.setattr(config, "GARMIN_TOKEN_DIR", app / "garmin")
    monkeypatch.setattr(config, "FIT_DIR", app / "fit")
    monkeypatch.setattr(config, "LOG_DIR", app / "logs")


def test_config_round_trip_and_permissions(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    assert config.load_config() == {}

    config.save_config({"token": "synthetic-secret", "athlete": 101})

    assert config.load_config()["athlete"] == 101
    assert config.CONFIG_PATH.stat().st_mode & 0o777 == 0o600
    assert config.APP_DIR.stat().st_mode & 0o777 == 0o700
    assert config.redact_config(config.load_config()) == {
        "athlete": "<stored>",
        "token": "<stored>",
    }


def test_load_config_rejects_public_permissions(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    config.ensure_app_dirs()
    config.CONFIG_PATH.write_text(json.dumps({"token": "synthetic"}), encoding="utf-8")
    config.CONFIG_PATH.chmod(0o644)

    with pytest.raises(PermissionError, match="too broad"):
        config.load_config()


def test_strava_tokens_stay_out_of_config_file(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    config.save_config(
        {
            "garmin_email": "runner@example.test",
            "strava_client_id": "synthetic-client",
            "strava_client_secret": "synthetic-secret",
            "strava_access_token": "synthetic-access",
            "strava_refresh_token": "synthetic-refresh",
            "strava_expires_at": 4102444800,
        }
    )

    stored = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
    secrets = json.loads((tmp_path / "NRCVoltSync" / "secrets.json").read_text(encoding="utf-8"))
    assert "strava_access_token" not in stored
    assert stored["garmin_email"] == "runner@example.test"
    assert secrets["strava_access_token"] == "synthetic-access"
    assert secrets["strava_client_secret"] == "synthetic-secret"
    assert (tmp_path / "NRCVoltSync" / "secrets.json").stat().st_mode & 0o777 == 0o600

    loaded = config.load_config()
    assert loaded["strava_refresh_token"] == "synthetic-refresh"
    assert loaded["strava_client_id"] == "synthetic-client"
    config.clear_secrets()
    assert not (tmp_path / "NRCVoltSync" / "secrets.json").exists()
    assert "strava_access_token" not in config.load_config()


def test_plaintext_strava_tokens_are_migrated(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    config.ensure_app_dirs()
    config.CONFIG_PATH.write_text(
        json.dumps(
            {
                "strava_client_id": "synthetic-client",
                "strava_access_token": "synthetic-access",
                "strava_refresh_token": "synthetic-refresh",
                "strava_client_secret": "synthetic-secret",
            }
        ),
        encoding="utf-8",
    )
    config.CONFIG_PATH.chmod(0o600)

    loaded = config.load_config()
    rewritten = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
    assert loaded["strava_access_token"] == "synthetic-access"
    assert "strava_access_token" not in rewritten
    assert "strava_client_secret" not in rewritten
    assert rewritten["strava_client_id"] == "synthetic-client"


def test_failed_migration_leaves_plaintext_tokens_in_place(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    config.ensure_app_dirs()
    original = {
        "strava_client_id": "synthetic-client",
        "strava_access_token": "synthetic-access",
    }
    config.CONFIG_PATH.write_text(json.dumps(original), encoding="utf-8")
    config.CONFIG_PATH.chmod(0o600)

    def fail(_values: dict[str, str]) -> None:
        raise PermissionError("store failed")

    monkeypatch.setattr(config, "_store_secret_values", fail)
    with pytest.raises(PermissionError, match="store failed"):
        config.load_config()
    kept = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
    assert kept["strava_access_token"] == "synthetic-access"


def test_keychain_backend_round_trip_uses_injected_store(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    monkeypatch.setenv("NRC_VOLT_SYNC_SECRET_BACKEND", "keychain")
    monkeypatch.setattr(config.sys, "platform", "darwin")
    memory: dict[str, str] = {}

    monkeypatch.setattr(config, "_keychain_get", lambda key: memory.get(key))
    monkeypatch.setattr(
        config, "_keychain_set", lambda key, value: memory.__setitem__(key, value)
    )
    monkeypatch.setattr(config, "_keychain_delete", lambda key: memory.pop(key, None))

    config.save_config(
        {
            "strava_access_token": "synthetic-access",
            "garmin_email": "runner@example.test",
        }
    )
    assert memory["strava_access_token"] == "synthetic-access"
    assert not (tmp_path / "NRCVoltSync" / "secrets.json").exists()
    assert config.load_config()["strava_access_token"] == "synthetic-access"
    config.clear_secrets()
    assert "strava_access_token" not in memory


def test_keychain_errors_do_not_include_provider_text(monkeypatch) -> None:
    def broken() -> None:
        raise RuntimeError("Bearer synthetic-access-token-value")

    monkeypatch.setattr(config, "_keychain_backend", broken)
    with pytest.raises(PermissionError, match="could not store") as exc:
        config._keychain_set("strava_access_token", "synthetic-access")
    assert "synthetic-access-token-value" not in str(exc.value)


def test_load_config_rejects_symlink(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    config.ensure_app_dirs()
    real = tmp_path / "real.json"
    real.write_text("{}", encoding="utf-8")
    real.chmod(0o600)
    config.CONFIG_PATH.symlink_to(real)

    with pytest.raises(PermissionError, match="symlink"):
        config.load_config()


def test_restrict_private_tree_rejects_symlink_and_locks_files(tmp_path) -> None:
    root = tmp_path / "garmin"
    root.mkdir()
    token = root / "oauth2_token.json"
    token.write_text("{}", encoding="utf-8")
    token.chmod(0o644)
    config.restrict_private_tree(root)
    assert root.stat().st_mode & 0o777 == 0o700
    assert token.stat().st_mode & 0o777 == 0o600

    link = tmp_path / "linked"
    link.symlink_to(root, target_is_directory=True)
    with pytest.raises(PermissionError, match="symlink"):
        config.restrict_private_tree(link)


def test_secret_file_is_kept_when_keychain_is_only_the_default(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    monkeypatch.delenv("NRC_VOLT_SYNC_SECRET_BACKEND", raising=False)
    monkeypatch.setattr(config.sys, "platform", "darwin")
    config.ensure_app_dirs()
    config._write_file_secrets({"strava_access_token": "synthetic-access"})

    loaded = config.load_config()

    assert config.secret_backend() == "file"
    assert loaded["strava_access_token"] == "synthetic-access"
    assert (tmp_path / "NRCVoltSync" / "secrets.json").exists()


def test_explicit_keychain_migrates_file_store(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    monkeypatch.setenv("NRC_VOLT_SYNC_SECRET_BACKEND", "keychain")
    memory: dict[str, str] = {}
    monkeypatch.setattr(config, "_keychain_get", lambda key: memory.get(key))
    monkeypatch.setattr(config, "_keychain_set", lambda key, value: memory.__setitem__(key, value))
    config.ensure_app_dirs()
    config._write_file_secrets({"strava_access_token": "synthetic-access"})

    loaded = config.load_config()
    stored = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))

    assert loaded["strava_access_token"] == "synthetic-access"
    assert memory["strava_access_token"] == "synthetic-access"
    assert not (tmp_path / "NRCVoltSync" / "secrets.json").exists()
    assert stored["secret_backend"] == "keychain"
    assert "strava_access_token" not in stored


def test_clear_secrets_removes_file_and_keychain(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    monkeypatch.setenv("NRC_VOLT_SYNC_SECRET_BACKEND", "file")
    monkeypatch.setattr(config.sys, "platform", "darwin")
    memory = {"strava_refresh_token": "synthetic-refresh"}

    class Backend:
        def delete_password(self, _service: str, account: str) -> None:
            memory.pop(account, None)

        def get_password(self, _service: str, account: str) -> str | None:
            return memory.get(account)

    monkeypatch.setattr(config, "_keychain_backend", lambda: Backend())
    config.ensure_app_dirs()
    config._write_file_secrets({"strava_access_token": "synthetic-access"})

    config.clear_secrets()

    assert not (tmp_path / "NRCVoltSync" / "secrets.json").exists()
    assert memory == {}


def test_keychain_delete_reports_a_remaining_item(monkeypatch) -> None:
    class PasswordDeleteError(Exception):
        pass

    class Backend:
        def delete_password(self, _service: str, _account: str) -> None:
            raise PasswordDeleteError("Bearer synthetic-access-token-value")

        def get_password(self, _service: str, _account: str) -> str:
            return "synthetic-access-token-value"

    monkeypatch.setattr(config, "_keychain_backend", lambda: Backend())
    with pytest.raises(PermissionError, match="could not delete") as exc:
        config._keychain_delete("strava_access_token")
    assert "synthetic-access-token-value" not in str(exc.value)


def test_keychain_delete_accepts_a_missing_item(monkeypatch) -> None:
    class PasswordDeleteError(Exception):
        pass

    class Backend:
        def delete_password(self, _service: str, _account: str) -> None:
            raise PasswordDeleteError("missing")

        def get_password(self, _service: str, _account: str) -> None:
            return None

    monkeypatch.setattr(config, "_keychain_backend", lambda: Backend())
    config._keychain_delete("strava_access_token")


def test_public_config_does_not_read_keychain(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    monkeypatch.setenv("NRC_VOLT_SYNC_SECRET_BACKEND", "keychain")

    def boom(_key: str) -> str:
        raise PermissionError("macOS Keychain could not be read")

    monkeypatch.setattr(config, "_keychain_get", boom)
    config.ensure_app_dirs()
    config.CONFIG_PATH.write_text(
        json.dumps({"healthkit_outbox": "/synthetic/outbox"}), encoding="utf-8"
    )
    config.CONFIG_PATH.chmod(0o600)

    loaded = config.load_public_config()

    assert loaded["healthkit_outbox"] == "/synthetic/outbox"
    assert "strava_access_token" not in loaded


def test_public_save_keeps_unmigrated_secret_fields(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    config.ensure_app_dirs()
    config.CONFIG_PATH.write_text(
        json.dumps(
            {
                "healthkit_outbox": "/old",
                "strava_access_token": "synthetic-access",
            }
        ),
        encoding="utf-8",
    )
    config.CONFIG_PATH.chmod(0o600)

    config.save_config({"healthkit_outbox": "/synthetic/outbox"})
    stored = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))

    assert stored["healthkit_outbox"] == "/synthetic/outbox"
    assert stored["strava_access_token"] == "synthetic-access"


def test_failed_keychain_readback_keeps_the_file_store(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    config.ensure_app_dirs()
    config.CONFIG_PATH.write_text(
        json.dumps({"secret_backend": "file", "strava_client_id": "synthetic-client"}),
        encoding="utf-8",
    )
    config.CONFIG_PATH.chmod(0o600)
    config._write_file_secrets(
        {
            "strava_client_secret": "synthetic-secret",
            "strava_access_token": "synthetic-access",
            "strava_refresh_token": "synthetic-refresh",
        }
    )
    def unreadable(_key: str) -> str:
        raise PermissionError("macOS Keychain could not be read")

    monkeypatch.setattr(config, "_keychain_set", lambda _key, _value: None)
    monkeypatch.setattr(config, "_keychain_get", unreadable)
    monkeypatch.setenv("NRC_VOLT_SYNC_SECRET_BACKEND", "keychain")

    with pytest.raises(PermissionError, match="could not be read"):
        config.load_config()
    assert (tmp_path / "NRCVoltSync" / "secrets.json").exists()

    monkeypatch.delenv("NRC_VOLT_SYNC_SECRET_BACKEND", raising=False)
    loaded = config.load_config()
    stored = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))

    assert loaded["strava_access_token"] == "synthetic-access"
    assert stored["secret_backend"] == "file"


def test_failed_read_after_keychain_copy_keeps_the_file(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    config.ensure_app_dirs()
    config.CONFIG_PATH.write_text(
        json.dumps({"secret_backend": "file", "strava_client_id": "synthetic-client"}),
        encoding="utf-8",
    )
    config.CONFIG_PATH.chmod(0o600)
    secrets = {
        "strava_client_secret": "synthetic-secret",
        "strava_access_token": "synthetic-access",
        "strava_refresh_token": "synthetic-refresh",
    }
    config._write_file_secrets(secrets)
    memory: dict[str, str] = {}
    reads = {"count": 0}

    def remember(key: str, value: str) -> None:
        memory[key] = value

    def read_back(key: str) -> str | None:
        reads["count"] += 1
        if reads["count"] > len(secrets):
            raise PermissionError("macOS Keychain could not be read")
        return memory.get(key)

    monkeypatch.setattr(config, "_keychain_set", remember)
    monkeypatch.setattr(config, "_keychain_get", read_back)
    monkeypatch.setenv("NRC_VOLT_SYNC_SECRET_BACKEND", "keychain")

    with pytest.raises(PermissionError, match="could not be read"):
        config.load_config()
    assert (tmp_path / "NRCVoltSync" / "secrets.json").exists()
    stored = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
    assert stored["secret_backend"] == "file"

    monkeypatch.delenv("NRC_VOLT_SYNC_SECRET_BACKEND", raising=False)
    loaded = config.load_config()
    assert loaded["strava_access_token"] == "synthetic-access"


def test_keychain_migration_keeps_a_token_refreshed_during_readback(
    tmp_path, monkeypatch
) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    config.ensure_app_dirs()
    config.CONFIG_PATH.write_text(
        json.dumps({"secret_backend": "file", "strava_client_id": "synthetic-client"}),
        encoding="utf-8",
    )
    config.CONFIG_PATH.chmod(0o600)
    original = {
        "strava_client_secret": "synthetic-secret",
        "strava_access_token": "synthetic-access-a",
        "strava_refresh_token": "synthetic-refresh-a",
    }
    refreshed = {
        "strava_client_secret": "synthetic-secret",
        "strava_access_token": "synthetic-access-b",
        "strava_refresh_token": "synthetic-refresh-b",
    }
    config._write_file_secrets(original)
    memory: dict[str, str] = {}
    refreshed_once = {"done": False}

    def remember(key: str, value: str) -> None:
        memory[key] = value

    def read_back(key: str) -> str | None:
        if key == "strava_refresh_token" and not refreshed_once["done"]:
            refreshed_once["done"] = True
            config._write_file_secrets(refreshed)
        return memory.get(key)

    monkeypatch.setattr(config, "_keychain_set", remember)
    monkeypatch.setattr(config, "_keychain_get", read_back)
    monkeypatch.setenv("NRC_VOLT_SYNC_SECRET_BACKEND", "keychain")

    loaded = config.load_config()

    assert loaded["strava_refresh_token"] == "synthetic-refresh-b"
    assert memory["strava_refresh_token"] == "synthetic-refresh-b"
    assert "synthetic-refresh-a" not in memory.values()
    assert not (tmp_path / "NRCVoltSync" / "secrets.json").exists()


def test_empty_file_backend_does_not_replace_keychain_preference(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    config.ensure_app_dirs()
    config.CONFIG_PATH.write_text(
        json.dumps({"secret_backend": "keychain", "strava_client_id": "synthetic-client"}),
        encoding="utf-8",
    )
    config.CONFIG_PATH.chmod(0o600)
    monkeypatch.setenv("NRC_VOLT_SYNC_SECRET_BACKEND", "file")

    config.load_config()
    stored = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))

    assert stored["secret_backend"] == "keychain"


def test_clear_secrets_removes_file_when_keychain_delete_fails(tmp_path, monkeypatch) -> None:
    _use_temp_paths(monkeypatch, tmp_path)
    monkeypatch.setattr(config.sys, "platform", "darwin")

    class Backend:
        def delete_password(self, _service: str, _account: str) -> None:
            raise RuntimeError("denied synthetic-access")

        def get_password(self, _service: str, _account: str) -> str:
            return "synthetic-access"

    monkeypatch.setattr(config, "_keychain_backend", lambda: Backend())
    config.ensure_app_dirs()
    config._write_file_secrets({"strava_access_token": "synthetic-access"})

    with pytest.raises(PermissionError, match="could not delete") as exc:
        config.clear_secrets()

    assert "synthetic-access" not in str(exc.value)
    assert not (tmp_path / "NRCVoltSync" / "secrets.json").exists()
