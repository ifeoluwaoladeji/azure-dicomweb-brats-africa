# Orthanc to Azure: a queued DICOMweb research lab

Connect an isolated test Orthanc server to Azure Health Data Services. Import three explicitly selected derived research DICOM images, snapshot the files returned by Orthanc into a durable local queue, then store and retrieve them from Azure to check identifiers and decoded pixels.

## Why this matters to a hospital

A proposed hybrid imaging workflow can retain local image access while an integration worker transfers selected objects to another archive or application. This can support work toward referral image exchange, additional archive copies or approved research access. It requires further components to become a clinical service: diagnostic viewing, patient matching, reporting integration, consent/governance, retention, access auditing and restoration testing.

This project demonstrates the transfer component with a **test PACS**. It does not replace a hospital PACS or demonstrate clinical readiness. Traditional DICOM/DIMSE and DICOMweb are different protocol interfaces. This first Orthanc lab uses its REST import API, not a scanner C-STORE association; the container's DICOM listener is disabled. Scanner integration is a separate next milestone.

```mermaid
flowchart TD
  A["Selected research DICOM"] --> B["Test Orthanc"]
  B --> C["Local spool and SQLite queue"]
  C --> D["Azure DICOM service"]
  D --> E["Retrieve and verify"]
  E --> C
```

## What has actually been tested

- **Earlier direct-to-Azure lab, user-run:** three BraTS-Africa-derived FLAIR captures uploaded, queried and retrieved; checked identifiers and decoded pixels matched for slices 62, 77 and 92. That earlier run did not include Orthanc.
- **This new bridge, offline:** seven tests pass, including simulated outage/restart, existing-object verification, corruption detection, destination isolation and refusal to treat HTTP 403 as absence.
- **Live bridge, user-run on 4 December 2026:** Orthanc 1.13.1 started in Docker; three fresh research instances imported and queued. An injected pre-request failure left all three pending. The next worker invocation uploaded and verified all three; a further invocation found no pending work. See [validation record](docs/VALIDATION.md). Actual network interruption during upload remains untested.

## Prerequisites

Use your VS Code WSL Ubuntu terminal, working Docker Engine/Compose, Python 3.12 and Azure CLI. You already have a deployed Azure DICOM service and a user with DICOM Data Owner on the lab service. Only use the public research derivatives from the prior tutorial. Do not point this at HASKE or another operational PACS.

