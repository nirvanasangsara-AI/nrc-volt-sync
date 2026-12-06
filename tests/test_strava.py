import urllib.parse

import httpx
import pytest

from nrc_volt_sync import strava


def _config(**overrides):
    config = {
        "strava_client_id": "synthetic-client",
        "strava_client_secret": "synthetic-secret",
        "strava_access_token": "synthetic-access",
        "strava_refresh_token": "synthetic-refresh",
        "strava_expires_at": 4_102_444_800,
    }
    config.update(overrides)
    return config


def test_activity_and_stream_requests_use_authorized_api(monkeypatch) -> None:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/streams"):
            return httpx.Response(200, json={"time": {"data": [0, 1]}})
        return httpx.Response(200, json={"id": 101, "sport_type": "Run"})

    monkeypatch.setattr(strava, "load_config", _config)
    client = strava.StravaClient()
    client.client.close()
    client.client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        assert client.activity(101)["id"] == 101
        assert client.streams(101)["time"]["data"] == [0, 1]
    finally:
        client.close()

    assert all(
        request.headers["Authorization"] == "Bearer synthetic-access" for request in requests
    )


def test_rate_limit_is_reported(monkeypatch) -> None:
    monkeypatch.setattr(strava, "load_config", _config)
    client = strava.StravaClient()
    client.client.close()
    client.client = httpx.Client(
        transport=httpx.MockTransport(lambda _request: httpx.Response(429, json={}))
    )
    try:
        with pytest.raises(strava.StravaError, match="rate limit"):
            client.activity(101)
    finally:
        client.close()


def test_expired_token_refreshes_without_exposing_values(monkeypatch) -> None:
    saved = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/token":
            return httpx.Response(
                200,
                json={
                    "access_token": "new-access",
                    "refresh_token": "new-refresh",
                    "expires_at": 4_102_444_800,
                },
            )
        return httpx.Response(200, json={"id": 101})

    monkeypatch.setattr(strava, "load_config", lambda: _config(strava_expires_at=0))
    monkeypatch.setattr(strava, "save_config", lambda value: saved.append(dict(value)))
    client = strava.StravaClient()
    client.client.close()
    client.client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        client.activity(101)
    finally:
        client.close()

    assert saved[0]["strava_access_token"] == "new-access"
    assert saved[0]["strava_refresh_token"] == "new-refresh"


def test_token_error_hides_provider_body(monkeypatch) -> None:
    monkeypatch.setattr(strava, "load_config", lambda: _config(strava_expires_at=0))
    client = strava.StravaClient()
    client.client.close()
    client.client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                400,
                json={"access_token": "synthetic-leak-token", "error": "invalid_grant"},
            )
        )
    )
    try:
        with pytest.raises(strava.StravaError, match="HTTP 400") as exc:
            client.activity(101)
    finally:
        client.close()
    assert "synthetic-leak-token" not in str(exc.value)


def test_callback_query_accepts_only_the_loopback_path() -> None:
    parsed = strava._callback_query("/callback?code=synthetic-code&state=synthetic-state")
    assert parsed is not None
    assert parsed["code"] == ["synthetic-code"]
    assert strava._callback_query("/other?code=synthetic-code") is None


def test_authorize_keeps_client_secret_out_of_the_browser_url(monkeypatch) -> None:
    posted: dict[str, object] = {}

    class FakeResponse:
        status_code = 200
        is_error = False

        def json(self) -> dict[str, object]:
            return {
                "access_token": "synthetic-access",
                "refresh_token": "synthetic-refresh",
                "expires_at": 4_102_444_800,
                "athlete": {"id": 101},
            }

    class FakeClient:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            return None

        def __enter__(self):
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def post(self, _url: str, data: dict[str, str]) -> FakeResponse:
            posted["data"] = dict(data)
            return FakeResponse()

    class FakeServer:
        def __init__(self, address: tuple[str, int], _handler: object) -> None:
            assert address == ("127.0.0.1", 8765)

        def handle_request(self) -> None:
            return None

        def server_close(self) -> None:
            return None

    opened: dict[str, str] = {}

    def open_browser(url: str) -> None:
        opened["url"] = url
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        strava._OAuthHandler.code = "synthetic-code"
        strava._OAuthHandler.returned_state = query["state"][0]
        strava._OAuthHandler.oauth_error = None

    monkeypatch.setattr(strava.webbrowser, "open", open_browser)
    monkeypatch.setattr(strava, "HTTPServer", FakeServer)
    monkeypatch.setattr(strava.httpx, "Client", FakeClient)

    result = strava.authorize("synthetic-client", "synthetic-secret")
    assert "synthetic-secret" not in opened["url"]
    assert "client_secret" not in opened["url"]
    data = posted["data"]
    assert isinstance(data, dict)
    assert data["client_secret"] == "synthetic-secret"
    assert result["strava_access_token"] == "synthetic-access"
