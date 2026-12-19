"""Check ISO refresh preflight and failure cleanup without building media."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


REFRESH = Path(__file__).resolve().parents[1] / "refresh-iso.sh"
RELEASE_SHA256 = "28c57229d7ef9fa854c5b233a4ff74d467b2a805e46b4c05f6ef8e8d38a0295e"


class RefreshTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.base = self.root / "original media.iso"
        self.base.write_bytes(b"original")
        self.base.chmod(0o444)
        self.out = self.root / "output folder"
        self.out.mkdir()
        self.stub("bsdtar", "exit 99")
        self.stub("xorriso", r"""printf '%s\n' "$@" > "$0.args"
echo partial > old.gz
exit 42""")

    def stub(self, name, command):
        path = self.root / name
        path.write_text(f"#!/bin/sh\n{command}\n")
        path.chmod(0o700)

    def refresh(self, *args):
        return subprocess.run(
            [REFRESH, *args], cwd=self.out, text=True, capture_output=True, timeout=5,
            env={**os.environ, "PATH": f"{self.root}:{os.environ['PATH']}"},
        )

    def test_help(self):
        result = self.refresh("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Usage:", result.stdout)
        self.assertIn("v5.11", result.stdout)

    def test_unverified_base_rejected_before_extraction(self):
        result = self.refresh(self.base, "new.iso")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SHA-256", result.stderr)
        self.assertFalse((self.root / "xorriso.args").exists())
        self.assertEqual(list(self.out.iterdir()), [])

    def test_existing_output_and_dangling_link_are_preserved(self):
        existing = self.out / "existing.iso"
        existing.write_bytes(b"keep")
        link = self.out / "link.iso"
        link.symlink_to("absent.iso")
        for target in (self.base, existing, link):
            with self.subTest(target=target):
                result = self.refresh(self.base, target)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("new output", result.stderr)
        self.assertEqual(self.base.read_bytes(), b"original")
        self.assertEqual(existing.read_bytes(), b"keep")
        self.assertEqual(os.readlink(link), "absent.iso")
        self.assertEqual(set(self.out.iterdir()), {existing, link})

    def test_extraction_failure_leaves_source_and_output_directory_intact(self):
        # Simulate the release digest only for this post-verification failure.
        self.stub("sha256sum", f"echo '{RELEASE_SHA256}  -'")
        result = self.refresh(self.base, "new.iso")
        self.assertEqual(result.returncode, 42, result.stderr)
        args = (self.root / "xorriso.args").read_text().splitlines()
        self.assertIn("-indev", args)
        self.assertEqual(args[args.index("-indev") + 1], str(self.base))
        self.assertIn("-extract", args)
        self.assertNotIn("-dev", args)
        self.assertNotIn("-outdev", args)
        self.assertEqual(self.base.stat().st_mode & 0o777, 0o444)
        self.assertEqual(self.base.read_bytes(), b"original")
        self.assertEqual(list(self.out.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
