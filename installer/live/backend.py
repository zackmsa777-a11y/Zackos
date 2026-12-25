"""Local, live-only installation service. GTK runs as the unprivileged live user."""
from collections import deque
import json
import os
from pathlib import Path
import pwd
import re
import socket
import socketserver
import struct
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import accounts
import core
from providers.profile import InstallerProfile
from providers.registry import validate_profile

SOCKET = "/run/zackos-install.sock"
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
MAX_REPLY = 130000  # One complete JSON line must fit in live/gui.py's readline().


def validate(job):
    disk = next((d for d in core.disk_inventory() if d["path"] == job.get("disk")), None)
    if not disk or job.get("erase") is not True or disk["identity"] != job.get("identity"):
        raise ValueError("Select the destination again and confirm that it can be erased.")
    libc = job.get("libc", "glibc")
    profile = InstallerProfile(libc=libc, desktop=job.get("desktop"), init=job.get("init"),
                               package_manager="none" if libc == "musl" else "nix")
    errors = validate_profile(profile, require_implemented=True)
    if errors:
        raise ValueError("Choose an available C library, desktop and init system.")
    accounts.check_hostname(job["hostname"])
    accounts.check_username(job["username"], core.MEDIA_BASE)
    accounts.check_password(job["root_password"], libc)
    accounts.check_password(job["user_password"], libc)
    return profile


def worker():
    os.umask(0o022)
    job = json.load(sys.stdin)
    try:
        profile = validate(job)
        def progress(step, message):
            print("@@stage " + json.dumps([step, message]), flush=True)
        core.full_install(disk=job["disk"], identity=job["identity"], hostname=job["hostname"],
                          username=job["username"], user_password=job["user_password"],
                          root_password=job["root_password"], progress=progress,
                          profile=profile)
    except Exception as error:
        print("@@error " + str(error), flush=True)
        return 1
    return 0


def parse_stage(line):
    # The worker and its children share stdout. A line we can't parse as
    # progress belongs in the log.
    if line.startswith("@@stage "):
        try:
            stage = json.loads(line[8:])
        except (ValueError, RecursionError):
            return None
        if (isinstance(stage, list) and len(stage) == 2 and type(stage[0]) is int
                and 0 <= stage[0] <= 5 and isinstance(stage[1], str)):
            return stage
    return None


def encode_reply(result):
    # A short log can get big once JSON escapes it. Trim the oldest lines
    # from this reply and leave the saved log alone.
    payload = json.dumps(result)
    while len(payload) >= MAX_REPLY and result.get("log"):
        log = result["log"]
        result = {**result, "log": log[(len(log) + 1) // 2:]}
        payload = json.dumps(result)
    if len(payload) >= MAX_REPLY:
        payload = json.dumps({"error": "The installation service response is too large."})
    return (payload + "\n").encode()


class Installer:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"phase": "ready", "step": 0, "message": ""}
        self.log = deque(maxlen=32)
        self._started_at = None

    def _elapsed_seconds(self):
        if self._started_at is None:
            return 0
        return int(time.monotonic() - self._started_at)

    def snapshot(self):
        with self.lock:
            status = {**self.state, "log": list(self.log)}
            if status["phase"] == "working":
                status["elapsed_seconds"] = self._elapsed_seconds()
            return status

    def run(self, job):
        error = "Installation stopped. Check the installation details before trying again."
        try:
            with subprocess.Popen([sys.executable, "-u", __file__, "--worker"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                  errors="replace") as process:
                json.dump(job, process.stdin)
                process.stdin.close()
                job.clear()
                for raw in process.stdout:
                    line = ANSI.sub("", raw.strip())
                    stage = parse_stage(line)
                    with self.lock:
                        if stage is not None:
                            self.state.update(step=stage[0], message=stage[1][:1200])
                        elif line.startswith("@@error "):
                            error = line[8:][:1200]
                        elif line:
                            self.log.append(line[-1200:])
                success = process.wait() == 0
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            success, error = False, str(exc)
        with self.lock:
            self.state.update(phase="done" if success else "failed",
                              message="Installation complete" if success else error,
                              elapsed_seconds=self._elapsed_seconds())
            self._started_at = None

    def handle(self, command):
        action = command.get("action")
        if action == "disks":
            return {"disks": core.disk_inventory()}
        if action == "status":
            return self.snapshot()
        if action == "install":
            validate(command)
            with self.lock:
                if self.state["phase"] in ("working", "done"):
                    raise ValueError("An installation has already started.")
                state = {"phase": "working", "step": 0, "message": "Checking the destination",
                         "disk": command["disk"], "username": command["username"]}
                # If start() fails, the user can still retry. Hold the lock until the
                # new state is in place or we can lose the worker's first update.
                started_at = time.monotonic()
                try:
                    threading.Thread(target=self.run, args=(command,), daemon=True).start()
                except RuntimeError as exc:
                    raise ValueError("Could not start the installer. Try again.") from exc
                self.log.clear()
                self._started_at = started_at
                self.state = state
            return {"started": True}
        if action == "reboot" and self.snapshot()["phase"] == "done":
            subprocess.Popen(["/sbin/shutdown", "-r", "now"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"restarting": True}
        raise ValueError("This action is unavailable.")


class Request(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(4)
        _, uid, _ = struct.unpack("3i", self.connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid not in (0, self.server.live_uid):
            return
        try:
            message = self.rfile.readline(16385)
            if len(message) > 16384:
                raise ValueError("The request is too large.")
            result = self.server.installer.handle(json.loads(message))
        except (KeyError, TypeError, AttributeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            result = {"error": str(exc)}
        self.wfile.write(encode_reply(result))


def serve():
    if "zackos.desktop=1" not in Path("/proc/cmdline").read_text().split() or not core.MEDIA_BASE.is_mount():
        raise SystemExit("The graphical installer is available on ZackOS live media")
    user = pwd.getpwnam("live")
    if user.pw_uid < 1000 or user.pw_uid == 65534:
        raise SystemExit("Invalid live desktop account")
    os.umask(0o177)
    Path(SOCKET).unlink(missing_ok=True)
    with socketserver.UnixStreamServer(SOCKET, Request) as server:
        server.live_uid = user.pw_uid
        server.installer = Installer()
        os.chown(SOCKET, user.pw_uid, user.pw_gid)
        os.chmod(SOCKET, 0o600)
        server.serve_forever()


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        sys.exit(worker())
    serve()
