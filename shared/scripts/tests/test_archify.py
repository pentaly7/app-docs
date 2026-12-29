"""Tests for archify.py: only the pinned release is installed, and a missing archify gives a message.

    python3 -m unittest discover -s plugins/app-docs/shared/scripts/tests
"""
import io
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import archify  # noqa: E402


class Program(unittest.TestCase):
    """archify.py with a home folder of its own."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="docgen-archify-"))
        patch = mock.patch.object(Path, "home", return_value=self.home)
        patch.start()
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.addCleanup(patch.stop)

    def release(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("archify/bin/archify.mjs", "x")
        return data.getvalue()

    def install(self, data, sha256):
        with mock.patch.object(archify.urllib.request, "urlopen", return_value=io.BytesIO(data)), mock.patch.object(archify, "SHA256", sha256):
            archify.install()

    def test_only_the_pinned_release_is_installed(self):
        data = self.release()
        with self.assertRaisesRegex(OSError, "isn't archify"):
            self.install(data, "0" * 64)
        self.assertFalse(archify.folder().exists())
        self.install(data, archify.hashlib.sha256(data).hexdigest())
        self.assertTrue((archify.folder() / "bin/archify.mjs").is_file())

    def test_a_missing_archify_is_named(self):
        with mock.patch.object(archify.shutil, "which", return_value="node"), self.assertRaisesRegex(archify.ArchifyMissing, "not installed"):
            archify.build_page(self.home / "a.archify.md", self.home / "a.html", ask_buttons=False)


if __name__ == "__main__":
    unittest.main()
