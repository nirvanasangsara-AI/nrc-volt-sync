# Changelog

All notable changes are documented here. NRC Volt Sync follows semantic versioning while the
provider integrations remain beta.

## Unreleased

## 0.4.0 - 2026-12-06

- Store Strava client secrets and OAuth tokens in the macOS Keychain and move them out of
  `config.json` on the next launch. When Keychain is unavailable, store them in an owner-only
  `secrets.json`. `disconnect-strava` removes those credentials.
- Keep Garmin session files on disk, because the Garmin client reads them there, and force that
  directory to mode `0700` and the files to mode `0600`.
- Redact bearer tokens, token fields, JWTs, and email addresses from logs and saved error text,
  including token fields written as JSON or Python dictionary text. HTTP and Garmin client logs
  stay at warning level.
- Remember an explicit `NRC_VOLT_SYNC_SECRET_BACKEND` choice in `config.json` only after that
  store holds the Strava credentials, and copy it into the LaunchAgent. An existing
  `secrets.json` stays in the file store until Keychain is selected explicitly.
  `disconnect-strava` removes the file store even when Keychain cleanup fails, and a denied
  Keychain delete is reported. Automatic sync reports that failure instead of treating Strava
  as unconfigured. A HealthKit-only request does not fail because Strava could not be read.
  The file store is removed only after Keychain readback confirms the migrated credentials.
  A token refresh cannot replace that file between the snapshot and the delete.
  The file is removed only after the Keychain preference is saved.
- HealthKit setup and HealthKit-only sync read public settings without opening the Strava Keychain.
- Refuse symlinked config, secret, token, and FIT paths. Write FIT files with owner-only
  permissions from the moment they are created.
- Upgrade dependencies, including urllib3 2.8.0 and msgpack 1.2.3 or newer.
- Pin GitHub Actions to commit SHAs, ignore more secret and health-export filenames, and run
  gitleaks plus `pip-audit` in CI.

## 0.3.0 - 2026-08-10

- Add an open-source iOS 17 HealthKit companion and user-selected Files outbox for direct,
  Strava-free Apple Watch run ingestion.
- Preserve real HealthKit route and sensor timestamps, including heart rate, distance, speed, power,
  stride length, vertical oscillation, and ground-contact time; never synthesize cadence.
- Add `configure-healthkit`, source auto-selection, historical HealthKit backfill, optional portable
  FIT export, Garmin-origin filtering, and automatic-service compatibility.
- Migrate the duplicate database from a Strava-only key to `(source, source ID)` while preserving
  prior completion state and removing legacy raw provider payloads.
- Add synthetic Python and Swift schema tests plus a CI-built unsigned iOS simulator target.
- Document free Apple personal signing, iOS background timing, privacy boundaries, and manual FIT
  reuse for services with official import support.

## 0.2.0 - 2026-08-10

- Return a non-zero exit code when any activity fails, while continuing the remaining batch.
- Remove raw Garmin provider responses from the local state database and migrate existing data.
- Discard orphan sensor streams when a FIT file must use a summary-only timeline.
- Use the absolute macOS `launchctl` path for background-service operations.
- Expand synthetic test coverage to the CLI, configuration, Strava, Garmin, state migration,
  duplicate handling, and upload failure paths; enforce at least 80% coverage in CI.
- Add dependency-update automation, third-party notices, and a public beta test guide.

## 0.1.0 - 2026-08-09

- Initial public alpha with Apple Watch/Strava to Garmin Connect run conversion and sync.
