import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import pydicom

import bridge
import dicom_lab


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.state = root / "state"
        self.patchers = [patch.object(bridge, "STATE", self.state),
                         patch.object(dicom_lab, "DATA", root / "data")]
        for p in self.patchers:
            p.start()
        dicom_lab.generate()
        self.raw = (root / "data" / "circle.dcm").read_bytes()
        self.ds = pydicom.dcmread(io.BytesIO(self.raw))
        self.client = MagicMock()
        self.client.base = "https://test.dicom.azurehealthcareapis.com/v2"
        connection = bridge.db()
        path = self.state / "sample.dcm"
        path.write_bytes(self.raw)
        connection.execute("""INSERT INTO queue
            (destination,study,series,instance,path,sha256) VALUES (?,?,?,?,?,?)""",
            (self.client.base, str(self.ds.StudyInstanceUID), str(self.ds.SeriesInstanceUID),
             str(self.ds.SOPInstanceUID), str(path), bridge.digest(self.raw)))
        connection.commit()
        self.item = dict(connection.execute("SELECT * FROM queue").fetchone())
        connection.close()

    def tearDown(self):
        for p in reversed(self.patchers):
            p.stop()
        self.tmp.cleanup()

    def test_already_present_is_verified_without_upload(self):
        with patch.object(bridge, "fetch_existing", return_value=self.ds):
            self.assertEqual(bridge.transfer(self.client, self.item), "already-present-and-verified")
        self.client.request.assert_not_called()

    def test_absent_instance_is_uploaded_then_verified(self):
        response = self.client.request.return_value
        response.status_code = 200
        response.json.return_value = {"00081199": {"Value": [
            {"00081155": {"Value": [self.item["instance"]]}}]}}
        with patch.object(bridge, "fetch_existing", side_effect=[None, self.ds]):
            self.assertEqual(bridge.transfer(self.client, self.item), "uploaded-and-verified")
        self.client.request.assert_called_once()

    def test_spool_corruption_stops_before_network(self):
        Path(self.item["path"]).write_bytes(b"corruption")
        with patch.object(bridge, "fetch_existing") as fetch:
            with self.assertRaisesRegex(RuntimeError, "checksum"):
                bridge.transfer(self.client, self.item)
            fetch.assert_not_called()

    def test_same_uid_different_pixels_is_not_overwritten(self):
        wrong = pydicom.dcmread(io.BytesIO(self.raw))
        wrong.PixelData = b"\1" * len(wrong.PixelData)
        with patch.object(bridge, "fetch_existing", return_value=wrong):
            with self.assertRaisesRegex(RuntimeError, "pixels"):
                bridge.transfer(self.client, self.item)
        self.client.request.assert_not_called()

    def test_outage_keeps_pending_then_restart_completes(self):
        with patch.object(bridge, "AzureDICOM", return_value=self.client):
            self.assertEqual(bridge.work(fault=True), 1)
        connection = bridge.db()
        row = connection.execute("SELECT * FROM queue").fetchone()
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["attempts"], 1)
        connection.close()
        # A separate invocation/connection resumes from durable state.
        with patch.object(bridge, "AzureDICOM", return_value=self.client), \
                patch.object(bridge, "fetch_existing", return_value=self.ds):
            self.assertEqual(bridge.work(), 0)
        connection = bridge.db()
        row = connection.execute("SELECT * FROM queue").fetchone()
        self.assertEqual(row["status"], "verified")
        self.assertEqual(row["attempts"], 2)
        self.assertIsNone(row["last_error"])
        connection.close()

    def test_unauthorised_retrieval_is_not_absence(self):
        self.client.session.get.return_value.status_code = 403
        with self.assertRaisesRegex(RuntimeError, "403"):
            bridge.fetch_existing(self.client, self.item)
        self.client.request.assert_not_called()

    def test_other_destination_is_not_processed(self):
        self.client.base = "https://other.dicom.azurehealthcareapis.com/v2"
        with patch.object(bridge, "AzureDICOM", return_value=self.client), \
                patch.object(bridge, "transfer") as transfer:
            self.assertEqual(bridge.work(), 0)
        transfer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
