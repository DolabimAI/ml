"""Ortak-1: çalışan servise hızlı kontrol komutu (`python -m recommendation.smoke`).

Asıl test gerçek HTTP ile yapılır: servis bir iş parçacığında uvicorn ile açılır. Açılışta
görüntü modelleri yüklenmesin diye `lifespan="off"`; uçlar yine aynı uygulamadan gelir.
"""

import contextlib
import io
import socket
import threading
import time
import unittest

import uvicorn

from recommendation import smoke
from service.main import create_app


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run_main(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = smoke.main(list(argv))
    return code, out.getvalue()


class LiveServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        config = uvicorn.Config(create_app(), host="127.0.0.1", port=cls.port, lifespan="off", log_level="error")
        cls.server = uvicorn.Server(config)
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        deadline = time.monotonic() + 10
        while not cls.server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("Test sunucusu açılmadı")
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(timeout=10)

    def test_all_checks_pass_against_running_service(self):
        code, output = run_main("--url", f"http://127.0.0.1:{self.port}")
        self.assertEqual(code, 0, output)
        for path in ("/health", "/recommend", "/swap"):
            self.assertIn(path, output)
        self.assertIn(f"{len(smoke.CHECKS)}/{len(smoke.CHECKS)} kontrol geçti", output)
        self.assertNotIn("HATA", output)

    def test_trailing_slash_in_url_is_accepted(self):
        code, output = run_main("--url", f"http://127.0.0.1:{self.port}/")
        self.assertEqual(code, 0, output)


class FailureTests(unittest.TestCase):
    def test_unreachable_service_exits_with_2_and_says_so(self):
        code, output = run_main("--url", f"http://127.0.0.1:{free_port()}", "--timeout", "2")
        self.assertEqual(code, 2)
        self.assertIn("bağlanılamadı", output)

    def test_wrong_answer_is_reported_and_exits_with_1(self):
        def send(base_url, method, path, body, timeout):
            if path == "/health":
                return 200, {"status": "ok", "modules": ["vision"], "codes": {"subtypes": 35, "colors": 13, "tones": 3}}, 1.0
            return 500, {"code": "internal_error", "message": "Beklenmeyen bir hata oluştu."}, 1.0

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = smoke.main(["--url", "http://x"], send=send)
        output = out.getvalue()
        self.assertEqual(code, 1)
        self.assertIn("HATA", output)
        self.assertIn("recommendation", output)  # /health'te öneri modülü yok
        self.assertIn("500", output)


class CheckTests(unittest.TestCase):
    def test_recommend_check_rejects_missing_fields(self):
        check = next(c for c in smoke.CHECKS if c.name == "recommend")
        self.assertIsNotNone(check.verify(200, {"status": "ok"}))

    def test_swap_check_accepts_no_alternative(self):
        check = next(c for c in smoke.CHECKS if c.name == "swap")
        self.assertIsNone(check.verify(200, {"status": "no_alternative"}))

    def test_swap_check_rejects_excluded_or_current_item(self):
        check = next(c for c in smoke.CHECKS if c.name == "swap")
        self.assertIsNotNone(check.verify(200, {"status": "ok", "newItemId": 1}))  # şu anki üst
        self.assertIsNotNone(check.verify(200, {"status": "ok", "newItemId": 5}))  # excludedItemIds


if __name__ == "__main__":
    unittest.main()