Extract this package as a separate `orthanc-azure-lab` directory alongside `azure-dicom-tutorial-01`. In VS Code, open the new directory and run:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --timeout 300 -r requirements.txt
python -m unittest -v
python setup_orthanc.py
docker compose up -d
docker compose logs --tail 30 orthanc
```

`setup_orthanc.py` generates a local `orthanc.json` containing a random password. The file is excluded from Git. Orthanc's HTTP port is published only on `127.0.0.1:18042`. Research storage persists in a Docker named volume. The pinned image is `jodogne/orthanc:1.13.1`; record the image digest actually pulled when running your lab.

Set the local worker credentials without printing the password:

```bash
export ORTHANC_URL='http://127.0.0.1:18042'
export ORTHANC_PASSWORD="$(python -c 'import json; print(json.load(open("orthanc.json"))["RegisteredUsers"]["lab"])')"
```

Check that Orthanc is ready:

```bash
python - <<'PY'
from bridge import orthanc_session, orthanc_request
url, session = orthanc_session()
info = orthanc_request(session, 'GET', url + '/system').json()
print('Orthanc:', info['Name'], 'Version:', info['Version'])
PY
```

Open http://127.0.0.1:18042 in your Windows browser for Orthanc Explorer. Username is `lab`; find the generated password in your local `orthanc.json`. Keep that file private. A reachable HTTP listener does not mean anonymous access: authentication is enabled.

## Standalone synthetic smoke test

Readers without the earlier MRI derivatives can generate synthetic DICOM shapes locally with `python dicom_lab.py generate`, then follow import/work/status using `data/manifest.json`. This exercises the same transfer queue without downloading research data. Choose either this route or the MRI route below for a fresh run; both use `data/`, and neither should overwrite existing experiment data.

## Prepare three new research objects

The previous MRI objects already exist in Azure. To demonstrate a **new** upload, copy them with fresh study/series/instance UIDs into this experiment. This is deliberately a new research dataset identity, not a mechanism to preserve clinical identity across systems. The original files stay unchanged.

Adjust the manifest argument if the folders were extracted somewhere else:

```bash
python prepare_demo.py ../azure-dicom-tutorial-01/brats-demo/data/manifest.json
```

Do not rerun this preparation during an existing transfer experiment. The generated manifest and files are in `data/`. The MRI derivatives originated from processed BraTS-Africa FLAIR NIfTI, with one volume-wide nonzero-foreground percentile range (350 to 10237 in the recorded run), clipping and rounding to 8-bit, and axial display reorientation. These are Secondary Capture objects, not scanner-original MR instances. Pixel checks apply to the derived objects, not lossless preservation of NIfTI intensities or spatial geometry.

## Import into Orthanc and queue

Copy the **actual Service URL** from your Azure DICOM service Overview (without `/v2`):

```bash
export DICOM_SERVICE_URL='https://YOUR-SERVICE.dicom.azurehealthcareapis.com'
python bridge.py import data/manifest.json
python bridge.py status
```

Expected first-run queue: `pending: 3`. The command imports selected instances into Orthanc, downloads them back, checks them, then writes those Orthanc-returned bytes to `state/`. It never scans or bulk-exports a PACS. On rerun the queue's destination and DICOM identifiers deduplicate entries; changed source bytes under existing identifiers stop for review.

Use Orthanc Explorer to confirm that your study is present locally. Keep it in Orthanc throughout the experiment.

## Controlled interruption and recovery

First demonstrate a stopped transfer without disabling your laptop's network:

```bash
python bridge.py work --simulate-outage
python bridge.py status
```

An error exit is expected. All three instances should remain pending. This flag injects a failure before any Azure request; **it is not a real network-disconnection experiment**.

Sign in with the same account that has the DICOM data role, then resume with the same destination URL and existing state:

```bash
az login --use-device-code
python bridge.py work
python bridge.py status
```

Expected successful final queue: `verified: 3`. Each object is checked remotely before upload. If absent, it is uploaded and retrieved for comparison. A matching existing instance is verified without another upload. No remote objects are overwritten or deleted. If the worker exits after an Azure upload but before saving local completion, the next invocation retrieves and compares before deciding whether another upload is necessary.

Run `python bridge.py work` again: it should report no pending items for that destination. Switching destinations does not redirect existing entries; importing again explicitly creates entries for the new destination.

For a further **real** interruption experiment, prepare a separate fresh run, interrupt connectivity during transfer, restore connectivity and restart the worker. Record exactly where failure occurred and check all three results. The code retries only when you invoke `work` again; it does not implement an unattended scheduler, automatic backoff or bandwidth throttling.

## Verification boundaries and failure handling

The spool uses SHA-256 to detect local byte corruption. Remote comparison checks StudyInstanceUID, SeriesInstanceUID, SOPInstanceUID, SOPClassUID, PatientID and decoded pixel arrays. It is **not** a full metadata, orientation or clinical-equivalence comparison. An HTTP success alone does not complete an item.

Failed items remain pending; the worker stops at the first error to avoid hammering a failing service. Network problems, permissions, validation warnings and unsupported compression may require different actions. Read the terminal error, correct the cause, then restart. There is one worker protected by a Linux advisory file lock. Do not put `state/` on a shared multi-host filesystem. Prefer a Linux filesystem for the project if Windows mount permissions or locking behave unexpectedly.

Only uncompressed small teaching objects are supported; the importer limits each input to 8 MiB. The queue is an instance-level lab, not a complete-study guarantee. It is not intended for concurrent importers, multi-worker use, arbitrary clinical transfer syntaxes, source deletion, identifier reconciliation or deletion/retention synchronisation. A verified item is not periodically re-audited. Azure deletion later is not automatically detected.

## Evidence to capture

1. Orthanc Explorer showing the imported study.
2. Initial `pending: 3` queue.
3. Injected interruption and unchanged pending count.
4. Actual Azure transfer/retrieval output and `verified: 3`.
5. Second worker invocation showing nothing pending.
6. Docker image digest, Python dependency versions, region and observed Azure cost.

The reported live outcomes are recorded in `docs/VALIDATION.md`; retain that separation between direct-Azure and Orthanc-bridge evidence. Do not record credentials or login codes.

## GitHub publication

Suggested destination: `ifeoluwaoladeji/azure-dicomweb-brats-africa`. The public repository has been created at https://github.com/ifeoluwaoladeji/azure-dicomweb-brats-africa . From a local copy of this source directory, use:

```bash
git init
git branch -M main
git add README.md bridge.py dicom_lab.py prepare_demo.py setup_orthanc.py compose.yaml requirements.txt test_bridge.py .gitignore docs
git diff --cached --stat
git diff --cached
git commit -m "Add Orthanc to Azure research transfer lab"
git remote add origin https://github.com/ifeoluwaoladeji/azure-dicomweb-brats-africa.git
git push -u origin main
```

Use your own GitHub authentication. Never paste a token into chat or a committed file. Add a source-code license you choose before inviting redistribution. Dataset rights remain separate from the code license. `.gitignore` excludes patient/research image volumes, DICOM objects, passwords, queue state and environments. Inspect any screenshots before explicitly adding them.

## Cleanup

`docker compose down` stops the local lab while preserving its named volume. Keep `state/` until results are captured. Removing the volume or queue destroys local experiment state; do it only after reviewing what is stored. Azure images and services remain until you remove the dedicated lab resources. Check Cost Management and clean up disposable resources after evidence is saved; local shutdown alone does not stop Azure storage charges.

## Dataset and technical sources

- Adewole et al. (2024), BraTS-Africa, TCIA: https://doi.org/10.7937/v8h6-8x67 . Cite the exact processed release used and label all transformations. This code does not distribute the source volumes. Access terms differ between processed and restricted source data.
- Orthanc REST API: https://orthanc.uclouvain.be/book/users/rest.html
- Orthanc Docker configuration: https://orthanc.uclouvain.be/book/users/docker.html
- Azure DICOM API v2 conformance: https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/dicom-services-conformance-statement-v2
- Azure DICOM overview: https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/overview

Technical documentation consulted 4 December 2026.
