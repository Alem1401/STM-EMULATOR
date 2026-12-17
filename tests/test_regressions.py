import http.client
import subprocess
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import emu
from gui.server import H
from sim.build import validate_source_files


class LocalApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.port = cls.server.server_address[1]
        cls.origin = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def request(self, method, path, body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body, headers)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def test_post_requires_local_origin_and_json(self):
        for origin in (None, "null", "https://example.invalid"):
            with self.subTest(origin=origin):
                headers = {"Content-Type": "application/json"}
                if origin is not None:
                    headers["Origin"] = origin
                self.assertEqual(self.request("POST", "/api/analyze", "{}", **headers)[0], 403)
        headers = {"Origin": self.origin, "Content-Type": "text/plain"}
        self.assertEqual(self.request("POST", "/api/analyze", "{}", **headers)[0], 415)
        headers["Content-Type"] = "application/json"
        self.assertEqual(self.request("POST", "/api/analyze", "{}", **headers)[0], 200)

    def test_host_must_be_loopback(self):
        status, _ = self.request("GET", "/api/examples", Host=f"example.invalid:{self.port}")
        self.assertEqual(status, 403)

    def test_examples_and_tutorial(self):
        status, listing = self.request("GET", "/api/examples")
        self.assertEqual(status, 200)
        self.assertIn(b"ex07_rtos_two_tasks.c", listing)
        self.assertNotIn(b"your_original_main.c", listing)
        self.assertNotIn(b"rtos_timer_two_tasks.c", listing)
        self.assertEqual(self.request("GET", "/api/example?name=your_original_main.c")[0], 404)
        self.assertEqual(self.request("GET", "/api/example?name=tutorial%2Ft2_timer_notify.c")[0], 200)

    def test_filenames_must_be_portable_and_unique(self):
        validate_source_files({"main.c": "", "my config.h": ""})
        for files in ({"chapter/main.c": ""}, {"drive:main.c": ""}, {"AUX.c": ""},
                      {"main.c ": ""}, {"main.c": "", "MAIN.C": ""}):
            with self.subTest(files=files), self.assertRaises(ValueError):
                validate_source_files(files)


class RenodeResultTests(unittest.TestCase):
    @patch("emu.find_tool", return_value="renode")
    @patch("emu.subprocess.run")
    def test_crashes_and_partial_reports_are_errors(self, run, _find_tool):
        output = "HOOKS_OK\nFINALPC 134217728\nRUN_COMPLETE\n"
        run.return_value = subprocess.CompletedProcess([], 0, output, "")
        args = ("blackpill", "test.elf", 1, {}, False, None)
        self.assertEqual(emu.run_renode(*args), output)
        for exit_code, stdout in ((-1, output), (0, "HOOKS_OK\nFINALPC 134217728\n")):
            with self.subTest(exit_code=exit_code), self.assertRaises(emu.RenodeError):
                run.return_value = subprocess.CompletedProcess([], exit_code, stdout, "")
                emu.run_renode(*args)
