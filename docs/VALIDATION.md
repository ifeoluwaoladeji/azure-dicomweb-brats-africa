# Validation record

Prepared 4 December 2026.

## Completed earlier by the user

Direct Python -> Azure DICOMweb experiment using three BraTS-Africa-derived FLAIR Secondary Capture objects. User-provided terminal output and screenshots show STOW success, QIDO finding the study, and matching checked identifiers and decoded pixels after WADO retrieval for axial indices 62, 77 and 92. Original volume: 240 x 240 x 155, RAS orientation, 1 mm voxel spacing; derived display range 350 to 10237, scaled to 8-bit.

This evidence does not include Orthanc integration.

## Automated bridge checks completed here

Seven offline unit tests passed on Python 3.12.16/Linux:

1. Absent remote instance uploaded then verified (mock HTTP).
2. Existing matching instance verified without upload.
3. Spool checksum corruption stops before network.
4. Different pixels under an existing UID stop without overwrite.
5. Injected outage retains pending entry; a fresh queue connection resumes and completes.
6. HTTP 403 is an error, not absence.
7. A different configured destination does not process the old destination queue.

No live Docker/Orthanc/Azure bridge execution occurred in this workspace. Tests use mocked remote responses and temporary local queues. Docker is unavailable here. Dependency versions are recorded in requirements.txt.

## User live test completed 4 December 2026

| Check | Actual outcome |
| --- | --- |
| Orthanc version and image | 1.13.1; jodogne/orthanc:1.13.1; digest not captured |
| Three fresh derived research instances imported into local Orthanc | Passed in user-provided terminal output |
| Queue initially pending: 3 | Passed in user-provided terminal output |
| Controlled injected outage leaves all entries pending | Passed in user-provided terminal output |
| Azure uploads and readback comparisons pass | Passed in user-provided terminal output |
| Final queue verified: 3 | Passed in user-provided terminal output |
| Second worker run finds no pending work | Passed in user-provided terminal output |
| Actual network interruption/restart | Not performed |
| Region, costs and cleanup | East US configured; measured costs and final cleanup not recorded |

Do not claim automatic failover, diagnostic safety, complete-study transfer or proven real-network recovery from this experiment.

Reported live terminal output:

```text
Orthanc: Azure Research Lab Version: 1.13.1
pending: 3
Transfer stopped: RuntimeError: Simulated network outage; no Azure request made
Item remains pending; resolve the error and run work again.
pending: 3
uploaded-and-verified: 1.2.826.0.1.3680043.8.498.10292474176486442232387980845454251242
uploaded-and-verified: 1.2.826.0.1.3680043.8.498.59249904607635531905889968288676652738
uploaded-and-verified: 1.2.826.0.1.3680043.8.498.64392284020758553543396298588903930433
verified: 3
No pending items for this Azure destination.
```

The provided Orthanc Explorer screenshot shows one research study, one series and three instances. The failure flag injects a failure before an Azure request. Recovery was initiated manually; automatic background retries and a real disconnection mid-upload have not been tested.
