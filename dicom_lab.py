"""Synthetic DICOM -> Azure DICOMweb -> verified DICOM. See README.md."""
import argparse
import io
import json
import os
from pathlib import Path
import sys
from uuid import uuid4
from urllib.parse import urlparse

from azure.identity import AzureCliCredential
import numpy as np
from PIL import Image, ImageDraw
import pydicom
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, SecondaryCaptureImageStorage, generate_uid
import requests

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUTPUT = ROOT / "output"
SCOPE = "https://dicom.healthcareapis.azure.com/.default"


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def generate():
    """Refuse to replace a study that may already be uploaded."""
    if (DATA / "manifest.json").exists():
        raise RuntimeError("Samples already exist. Keep them for this lab; generation is not needed again.")
    DATA.mkdir(parents=True, exist_ok=True)
    study = generate_uid()
    series = [generate_uid(), generate_uid()]
    entries = []
    for index, name in enumerate(["circle", "square", "triangle"]):
        image = Image.new("L", (128, 128), 0)
        draw = ImageDraw.Draw(image)
        if name == "circle":
            draw.ellipse((24, 24, 104, 104), fill=200)
        elif name == "square":
            draw.rectangle((24, 24, 104, 104), fill=200)
        else:
            draw.polygon([(64, 20), (108, 108), (20, 108)], fill=200)
        uid = generate_uid()
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = SecondaryCaptureImageStorage
        meta.MediaStorageSOPInstanceUID = uid
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds = FileDataset(str(DATA / f"{name}.dcm"), {}, file_meta=meta, preamble=b"\0" * 128)
        ds.SOPClassUID = SecondaryCaptureImageStorage
        ds.SOPInstanceUID = uid
        ds.StudyInstanceUID = study
        ds.SeriesInstanceUID = series[0 if index < 2 else 1]
        ds.PatientName = "SYNTHETIC^TUTORIAL"
        ds.PatientID = "SYNTHETIC-001"
        ds.PatientBirthDate = ""
        ds.PatientSex = ""
        ds.StudyDate = "20261203"
        ds.StudyTime = "120000"
        ds.StudyID = "TUTORIAL01"
        ds.AccessionNumber = ""
        ds.ReferringPhysicianName = ""
        ds.StudyDescription = "Synthetic shapes for Azure DICOM tutorial"
        ds.SeriesDescription = "Synthetic shapes"
        ds.SeriesNumber = 1 if index < 2 else 2
        ds.InstanceNumber = index + 1
        ds.Modality = "OT"
        ds.ConversionType = "WSD"
        ds.Manufacturer = "Tutorial"
        ds.ImageType = ["DERIVED", "SECONDARY"]
        ds.PatientOrientation = ""
        ds.BurnedInAnnotation = "NO"
        ds.Rows = ds.Columns = 128
        ds.SamplesPerPixel = 1
        ds.PhotometricInterpretation = "MONOCHROME2"
        ds.BitsAllocated = ds.BitsStored = 8
        ds.HighBit = 7
        ds.PixelRepresentation = 0
        ds.PixelData = image.tobytes()
        ds.save_as(DATA / f"{name}.dcm", enforce_file_format=True)
        image.save(DATA / f"{name}.png")
        entries.append({"file": f"{name}.dcm", "study": study,
                        "series": str(ds.SeriesInstanceUID), "instance": uid})
    save_json(DATA / "manifest.json", {"synthetic": True, "instances": entries})
    print("Generated 1 study, 2 series, 3 instances. Open data/*.png to preview.")


def manifest():
    path = DATA / "manifest.json"
    if not path.exists():
        raise RuntimeError("Run: python lab.py generate")
    value = json.loads(path.read_text())
    if value.get("synthetic") is not True or len(value.get("instances", [])) != 3:
        raise RuntimeError("Expected the three generated synthetic samples.")
    return value["instances"]


