"""Check the shipped Zsh defaults in a temporary home with a real pseudo-terminal."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import termios
import unittest


ZSH = shutil.which("zsh")
TERMINAL = Path(__file__).resolve().parents[1] / "desktop/terminal"


@unittest.skipUnless(ZSH and hasattr(termios, "tcsetwinsize"), "requires Zsh and Python 3.11+")
class TerminalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        shutil.copyfile(TERMINAL / "zshrc", self.home / ".zshrc")
        # Host and vendor completions can prompt for input during compinit.
        # Keep the stock Zsh functions and their normal permission checks.
        (self.home / ".zshenv").write_text('fpath=(${fpath:#*/(site-functions|vendor-*)})\n')
        fetch = self.home / "fastfetch"
        fetch.write_text('#!/bin/sh\necho "fetch $*" >> "$HOME/calls"\n')
        fetch.chmod(0o700)
        (self.home / "probe").write_text('false\nprint -P -- "$PROMPT" > "$HOME/prompt"\n')

    def launch(self, cols=80, rows=24, command=False, **env):
        calls = self.home / "calls"
        calls.write_text("")
        master, slave = os.openpty()
        try:
            termios.tcsetwinsize(slave, (rows, cols))
            args = ["-dic", "true"] if command else ["-di", str(self.home / "probe")]
            subprocess.run(
                [ZSH, *args], cwd=TERMINAL, stdin=slave, stdout=slave, timeout=10, check=True,
                env={"HOME": str(self.home), "PATH": f"{self.home}:{os.environ['PATH']}",
                     "LANG": "C.UTF-8", "TERM": "xterm-256color", **env},
            )
        finally:
            os.close(slave)
            os.close(master)
        return calls.read_text().strip()

    def test_graphical_shells_start_with_only_a_prompt(self):
        self.assertEqual(self.launch(KITTY_WINDOW_ID="1"), "")
        prompt = re.sub(r"\x1b\[[0-9;]*m", "", (self.home / "prompt").read_text()).strip()
        self.assertRegex(prompt, r"^[^@]+@[^:]+:.*terminal \[1\] [%#]$")
        self.assertEqual(self.launch(KONSOLE_VERSION="250400"), "")
        self.assertEqual(self.launch(KITTY_WINDOW_ID="1", ZACKOS_FASTFETCH="0"), "")

    def test_opt_in_summary_only_at_a_fresh_graphical_prompt(self):
        env = dict(ZACKOS_FASTFETCH="1")
        self.assertEqual(self.launch(KITTY_WINDOW_ID="1", **env), "fetch")
        self.assertEqual(self.launch(KONSOLE_VERSION="250400", **env), "fetch")
        self.assertEqual(self.launch(KITTY_WINDOW_ID="1", ZACKOS_FETCH_SHOWN="1", **env), "")
        self.assertEqual(self.launch(KITTY_WINDOW_ID="1", command=True, **env), "")
        self.assertEqual(self.launch(**env), "")

    def test_opt_in_summary_respects_tiled_windows(self):
        env = dict(KITTY_WINDOW_ID="1", ZACKOS_FASTFETCH="1")
        for cols, rows in ((48, 24), (90, 12)):
            self.assertIn("--logo none", self.launch(cols, rows, **env))
        self.assertEqual(self.launch(32, 24, **env), "")
        self.assertEqual(self.launch(80, 7, **env), "")

    def test_long_directory_leaves_room_for_input_and_shows_failure(self):
        self.launch(cols=40)
        prompt = re.sub(r"\x1b\[[0-9;]*m", "", (self.home / "prompt").read_text()).strip()
        self.assertIn("terminal [1]", prompt)
        self.assertLessEqual(len(prompt), 30)


if __name__ == "__main__":
    unittest.main()
