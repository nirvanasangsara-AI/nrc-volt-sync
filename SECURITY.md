# Security policy

## Reporting a vulnerability

Please use GitHub's private **Report a vulnerability** security-advisory flow. Do not open a public issue containing credentials, activity data, GPS traces, private API responses, or reproduction files from a real account.

Include only synthetic examples and the smallest code excerpt necessary to explain the issue.

## Supported versions

This project is currently beta software. Security fixes target the latest release and the default branch.

## Credential model

- Strava uses OAuth with the minimal `activity:read_all` scope required to read private activities selected by the account owner. The local callback is bound to `127.0.0.1` and accepts only `/callback`.
- Strava client secrets, access tokens, and refresh tokens are stored in the macOS Keychain service `io.github.nrcvoltsync`. They are removed from `config.json` only after the Keychain write succeeds. A mode `0600` `secrets.json` file is used when Keychain is unavailable, including when `NRC_VOLT_SYNC_SECRET_BACKEND=file` is set.
- `nrc-volt-sync disconnect-strava` deletes those Keychain or `secrets.json` entries. Deleting `~/Library/Application Support/NRCVoltSync/` does not remove Keychain items.
- Garmin authentication is handled by the community `garminconnect` client. The account password is not saved. Session tokens remain in the Application Support `garmin` directory because that client requires a filesystem token store. The directory is mode `0700` and token files are mode `0600`.
- Logs and stored sync errors are redacted for bearer tokens, token fields, JWTs, and email addresses. Provider HTTP libraries are kept at warning level so authorization headers are not written to the log.
- Runtime secrets never belong in Git, environment screenshots, issue bodies, or CI variables for this project.

## Repository checks

CI pins GitHub Actions to commit SHAs, runs `pip-audit` and `bandit`, and scans history with gitleaks using `.gitleaks.toml`. Dependabot updates Python and Actions dependencies weekly.

## Threat boundaries

NRC Volt Sync does not protect against a user account or Mac that is already compromised. A process running as the same macOS user may be able to read the local Application Support folder. Keep FileVault enabled, use a protected user account, and do not run untrusted code under the same account.

## Dependency and provider risk

Garmin upload uses an unofficial client for a private API. Provider changes, authentication challenges, or rate limits can affect availability. Pin and review dependency updates, and validate one activity before any historical backfill.
