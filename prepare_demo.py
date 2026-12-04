"""Copy derived research DICOM into this lab with fresh UIDs; originals are unchanged."""
import argparse
import json
from pathlib import Path
import pydicom
from pydicom.uid import SecondaryCaptureImageStorage, generate_uid

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("manifest", help="Existing brats-demo/data/manifest.json")
args = parser.parse_args()
manifest_path = Path(args.manifest).resolve()
source = json.loads(manifest_path.read_text())
if source.get("source") != "BraTS-Africa":
    raise SystemExit("Expected your derived BraTS-Africa demonstration manifest")
destination = Path(__file__).resolve().parent / "data"
if destination.exists():
    raise SystemExit("data already exists; do not regenerate UIDs for an existing transfer run")
prepared = []
study = generate_uid()
series_map = {}
for item in source["instances"]:
    original_path = (manifest_path.parent / item["file"]).resolve()
    if original_path.parent != manifest_path.parent:
        raise SystemExit("Unexpected input path")
    ds = pydicom.dcmread(original_path)
    if ds.SOPClassUID != SecondaryCaptureImageStorage:
        raise SystemExit("Only derived Secondary Capture tutorial images are supported")
    original_series = str(ds.SeriesInstanceUID)
    if original_series not in series_map:
        series_map[original_series] = generate_uid()
    ds.StudyInstanceUID = study
    ds.SeriesInstanceUID = series_map[original_series]
    ds.SOPInstanceUID = generate_uid()
    ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
    prepared.append((item["file"], ds))
if len(prepared) != 3:
    raise SystemExit("Expected exactly three derived research images")
destination.mkdir()
entries = []
for filename, ds in prepared:
    ds.save_as(destination / filename, enforce_file_format=True)
    entries.append({"file": filename, "study": str(ds.StudyInstanceUID),
                    "series": str(ds.SeriesInstanceUID), "instance": str(ds.SOPInstanceUID)})
source["instances"] = entries
source["transfer_lab_note"] = "Copied derived objects with fresh UIDs for a new transfer experiment"
(destination / "manifest.json").write_text(json.dumps(source, indent=2) + "\n")
print("Prepared three copied research objects with fresh UIDs in data/; originals unchanged.")
