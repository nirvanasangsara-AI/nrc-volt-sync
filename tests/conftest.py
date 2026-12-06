import os

# Force the file store for every test, even when the developer shell selected Keychain.
# setdefault would leave that live backend in place and could read real credentials.
os.environ["NRC_VOLT_SYNC_SECRET_BACKEND"] = "file"
