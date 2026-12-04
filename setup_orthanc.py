"""Create a private local test configuration. Does not start Docker or write to Azure."""
import json
import os
from pathlib import Path
import secrets

root = Path(__file__).resolve().parent
config = root / "orthanc.json"
if config.exists():
    raise SystemExit("orthanc.json already exists; keep the existing credentials.")
value = {
    "Name": "Azure Research Lab",
    "StorageDirectory": "/var/lib/orthanc/db",
    "IndexDirectory": "/var/lib/orthanc/db",
    "RemoteAccessAllowed": True,
    "AuthenticationEnabled": True,
    "RegisteredUsers": {"lab": secrets.token_urlsafe(24)},
    "DicomServerEnabled": False,
    "HttpPort": 8042,
}
with config.open("x") as stream:
    os.chmod(config, 0o600)
    json.dump(value, stream, indent=2)
print("Created orthanc.json with a generated password; do not commit it.")
