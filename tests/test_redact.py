from nrc_volt_sync.redact import redact_text


def test_redact_text_hides_quoted_json_and_dictionary_tokens() -> None:
    json_text = '{"access_token": "synthetic-access", "refresh_token": "synthetic-refresh"}'
    redacted = redact_text(json_text)
    assert "synthetic-access" not in redacted
    assert "synthetic-refresh" not in redacted
    assert '"access_token": "<redacted>"' in redacted

    python_text = "{'client_secret': 'synthetic-secret', 'password': 'synthetic-password'}"
    redacted_python = redact_text(python_text)
    assert "synthetic-secret" not in redacted_python
    assert "synthetic-password" not in redacted_python
    assert "'client_secret': '<redacted>'" in redacted_python


def test_redact_text_keeps_ordinary_words() -> None:
    message = "Garmin authentication failed. The password was not saved."
    assert redact_text(message) == message
