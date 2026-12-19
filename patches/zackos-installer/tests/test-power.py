from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import datetime
import io
import json
import runpy
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

power = runpy.run_path(str(Path(__file__).resolve().parents[1] / "power/zackos-power"))
command = power["command"]
submit = power["PowerServer"].request_power


class ShutdownTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.pending = Path(folder.name) / "pending.json"
        self.control = Path(folder.name) / "control"
        state = patch.dict(submit.__globals__, STATE=Path(folder.name), PENDING=self.pending, SOCKET=self.control)
        state.start()
        self.addCleanup(state.stop)
        self.server = power["PowerServer"](str(self.control), power["Request"])
        self.addCleanup(self.server.server_close)
        self.server.pending = None

    def status(self, tty):
        output = io.StringIO()
        output.isatty = lambda: tty
        with ThreadPoolExecutor(max_workers=1) as pool:
            self.server.timeout = 2
            request = pool.submit(self.server.handle_request)
            with patch.object(sys, "argv", ["zackos-power", "status"]), redirect_stdout(output):
                power["main"]()
            request.result()
        return output.getvalue().strip()

    def test_status_over_local_socket(self):
        self.assertEqual(self.status(True), "No shutdown scheduled.")
        self.assertEqual(json.loads(self.status(False)), {"action": "none"})
        when = datetime(2031, 5, 6, 7, 8, 9)
        request = {"action": "reboot", "at": int(when.timestamp())}
        submit(self.server, 0, request)
        self.assertIn("Reboot scheduled for 2031-05-06 07:08:09 ", self.status(True))
        self.assertEqual(json.loads(self.status(False)), request)

    def test_unavailable_service(self):
        self.control.unlink()
        with patch.object(sys, "argv", ["zackos-power", "status"]):
            with self.assertRaisesRegex(ValueError, "power service is unavailable"):
                power["main"]()

    @patch("subprocess.Popen")
    def test_dispatch_only_when_due(self, launch):
        self.assertIsNone(self.server.check_schedule("runit"))
        with patch("time.time", return_value=1000):
            submit(self.server, 0, {"action": "reboot", "at": 1002})
            self.assertEqual(self.server.check_schedule("runit"), 2)
            launch.assert_not_called()
        launch.return_value.poll.side_effect = [None, 0]
        with patch("time.time", return_value=1002):
            self.assertEqual(self.server.check_schedule("runit"), 1)
            self.assertIsNone(self.server.check_schedule("runit"))
        self.assertEqual(launch.call_count, 1)
        self.assertEqual(launch.call_args.args[0], ["/usr/local/bin/runit-init", "6"])
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.status(True), "Shutdown in progress.")
        with self.assertRaisesRegex(ValueError, "already in progress"):
            submit(self.server, 0, {"action": "cancel"})

    @patch("subprocess.Popen")
    def test_failed_dispatch_allows_retry(self, launch):
        submit(self.server, 0, {"action": "poweroff"})
        launch.side_effect = FileNotFoundError("missing helper")
        self.assertIsNone(self.server.check_schedule("sysvinit"))
        self.assertFalse(self.pending.exists())
        with self.assertRaisesRegex(ValueError, "missing helper"):
            self.status(True)
        submit(self.server, 0, {"action": "poweroff"})
        launch.side_effect = None
        launch.return_value.poll.return_value = 1
        self.assertIsNone(self.server.check_schedule("sysvinit"))
        self.assertEqual(launch.call_args.args[0], ["/sbin/shutdown", "-h", "now"])
        with self.assertRaisesRegex(ValueError, "exit code 1"):
            self.status(True)
        submit(self.server, 0, {"action": "reboot", "at": 1234567890})
        self.assertEqual(json.loads(self.status(False))["action"], "reboot")

    def test_scheduling_and_cancel(self):
        request = command("shutdown", ["-r", "+5"])
        self.assertEqual(request["action"], "reboot")
        self.assertAlmostEqual(request["at"], time.time() + 300, delta=2)
        submit(self.server, 0, request)
        self.assertTrue(self.pending.exists())
        self.assertEqual(submit(self.server, 0, {"action": "status"}), request)
        for _ in range(2):
            submit(self.server, 0, command("shutdown", ["-c"]))
            self.assertFalse(self.pending.exists())
            self.assertIsNone(self.server.pending)

    def test_desktop_user(self):
        for flags in (["-r", "+1"], ["-c"]):
            with self.assertRaises(ValueError):
                submit(self.server, 1001, command("shutdown", flags))
        request = command("shutdown", ["-h", "now"])
        self.assertIsNone(request["at"])
        self.assertEqual(submit(self.server, 1001, request)["action"], "poweroff")

    def test_invalid_requests(self):
        for request in ({"action": "no"}, {"action": "reboot", "at": True}):
            with self.assertRaises(ValueError):
                submit(self.server, 0, request)
        with self.assertRaises(ValueError):
            command("shutdown", ["-P", "25:10"])
        self.assertEqual(command("shutdown", ["-P", "23:55"])["action"], "poweroff")


if __name__ == "__main__":
    unittest.main()
