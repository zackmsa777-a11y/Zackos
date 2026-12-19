"""Exercise the GTK installation service without a live image or worker process."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from live import backend


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.installer = backend.Installer()
        self.job = {"action": "install", "disk": "/dev/test", "username": "tester"}

    def start_job(self):
        with patch.object(backend, "validate"), patch.object(backend.threading, "Thread"):
            self.assertEqual(self.installer.handle(self.job.copy()), {"started": True})

    def run_worker(self, lines, code=0):
        self.start_job()
        with patch.object(backend.subprocess, "Popen") as popen:
            process = popen.return_value.__enter__.return_value
            process.stdin = io.StringIO()
            process.stdout = iter(lines)
            process.wait.return_value = code
            self.installer.run({})
            process.wait.assert_called_once()
        return self.installer.handle({"action": "status"})

    @patch.object(backend.time, "monotonic")
    def test_elapsed_seconds_follow_worker_and_freeze_on_success(self, clock):
        self.assertNotIn("elapsed_seconds", self.installer.snapshot())
        clock.return_value = 0.0

        def output():
            self.assertEqual(self.installer.snapshot()["elapsed_seconds"], 0)
            clock.return_value = 3.9
            yield '@@stage [2, "Installing packages"]'
            elapsed = self.installer.handle({"action": "status"})["elapsed_seconds"]
            self.assertIs(type(elapsed), int)
            self.assertEqual(elapsed, 3)
            clock.return_value = 62.5

        status = self.run_worker(output())
        self.assertEqual(status["phase"], "done")
        self.assertEqual(status["elapsed_seconds"], 62)
        clock.return_value = 100.0
        self.assertEqual(self.installer.snapshot()["elapsed_seconds"], 62)

    @patch.object(backend.time, "monotonic")
    def test_failed_job_keeps_elapsed_seconds_until_retry_starts(self, clock):
        clock.return_value = 100.8

        def output():
            clock.return_value = 110.2
            yield "@@error Could not copy files"

        status = self.run_worker(output(), code=1)
        self.assertEqual(status["phase"], "failed")
        self.assertEqual(status["elapsed_seconds"], 9)
        clock.return_value = 200.0
        with patch.object(backend, "validate"), patch.object(backend.threading, "Thread") as thread:
            thread.return_value.start.side_effect = RuntimeError("no threads available")
            with self.assertRaisesRegex(ValueError, "Could not start"):
                self.installer.handle(self.job)
        self.assertEqual(self.installer.snapshot(), status)
        self.start_job()
        self.assertEqual(self.installer.snapshot()["elapsed_seconds"], 0)
        clock.return_value = 201.5
        self.assertEqual(self.installer.snapshot()["elapsed_seconds"], 1)

    def test_mixed_output_cannot_interrupt_progress(self):
        noise = ["@@stage broken", "@@stage null", '@@stage [true, "bad"]',
                 '@@stage ["bad", "step"]', '@@stage [99, "unknown"]', "@@stage [1, null]"]
        status = self.run_worker(['@@stage [2, "Installing packages"]', *noise, "\033[32mOK\033[0m"])
        self.assertEqual(status["phase"], "done")
        self.assertEqual(status["step"], 2)
        self.assertEqual(status["log"], [*noise, "OK"])

    def test_long_worker_error_keeps_the_diagnosis(self):
        message = "Could not copy the base image. " + "x" * 1400
        status = self.run_worker(["checking media", "@@error " + message], code=1)
        self.assertEqual(status["phase"], "failed")
        self.assertEqual(status["message"], message[:1200])
        self.assertEqual(status["log"], ["checking media"])

    def test_worker_launch_error_ends_polling(self):
        self.start_job()
        with patch.object(backend.subprocess, "Popen", side_effect=backend.subprocess.SubprocessError("no worker")):
            self.installer.run({})
        state = self.installer.handle({"action": "status"})
        self.assertEqual(state["phase"], "failed")
        self.assertEqual(state["message"], "no worker")

    def test_large_unicode_log_fits_one_gtk_read(self):
        lines = [str(i) + "🖥" * 1190 for i in range(40)]
        status = self.run_worker(lines)
        stream = io.BytesIO(backend.encode_reply(status))
        reply = stream.readline(130000)
        self.assertTrue(reply.endswith(b"\n"))
        self.assertFalse(stream.read())
        state = json.loads(reply)
        self.assertEqual(state["phase"], "done")
        self.assertTrue(state["log"])
        self.assertEqual(state["log"], lines[-len(state["log"]):])
        self.assertEqual(status["log"], lines[-32:])

    @patch.object(backend, "validate")
    @patch.object(backend.threading, "Thread")
    def test_failed_worker_start_allows_retry(self, thread, validate):
        thread.return_value.start.side_effect = [RuntimeError("no threads available"), None]
        with self.assertRaisesRegex(ValueError, "Could not start"):
            self.installer.handle(self.job)
        self.assertEqual(self.installer.snapshot()["phase"], "ready")
        self.assertEqual(self.installer.handle(self.job), {"started": True})
        self.assertEqual(self.installer.snapshot()["phase"], "working")
        with self.assertRaisesRegex(ValueError, "already started"):
            self.installer.handle(self.job)
        self.assertEqual(thread.return_value.start.call_count, 2)


if __name__ == "__main__":
    unittest.main()
