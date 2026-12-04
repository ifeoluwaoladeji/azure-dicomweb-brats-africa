"""Explicit research-instance import and durable, single-worker Azure transfer queue."""
import argparse
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
from urllib.parse import urlparse

import pydicom
import requests
from azure.core.exceptions import AzureError

from dicom_lab import AzureDICOM, compare, check_store

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state"


def db():
    STATE.mkdir(mode=0o700, exist_ok=True)
    connection = sqlite3.connect(STATE / "queue.sqlite")
    connection.row_factory = sqlite3.Row
    connection.execute("""CREATE TABLE IF NOT EXISTS queue (
      destination TEXT NOT NULL, study TEXT NOT NULL, series TEXT NOT NULL,
      instance TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
      last_error TEXT, PRIMARY KEY(destination,study,series,instance))""")
    connection.commit()
    return connection


def digest(content):
    return hashlib.sha256(content).hexdigest()


def orthanc_session():
    base = os.environ.get("ORTHANC_URL", "http://127.0.0.1:18042").rstrip("/")
    parsed = urlparse(base)
    if (parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost")
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path):
        raise RuntimeError("This lab only accepts a loopback HTTP Orthanc URL.")
    password = os.environ.get("ORTHANC_PASSWORD")
    if not password:
        raise RuntimeError("Set ORTHANC_PASSWORD from your local Orthanc configuration.")
    session = requests.Session()
    session.auth = ("lab", password)
    return base, session


def orthanc_request(session, method, url, **kwargs):
    response = session.request(method, url, timeout=(10, 60), allow_redirects=False, **kwargs)
    if not 200 <= response.status_code < 300:
        raise RuntimeError(f"Orthanc HTTP {response.status_code}")
    return response


def import_manifest(manifest_path):
    from dicom_lab import validate_base_url
    destination = validate_base_url(os.environ.get("DICOM_SERVICE_URL", ""))
    manifest_path = Path(manifest_path).resolve()
    manifest = json.loads(manifest_path.read_text())
    entries = manifest["instances"]
    if not entries:
        raise RuntimeError("Manifest is empty")
    # Preflight all files before importing any. Scope is explicitly selected files only.
    selected = []
    for item in entries:
        path = (manifest_path.parent / item["file"]).resolve()
        if path.parent != manifest_path.parent:
            raise RuntimeError("Expected files immediately next to manifest")
        content = path.read_bytes()
        source = pydicom.dcmread(io.BytesIO(content))
        for key, field in [("StudyInstanceUID", "study"), ("SeriesInstanceUID", "series"),
                           ("SOPInstanceUID", "instance")]:
            if str(getattr(source, key)) != item[field]:
                raise RuntimeError("Manifest identifiers differ from file")
        if len(content) > 8 * 1024 * 1024:
            raise RuntimeError("This small-image lab limits each instance to 8 MiB")
        selected.append((source, content))
    base, session = orthanc_session()
    connection = db()
    for source, content in selected:
        response = orthanc_request(session, "POST", base + "/instances", data=content,
                                   headers={"Content-Type": "application/dicom"})
        orthanc_id = response.json()["ID"]
        # Queue the bytes actually retrieved from Orthanc, not the input directory.
        retrieved = orthanc_request(session, "GET", base + f"/instances/{orthanc_id}/file").content
        ds = pydicom.dcmread(io.BytesIO(retrieved))
        compare(source, ds)
        sha = digest(retrieved)
        key = (destination, str(ds.StudyInstanceUID), str(ds.SeriesInstanceUID), str(ds.SOPInstanceUID))
        existing = connection.execute(
            "SELECT sha256 FROM queue WHERE destination=? AND study=? AND series=? AND instance=?", key
        ).fetchone()
        if existing and existing["sha256"] != sha:
            raise RuntimeError("Same DICOM identifiers with different bytes; manual review required")
        spool = STATE / f"{sha}.dcm"
        if not spool.exists():
            temporary = spool.with_suffix(".tmp")
            with temporary.open("wb") as stream:
                stream.write(retrieved)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(spool)
        connection.execute("""INSERT OR IGNORE INTO queue
            (destination,study,series,instance,path,sha256) VALUES (?,?,?,?,?,?)""", (*key, str(spool), sha))
        connection.commit()
        print(f"Imported into Orthanc and queued: {ds.SOPInstanceUID}")
    connection.close()


