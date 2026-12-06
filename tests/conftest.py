import os

# Keep pytest off the macOS Keychain. Production on macOS uses Keychain unless this
# variable selects the owner-only file store.
os.environ.setdefault("NRC_VOLT_SYNC_SECRET_BACKEND", "file")
