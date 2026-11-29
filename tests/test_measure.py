import tempfile
import unittest
from pathlib import Path

import httpx

from vision import measure


class MeasureTest(unittest.TestCase):
    def test_summarize(self):
        s = measure.summarize([4.0, 1.0, 2.0])
        self.assertEqual((s["istek_sayisi"], s["ilk_sn"], s["medyan_sn"], s["en_uzun_sn"]), (3, 4.0, 2.0, 4.0))

    def test_run_posts_multipart_and_builds_row(self):
        seen = []

        def handler(request: httpx.Request):
            seen.append((request.url.path, request.headers["content-type"]))
            return httpx.Response(200, json={})

        with tempfile.TemporaryDirectory() as tmp:
            photo = Path(tmp) / "a.jpg"
            photo.write_bytes(b"x")
            r = measure.run("http://x", photo, None, 3, "u", client=httpx.Client(transport=httpx.MockTransport(handler)))
        self.assertEqual(len(seen), 3)
        self.assertEqual(seen[0][0], "/analyze")
        self.assertTrue(seen[0][1].startswith("multipart/form-data"))
        self.assertIsNone(r["bosta_mb"])
        self.assertIn("| - | - |", measure.table_row(r))

    def test_failed_request_exits(self):
        client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(500, json={})))
        with tempfile.TemporaryDirectory() as tmp:
            photo = Path(tmp) / "a.jpg"
            photo.write_bytes(b"x")
            with self.assertRaises(SystemExit):
                measure.run("http://x", photo, None, 1, "u", client=client)


if __name__ == "__main__":
    unittest.main()