def validate_base_url(value):
    """Restrict token transmission to the standard Azure public-cloud service host."""
    parsed = urlparse(value)
    if (parsed.scheme != "https" or not parsed.hostname
            or not parsed.hostname.endswith(".dicom.azurehealthcareapis.com")
            or parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise RuntimeError("Set DICOM_SERVICE_URL to the HTTPS Service URL from Azure Overview, without /v2.")
    return value.rstrip("/") + "/v2"


class AzureDICOM:
    def __init__(self):
        self.base = validate_base_url(os.environ.get("DICOM_SERVICE_URL", ""))
        self.credential = AzureCliCredential()
        self.session = requests.Session()

    def request(self, method, path, **kwargs):
        # Acquire through the credential on each call; it handles token lifetime.
        token = self.credential.get_token(SCOPE).token
        headers = kwargs.pop("headers", {})
        headers["Authorization"] = f"Bearer {token}"
        response = self.session.request(method, self.base + path, headers=headers,
                                        timeout=(15, 120), allow_redirects=False, **kwargs)
        if not 200 <= response.status_code < 300:
            # No tokens or request headers are printed. Only use synthetic files in this lab.
            raise RuntimeError(f"{method} {path}: HTTP {response.status_code}\n{response.text[:1200]}")
        return response


def multipart(files):
    boundary = "dicom-" + uuid4().hex
    body = b""
    for content in files:
        body += (f"--{boundary}\r\nContent-Type: application/dicom\r\n\r\n".encode()
                 + content + b"\r\n")
    body += f"--{boundary}--\r\n".encode()
    return body, f'multipart/related; type="application/dicom"; boundary={boundary}'


def check_store(payload, expected, status):
    """A 2xx response alone does not establish complete storage success."""
    if not isinstance(payload, dict):
        raise RuntimeError("Unexpected STOW response: expected one DICOM JSON dataset.")
    failed = payload.get("00081198", {}).get("Value", [])
    stored = payload.get("00081199", {}).get("Value", [])
    actual = {item.get("00081155", {}).get("Value", [None])[0] for item in stored}
    warnings = any(item.get("00081196", {}).get("Value")
                   or item.get("00741048", {}).get("Value") for item in stored)
    if status != 200 or failed or warnings or actual != set(expected):
        raise RuntimeError("STOW was incomplete or returned warnings. Inspect output/stow-response.json before continuing.")


def upload(client):
    entries = manifest()
    body, content_type = multipart([(DATA / item["file"]).read_bytes() for item in entries])
    response = client.request("POST", "/studies", data=body,
                              headers={"Content-Type": content_type, "Accept": "application/dicom+json"})
    payload = response.json()
    save_json(OUTPUT / "stow-response.json", payload)
    check_store(payload, [item["instance"] for item in entries], response.status_code)
    print("STOW verified: all 3 instances stored without reported warnings.")


def query(client):
    study = manifest()[0]["study"]
    response = client.request("GET", "/studies", params={"StudyInstanceUID": study},
                              headers={"Accept": "application/dicom+json"})
    payload = [] if response.status_code == 204 else response.json()
    save_json(OUTPUT / "qido-studies.json", payload)
    if not isinstance(payload, list) or not any(
            item.get("0020000D", {}).get("Value") == [study] for item in payload):
        raise RuntimeError("QIDO did not find this study. Check upload output, URL and permissions; retry query later.")
    print("QIDO verified: the generated StudyInstanceUID was found.")


def compare(original, received):
    for key in ["StudyInstanceUID", "SeriesInstanceUID", "SOPInstanceUID", "SOPClassUID", "PatientID"]:
        if getattr(original, key) != getattr(received, key):
            raise RuntimeError(f"Round-trip mismatch: {key}")
    if original.pixel_array.shape != received.pixel_array.shape or not np.array_equal(
            original.pixel_array, received.pixel_array):
        raise RuntimeError("Round-trip mismatch: decoded pixels")


def retrieve(client):
    OUTPUT.mkdir(exist_ok=True)
    # Remove stale success evidence before starting a new attempt.
    (OUTPUT / "verification.json").unlink(missing_ok=True)
    verified = []
    for item in manifest():
        path = f'/studies/{item["study"]}/series/{item["series"]}/instances/{item["instance"]}'
        response = client.request("GET", path, headers={"Accept": "application/dicom; transfer-syntax=*"})
        media_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if media_type != "application/dicom":
            raise RuntimeError(f"Expected application/dicom, received {media_type!r}")
        original = pydicom.dcmread(DATA / item["file"])
        received = pydicom.dcmread(io.BytesIO(response.content))
        compare(original, received)
        (OUTPUT / item["file"]).write_bytes(response.content)
        # These synthetic files have unsigned 8-bit pixels; no clinical windowing is needed.
        Image.fromarray(received.pixel_array).save(OUTPUT / item["file"].replace(".dcm", ".png"))
        verified.append({"file": item["file"], "identifiers_match": True, "pixels_match": True})
        print(f'WADO verified: {item["file"]}; identifiers and pixels match.')
    save_json(OUTPUT / "verification.json", {"source": "live Azure DICOM service", "verified": verified})


def local_check():
    for item in manifest():
        ds = pydicom.dcmread(DATA / item["file"])
        if str(ds.file_meta.TransferSyntaxUID) != str(ExplicitVRLittleEndian):
            raise RuntimeError("Expected Explicit VR Little Endian")
        if (str(ds.SOPInstanceUID) != item["instance"] or str(ds.SeriesInstanceUID) != item["series"]
                or str(ds.StudyInstanceUID) != item["study"]):
            raise RuntimeError("Manifest does not match DICOM identifiers")
        expected = np.asarray(Image.open(DATA / item["file"].replace(".dcm", ".png")))
        if not np.array_equal(expected, ds.pixel_array):
            raise RuntimeError("Local PNG and DICOM pixels differ")
    print("Local checks passed: 3 readable DICOM instances; identifiers and PNG pixels match. Azure not tested.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["generate", "local-check", "upload", "query", "retrieve"])
    command = parser.parse_args().command
    if command == "generate":
        generate()
    elif command == "local-check":
        local_check()
    else:
        {"upload": upload, "query": query, "retrieve": retrieve}[command](AzureDICOM())


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, requests.RequestException, ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
