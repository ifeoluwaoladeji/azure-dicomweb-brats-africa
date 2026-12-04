# LinkedIn draft: completed Orthanc-to-Azure research demonstration

An MRI scan is only useful to a remote specialist if they can access the right images when needed.

Consider a clinic that performs imaging locally but relies on specialists at a referral hospital. What would it take to connect its imaging infrastructure to applications beyond the clinic?

I explored a small part of that question using Python, Azure Health Data Services and BraTS-Africa research MRI data.

Starting with one processed FLAIR volume, I extracted three axial display slices and converted them into derived DICOM Secondary Capture objects.

I then:

- Uploaded them using STOW-RS.
- Found their study using QIDO-RS.
- Retrieved each instance using WADO-RS.
- Checked that selected identifiers and decoded pixels matched the local derived originals.

All three instances passed verification.

These are building blocks for systems that could support image exchange between sites, access to previous studies, additional archive copies and approved research processing. Diagnostic viewers, patient matching, reporting, access controls and tested recovery would still be needed for a hospital service.

The screenshots show derived research display images, not scanner-original MR DICOM. Intensity scaling occurred before conversion; the exact pixel checks concern those derived objects.

I also connected a test Orthanc PACS to Azure through a persistent transfer queue. An injected failure left all three selected instances pending. After I restarted the worker normally, all three were uploaded and verified. Running it again found no pending work.

This was a controlled pre-transfer failure and manual restart; a real mid-upload network interruption and automatic retries remain future tests.

Code: https://github.com/ifeoluwaoladeji/azure-dicomweb-brats-africa

Dataset: BraTS-Africa, Adewole et al. (2024), TCIA.
https://doi.org/10.7937/v8h6-8x67

#Azure #DICOM #PACS #MedicalImaging #Python

---

Publication notes: attach the slice 077 comparison screenshot, optionally followed by the MRI verification JSON screenshot. Add the actual Medium and GitHub URLs when available. Remove these notes before posting. The live Orthanc results now have separate terminal evidence. Verify the repository contains the code before posting its link.
