# From BraTS-Africa MRI to Azure DICOMweb: What This Could Mean for a Hospital PACS

*Based on direct-to-Azure and Orthanc-to-Azure research experiments completed on 4 December 2026.*

A clinic may acquire a scan locally while relying on expertise at a referral hospital. The challenge is more than moving a file: an application must find the right examination, retrieve the correct images and establish that the transfer preserved what it was intended to preserve.

I explored a small part of that problem using Python, Azure Health Data Services and processed BraTS-Africa research MRI data. This article describes what I tested, how the workflow could fit into hospital imaging infrastructure and where the demonstration's limits are.

## The hospital use case

In a proposed hybrid setup, a local PACS could continue supporting local imaging work while a separate component transfers selected studies to another service. An authorised application at a referral site could then search for and retrieve those objects.

Potential applications include referral image exchange, access to previous examinations, an additional archive copy and approved research processing. Each needs more than a storage API. Remote reporting needs a diagnostic viewer and reporting workflow; longitudinal access needs patient matching; backup needs retention and tested restoration.

Microsoft describes image exchange, backup and research uses for its DICOM service: https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/overview . These are possible directions for an integrated system, not outcomes demonstrated by this three-image experiment.

## Start with the format distinction

My selected BraTS-Africa file was a processed FLAIR volume named `BraTS-SSA-00002-000-t2f.nii.gz`. It contained 240 x 240 x 155 voxels, with 1 mm spacing and RAS orientation in the inspected header.

NIfTI is not DICOM. I therefore extracted three axial display slices, at zero-based indices 62, 77 and 92, and created DICOM Secondary Capture objects. I used one foreground intensity window for the whole volume: its first and ninety-ninth percentiles were 350 and 10237. Values were clipped, scaled and rounded to unsigned 8-bit grayscale. The axial display was reoriented consistently.

These transformations matter. The resulting objects are derived research display captures, not scanner-original MR DICOM. They do not reconstruct missing acquisition metadata or preserve the original volume's full intensity precision and spatial information. A hospital workflow would normally transfer its original supported DICOM objects rather than repeat this demonstration conversion.

## The environment

I worked in VS Code connected to Ubuntu through WSL on a Windows laptop. My initial attempt mixed Windows and Linux activation commands; using a separate Linux virtual environment resolved that setup issue. A package download also timed out, which I addressed by retrying with a longer socket timeout.

In Azure I created a dedicated resource group, an Azure Health Data Services workspace and a DICOM service connected to a hierarchical-namespace storage account and private container. I used Microsoft-managed encryption keys and assigned my account the DICOM Data Owner role on the lab service.

Azure CLI sign-in supplied the identity used by the Python client. I did not put access tokens or passwords into the tutorial source. The exact preparation and commands belong in the repository README, alongside dependencies and cleanup instructions.

## Store, search and retrieve

The workflow used three DICOMweb operations:

| Operation | What I asked the service to do |
| --- | --- |
| STOW-RS | Store the three DICOM instances |
| QIDO-RS | Find the study by its StudyInstanceUID |
| WADO-RS | Return each instance using its study, series and instance identifiers |

Upload verification checked the store response rather than assuming that every HTTP success represented complete storage. Search then confirmed that the generated study could be found. Finally, the script retrieved each instance and compared selected identifiers and its decoded pixel array against the local derived object.

## What the results show

All three derived instances were stored without reported warnings. The study search succeeded. Retrieval comparisons passed for `flair_slice_062.dcm`, `flair_slice_077.dcm` and `flair_slice_092.dcm`.

[Insert the slice 077 comparison screenshot here. Caption: Local derived BraTS-Africa display capture on the left; PNG generated from the Azure-retrieved DICOM instance on the right.]

[Insert the MRI verification JSON screenshot here.]

The comparison establishes equality of decoded pixels and the checked identifiers for those derived objects. It does not establish whole-file byte identity, every metadata field's equality, preservation of the original NIfTI volume, clinical image quality or diagnostic suitability.

## Connecting a test Orthanc PACS

Azure's DICOM service exposes DICOMweb rather than traditional DIMSE. A local PACS or gateway is therefore a useful integration point when connecting systems using different interfaces. Reference: https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/dicom-services-faqs .

The next code package introduces a separate test Orthanc instance, a local file spool and a SQLite transfer queue. It imports explicitly selected research objects, reads them back from Orthanc, and only marks a queue item verified after checking the remote object. Existing matching objects can be reconciled before another upload.

I then ran the bridge against Orthanc 1.13.1 and my Azure service. Three fresh research instances were imported into Orthanc and queued. A controlled failure injected before any Azure request left all three pending. After I invoked the worker normally, all three were uploaded, retrieved and verified. The queue reported `verified: 3`, and the next invocation found no pending work.

This demonstrates retention of pending work and a manually resumed transfer. It does not test a physical network interruption during upload or automatic background retries. A clinic would need those behaviours validated under its actual connectivity conditions.

## Why I find this useful

The practical lesson is to make verification part of the workflow. A transfer mechanism should distinguish pending work, successful storage and verified retrieval. That distinction is particularly useful when thinking about intermittent connectivity or delayed transfers between sites.

For a clinic, this is a foundation to investigate rather than a ready-made clinical deployment. Patient identity, authorised access, governance, diagnostic viewing, reporting, operational monitoring and recovery would all need explicit design and validation.

## Reproduce and acknowledge

Code repository: https://github.com/ifeoluwaoladeji/azure-dicomweb-brats-africa (verify the code has been pushed before publishing this article).

The MRI source is BraTS-Africa, Adewole et al. (2024), The Cancer Imaging Archive, DOI https://doi.org/10.7937/v8h6-8x67 . Consult the exact release's access and licence terms. The images shown here were transformed into grayscale axial display captures and derived DICOM Secondary Capture objects. Source research volumes are not included with the code.

Before publication: insert the screenshots at the indicated locations and verify the public code is available. The MRI input preparation currently depends on the earlier tutorial derivatives; a standalone synthetic route is also documented. Measured Azure costs have not yet been recorded. Do not describe the research demonstration as clinical deployment.
