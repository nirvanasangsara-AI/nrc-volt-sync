# Privacy

NRC Volt Sync is local-first. It has no developer-operated server, analytics, telemetry, advertising, or crash-reporting endpoint.

## Data flows

The program communicates directly from the user's Mac with:

- A user-selected local/iCloud Drive/Files outbox written by the included iPhone HealthKit companion.
- Strava OAuth and API to read authorized activities and streams, only when Strava is configured.
- Garmin Connect to authenticate, check duplicates, and upload FIT activities.
- Nike Run Club indirectly through the user's existing Garmin–Nike partner connection.

No project maintainer receives these requests or credentials.

## Local sensitive data

Runtime data is stored under `~/Library/Application Support/NRCVoltSync/` with owner-only permissions. It can include:

- Garmin email and session tokens
- Strava client ID and token expiry. The Strava client secret, access token, and refresh token are stored in the macOS Keychain (service `io.github.nrcvoltsync`), or in owner-only `secrets.json` when Keychain is unavailable
- Strava and Garmin activity identifiers
- HealthKit workout UUIDs and configured outbox/export directory paths
- Activity dates, device names, distances, and synchronization results
- FIT files containing GPS routes, timestamps, heart rate, altitude, power, or cadence
- Rotating logs and a SQLite duplicate-prevention database

The Garmin password is passed to the authentication client during setup and is not written to the NRC Volt Sync configuration file.

The iPhone companion requests read-only HealthKit access and writes only Apple-origin running
workouts to the folder selected through Apple's system picker. It has no analytics, network client,
maintainer endpoint, or hosted credential store. That outbox and any optional portable FIT directory
can contain precise health and location data and must remain private.

## Repository safeguards

- Runtime files are outside the repository.
- Common token, configuration, database, log, and FIT filenames are ignored by Git.
- Config files and token files are created with mode `0600`; data directories use `0700`. Strava secrets are kept in Keychain on macOS.
- Sync logs pass through a redaction filter before they are written.
- `status` replaces every persisted account value with `<stored>` and abbreviates the home directory as `~`.
- HTTP client request logs are suppressed at normal log level.
- The state database stores only the minimum duplicate-prevention fields; version 0.2 migrates away
  legacy raw Garmin response payloads and version 0.3 preserves those minimal rows in a
  source-neutral schema.

## Before sharing diagnostics

Never publish:

- `~/Library/Application Support/NRCVoltSync/`
- `.fit` files or route screenshots
- Strava or Garmin activity URLs and IDs
- email addresses, athlete IDs, client IDs, client secrets, OAuth tokens, cookies, or session files
- raw logs without reviewing every line

Use synthetic data in bug reports. The issue template intentionally asks users to confirm that all identifiers were removed.

## Removing local data

`nrc-volt-sync uninstall-service` removes only the automatic scheduler. It intentionally keeps credentials and history to preserve duplicate protection.

To remove Strava credentials, run `nrc-volt-sync disconnect-strava`. That deletes the Keychain items or `secrets.json` entries and leaves Garmin session files and sync history in place.

To remove all local account and health data, first stop the service, run `disconnect-strava`, then manually archive or delete `~/Library/Application Support/NRCVoltSync/`. Deleting the folder does not delete macOS Keychain items. That action is irreversible unless the folder and Keychain items are backed up.

## 한국어 요약

이 프로그램은 운영자가 관리하는 서버나 분석 기능이 없는 로컬 도구입니다. Strava 비밀값은 macOS 키체인에 저장되고, Garmin 세션 파일과 FIT, GPS, 심박, 활동 ID, 로그는 `~/Library/Application Support/NRCVoltSync/`에 저장됩니다. 해당 폴더, 키체인 항목, 실제 FIT·로그·화면 캡처는 공개하지 마세요.
