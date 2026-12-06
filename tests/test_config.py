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
