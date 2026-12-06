import argparse
import json
import logging
import plistlib
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from nrc_volt_sync import cli
from nrc_volt_sync.sync import SyncBatchResult, SyncFailure, SyncResult


def _sync_args(**overrides):
    values = {
        "after": None,
        "before": None,
        "after_days": None,
        "source": "strava",
        "activity_id": None,
        "healthkit_id": None,
        "limit": 25,
        "dry_run": False,
        "all_non_garmin": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_sync_command_reports_failure_and_nonzero(monkeypatch, capsys) -> None:
    batch = SyncBatchResult(
        results=[
            SyncResult(
                "strava", "101", "uploaded", "Synthetic Run", 5000.0, garmin_id="202"
            )
        ],
        failures=[SyncFailure("strava", "102", "RuntimeError", "synthetic failure")],
        scanned=2,
    )
    monkeypatch.setattr(cli, "_single_instance", nullcontext)
    monkeypatch.setattr(cli, "sync_many", lambda **_kwargs: batch)

    assert cli._sync(_sync_args(after="2024-01-01", before="2024-01-31")) == 1
    output = capsys.readouterr()
    assert "5.00 km" in output.out
    assert "FAILED strava activity 102" in output.err


def test_sync_command_reports_clean_empty_run(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "_single_instance", nullcontext)
    monkeypatch.setattr(
        cli, "sync_many", lambda **_kwargs: SyncBatchResult([], [], scanned=0)
    )
    assert cli._sync(_sync_args(after_days=14)) == 0
    assert "No new eligible runs" in capsys.readouterr().out


def test_auto_source_runs_healthkit_before_strava(monkeypatch) -> None:
    calls = []
    config = {
        "healthkit_outbox": "/synthetic/outbox",
        "strava_client_id": "x",
        "strava_client_secret": "x",
        "strava_access_token": "x",
        "strava_refresh_token": "x",
        "strava_expires_at": 1,
    }
    monkeypatch.setattr(cli, "load_config", lambda: config)
    monkeypatch.setattr(cli, "_single_instance", nullcontext)

    def healthkit(**_kwargs):
        calls.append("healthkit")
        return SyncBatchResult(
            [SyncResult("healthkit", "synthetic", "validated", "Run", 1000)], [], 1
        )

    def strava(**kwargs):
        calls.append(("strava", kwargs["limit"]))
        return SyncBatchResult([], [], 0)

    monkeypatch.setattr(cli, "sync_healthkit_many", healthkit)
    monkeypatch.setattr(cli, "sync_many", strava)

    assert cli._sync(_sync_args(source="auto", dry_run=True, limit=2)) == 0
    assert calls == ["healthkit", ("strava", 1)]


def test_configure_healthkit_stores_only_selected_directories(
    tmp_path, monkeypatch, capsys
) -> None:
    outbox = tmp_path / "outbox"
    export = tmp_path / "export"
    outbox.mkdir()
    export.mkdir()
    saved = []
    monkeypatch.setattr(cli, "load_public_config", lambda: {"existing": "synthetic"})
    monkeypatch.setattr(cli, "save_config", lambda value: saved.append(value))

    args = argparse.Namespace(
        outbox=str(outbox), fit_export_dir=str(export), no_fit_export=False
    )
    assert cli._configure_healthkit(args) == 0

    assert saved == [
        {
            "existing": "synthetic",
            "healthkit_outbox": str(outbox),
            "fit_export_dir": str(export),
        }
    ]
    assert "connection complete" in capsys.readouterr().out


def test_inspect_prints_safe_metadata_only(monkeypatch, capsys) -> None:
    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def activity(self, _activity_id):
            return {"id": 101, "name": "Synthetic", "distance": 5000, "token": "secret"}

        def streams(self, _activity_id):
            return {"time": {"data": [0, 1]}, "latlng": {"data": [[0, 0]]}}

    monkeypatch.setattr(cli, "StravaClient", Client)
    assert cli._inspect(argparse.Namespace(activity_id=101)) == 0
    printed = capsys.readouterr().out
    assert json.loads(printed)["streams"] == {"time": 2, "latlng": 1}
    assert "secret" not in printed


def test_doctor_redacts_and_checks_requirements(tmp_path, monkeypatch, capsys) -> None:
    token_dir = tmp_path / "garmin"
    token_dir.mkdir(mode=0o700)
    token_dir.chmod(0o700)
    token_file = token_dir / "garmin_tokens.json"
    token_file.write_text("{}", encoding="utf-8")
    token_file.chmod(0o600)
    app_dir = tmp_path / "app"
    app_dir.mkdir(mode=0o700)
    app_dir.chmod(0o700)
    config = {
        "strava_client_id": "x",
        "strava_client_secret": "secret",
        "strava_access_token": "secret",
        "strava_refresh_token": "secret",
        "strava_expires_at": 1,
    }
    monkeypatch.setattr(cli, "GARMIN_TOKEN_DIR", token_dir)
    monkeypatch.setattr(cli, "APP_DIR", app_dir)
    monkeypatch.setattr(cli, "CONFIG_PATH", app_dir / "config.json")
    monkeypatch.setattr(cli, "load_config", lambda: config)
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0),
    )
    monkeypatch.setattr(cli.sys, "version_info", (3, 12, 0))

    assert cli._doctor(argparse.Namespace()) == 0
    printed = capsys.readouterr().out
    assert json.loads(printed)["automatic_service_loaded"] is True
    assert "secret" not in printed


