import os

import pytest

# Force the file store for every test, even when the developer shell selected Keychain.
# setdefault would leave that live backend in place and could read real credentials.
os.environ["NRC_VOLT_SYNC_SECRET_BACKEND"] = "file"


class PasswordDeleteError(Exception):
    pass


@pytest.fixture(autouse=True)
def isolated_keychain(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep pytest off the macOS Keychain, including disconnect cleanup."""
    memory: dict[tuple[str, str], str] = {}

    class IsolatedKeychain:
        def get_password(self, service: str, account: str) -> str | None:
            return memory.get((service, account))

        def set_password(self, service: str, account: str, password: str) -> None:
            memory[(service, account)] = password

        def delete_password(self, service: str, account: str) -> None:
            if (service, account) not in memory:
                raise PasswordDeleteError("missing")
            del memory[(service, account)]

    monkeypatch.setattr(
        "nrc_volt_sync.config._keychain_backend", lambda: IsolatedKeychain()
    )