def remote_path(item):
    return f'/studies/{item["study"]}/series/{item["series"]}/instances/{item["instance"]}'


def fetch_existing(client, item):
    """404 is absence; permission/network/server errors must never be treated as absence."""
    token = client.credential.get_token("https://dicom.healthcareapis.azure.com/.default").token
    response = client.session.get(client.base + remote_path(item), headers={
        "Authorization": f"Bearer {token}", "Accept": "application/dicom; transfer-syntax=*"
    }, timeout=(15, 120), allow_redirects=False)
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        raise RuntimeError(f"Azure retrieval HTTP {response.status_code}")
    if response.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/dicom":
        raise RuntimeError("Expected application/dicom from Azure")
    return pydicom.dcmread(io.BytesIO(response.content))


def transfer(client, item, fault=False):
    raw = Path(item["path"]).read_bytes()
    if digest(raw) != item["sha256"]:
        raise RuntimeError("Spool checksum mismatch; transfer stopped")
    source = pydicom.dcmread(io.BytesIO(raw))
    received = fetch_existing(client, item)
    if received is not None:
        compare(source, received)
        return "already-present-and-verified"
    if fault:
        raise RuntimeError("Simulated Azure outage before upload; item retained")
    response = client.request("POST", "/studies", data=raw, headers={
        "Content-Type": "application/dicom", "Accept": "application/dicom+json"
    })
    payload = response.json()
    try:
        check_store(payload, [item["instance"]], response.status_code)
    except RuntimeError as exc:
        raise RuntimeError("STOW returned incomplete/warning response; manual review required") from exc
    received = fetch_existing(client, item)
    if received is None:
        raise RuntimeError("Upload returned success but retrieval not yet available; retry later")
    compare(source, received)
    return "uploaded-and-verified"


def work(fault=False):
    connection = db()
    client = AzureDICOM()
    rows = connection.execute(
        "SELECT * FROM queue WHERE destination=? AND status='pending' ORDER BY rowid", (client.base,)
    ).fetchall()
    for item in rows:
        key = (item["destination"], item["study"], item["series"], item["instance"])
        connection.execute("""UPDATE queue SET attempts=attempts+1
            WHERE destination=? AND study=? AND series=? AND instance=?""", key)
        connection.commit()
        try:
            if fault:
                raise RuntimeError("Simulated network outage; no Azure request made")
            result = transfer(client, item)
        except Exception as exc:
            # Retain the item. Only a terse exception class is persisted; no tokens/response bodies.
            connection.execute("""UPDATE queue SET last_error=?
                WHERE destination=? AND study=? AND series=? AND instance=?""",
                (type(exc).__name__, *key))
            connection.commit()
            print(f"Transfer stopped: {type(exc).__name__}: {str(exc)[:180]}", file=sys.stderr)
            print("Item remains pending; resolve the error and run work again.", file=sys.stderr)
            connection.close()
            return 1
        connection.execute("""UPDATE queue SET status='verified',last_error=NULL
            WHERE destination=? AND study=? AND series=? AND instance=?""", key)
        connection.commit()
        print(f'{result}: {item["instance"]}')
    if not rows:
        print("No pending items for this Azure destination.")
    connection.close()
    return 0


def status():
    connection = db()
    for row in connection.execute("SELECT status,COUNT(*) AS n FROM queue GROUP BY status"):
        print(f'{row["status"]}: {row["n"]}')
    if not connection.execute("SELECT 1 FROM queue LIMIT 1").fetchone():
        print("Queue is empty")
    connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("import").add_argument("manifest")
    worker = sub.add_parser("work")
    worker.add_argument("--simulate-outage", action="store_true")
    sub.add_parser("status")
    args = parser.parse_args()
    # All commands use one advisory lock. OS releases it on process exit/crash.
    STATE.mkdir(mode=0o700, exist_ok=True)
    with (STATE / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another bridge command is running")
        if args.command == "import":
            import_manifest(args.manifest)
        elif args.command == "work":
            return work(args.simulate_outage)
        else:
            status()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, ValueError, OSError, requests.RequestException, AzureError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