def test_install_and_uninstall_service(tmp_path, monkeypatch, capsys) -> None:
    plist_path = tmp_path / "LaunchAgents" / "service.plist"
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    commands = []
    monkeypatch.setattr(cli, "PLIST_PATH", plist_path)
    monkeypatch.setattr(cli, "LOG_DIR", log_dir)
    monkeypatch.setattr(cli, "ensure_app_dirs", lambda: None)
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda command, **kwargs: commands.append((command, kwargs))
        or SimpleNamespace(returncode=0),
    )
    args = argparse.Namespace(interval_minutes=15, lookback_days=14, limit=10)

    assert cli._install_service(args) == 0
    plist = plistlib.loads(plist_path.read_bytes())
    assert plist["StartInterval"] == 900
    assert "--after-days" in plist["ProgramArguments"]
    assert plist["EnvironmentVariables"]["NRC_VOLT_SYNC_SECRET_BACKEND"] == "file"
    assert plist["EnvironmentVariables"]["PYTHONUNBUFFERED"] == "1"
    assert all(command[0][0] == "/bin/launchctl" for command in commands)
    assert cli._uninstall_service(argparse.Namespace()) == 0
    assert not plist_path.exists()
    assert "kept" in capsys.readouterr().out


def test_install_service_omits_unset_secret_backend(tmp_path, monkeypatch) -> None:
    plist_path = tmp_path / "service.plist"
    monkeypatch.delenv("NRC_VOLT_SYNC_SECRET_BACKEND", raising=False)
    monkeypatch.setattr(cli, "CONFIG_PATH", tmp_path / "missing.json")
    monkeypatch.setattr("nrc_volt_sync.config.CONFIG_PATH", tmp_path / "missing.json")
    monkeypatch.setattr(cli, "PLIST_PATH", plist_path)
    monkeypatch.setattr(cli, "LOG_DIR", tmp_path)
    monkeypatch.setattr(cli, "ensure_app_dirs", lambda: None)
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0),
    )
    assert cli._install_service(
        argparse.Namespace(interval_minutes=15, lookback_days=14, limit=10)
    ) == 0
    environment = plistlib.loads(plist_path.read_bytes())["EnvironmentVariables"]
    assert environment == {"PYTHONUNBUFFERED": "1"}


def test_install_service_rejects_nonpositive_values() -> None:
    with pytest.raises(SystemExit, match="must all be positive"):
        cli._install_service(
            argparse.Namespace(interval_minutes=0, lookback_days=14, limit=10)
        )


def test_log_file_redacts_tokens_and_email(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cli, "LOG_DIR", tmp_path)
    monkeypatch.setattr(cli, "ensure_app_dirs", lambda: None)
    root = logging.getLogger()
    for handler in list(root.handlers):
        handler.close()
        root.removeHandler(handler)
    cli._logging(verbose=True)
    logging.getLogger("nrc_volt_sync").info(
        "Authorization: Bearer synthetic-access-token-value runner@example.test"
    )
    for handler in list(root.handlers):
        handler.flush()
    text = (tmp_path / "sync.log").read_text(encoding="utf-8")
    assert "synthetic-access-token-value" not in text
    assert "runner@example.test" not in text
    assert "Bearer <redacted>" in text
    assert "<redacted-email>" in text
    assert (tmp_path / "sync.log").stat().st_mode & 0o777 == 0o600
    for handler in list(root.handlers):
        handler.close()
        root.removeHandler(handler)


def test_auto_sync_reports_unreadable_strava_credentials(monkeypatch, capsys) -> None:
    def unavailable() -> dict[str, str]:
        raise PermissionError("macOS Keychain could not be read")

    monkeypatch.setattr(cli, "load_config", unavailable)
    monkeypatch.setattr(
        cli,
        "load_public_config",
        lambda: {
            "healthkit_outbox": "/synthetic/outbox",
            "strava_client_id": "synthetic-client",
            "strava_expires_at": 1,
        },
    )
    monkeypatch.setattr(cli, "_single_instance", nullcontext)
    monkeypatch.setattr(
        cli,
        "sync_healthkit_many",
        lambda **_kwargs: SyncBatchResult([], [], 0),
    )

    assert cli._sync(_sync_args(source="auto")) == 1
    assert "Strava credentials could not be read" in capsys.readouterr().err


def test_healthkit_id_sync_ignores_unreadable_strava_credentials(monkeypatch, capsys) -> None:
    def unavailable() -> dict[str, str]:
        raise PermissionError("macOS Keychain could not be read")

    monkeypatch.setattr(cli, "load_config", unavailable)
    monkeypatch.setattr(
        cli,
        "load_public_config",
        lambda: {
            "healthkit_outbox": "/synthetic/outbox",
            "strava_client_id": "synthetic-client",
        },
    )
    monkeypatch.setattr(cli, "_single_instance", nullcontext)
    monkeypatch.setattr(
        cli,
        "sync_healthkit_many",
        lambda **_kwargs: SyncBatchResult(
            [SyncResult("healthkit", "synthetic", "validated", "Run", 1000)], [], 1
        ),
    )

    assert cli._sync(_sync_args(source="auto", healthkit_id="synthetic")) == 0
    assert "could not be read" not in capsys.readouterr().err


def test_disconnect_strava_removes_credentials(monkeypatch, capsys) -> None:
    called: list[bool] = []
    monkeypatch.setattr(cli, "clear_secrets", lambda: called.append(True))
    assert cli._disconnect_strava(argparse.Namespace()) == 0
    assert called == [True]
    assert "kept" in capsys.readouterr().out


def test_parser_routes_status_command() -> None:
    args = cli.build_parser().parse_args(["status"])
    assert args.func is cli._status
    assert cli._date_epoch("1970-01-01") == 0
    assert cli._date_epoch("1970-01-01", end=True) == 86400
