from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import package


class PublishTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.stage = root / "work" / "stage"
        self.stage.mkdir(parents=True)
        self.dist = root / "dist"
        self.dist.mkdir()
        (self.dist / "settings.json").write_text("old", encoding="utf-8")
        self.enterContext(
            patch.multiple(
                package, ROOT=root, DIST=self.dist, WORK=self.stage.parent, STAGE=self.stage
            )
        )
        (root / "config").mkdir()
        (root / "config" / "build.local.toml").write_text(
            'archive_directory = "archives"', encoding="utf-8"
        )
        self.archive = package._new_archive()
        self.assertEqual(self.archive.parent, root / "archives")

    def test_directory_build_archives_excluded_files_and_previous_release(self) -> None:
        payload = self.stage / "FREE"
        internal = payload / "_internal"
        internal.mkdir(parents=True)
        (payload / "FREE.exe").write_bytes(b"app")
        (internal / "keep.dll").write_bytes(b"keep")
        (internal / "libcrypto-3-x64.dll").write_bytes(b"unused")
        excluded = self.archive / "excluded"
        self.assertEqual(package._prune(internal, excluded), (1, 6))
        self.assertEqual((excluded / "libcrypto-3-x64.dll").read_bytes(), b"unused")
        self.assertEqual(package._publish(self.archive), self.dist / "FREE.exe")
        self.assertEqual((self.dist / "_internal" / "keep.dll").read_bytes(), b"keep")
        self.assertFalse((self.dist / "settings.json").exists())
        self.assertEqual((self.archive / "dist" / "settings.json").read_bytes(), b"old")

    def test_single_file_build_can_be_published(self) -> None:
        (self.stage / "FREE.exe").write_bytes(b"single")
        self.assertEqual(package._publish(self.archive).read_bytes(), b"single")
        self.assertEqual(list(self.dist.iterdir()), [self.dist / "FREE.exe"])

    def test_incomplete_build_leaves_the_previous_release_in_place(self) -> None:
        (self.stage / "FREE").mkdir()
        with self.assertRaises(FileNotFoundError):
            package._publish(self.archive)
        self.assertEqual((self.dist / "settings.json").read_bytes(), b"old")
        self.assertFalse((self.archive / "dist").exists())

    def test_build_error_keeps_both_work_files_and_previous_release(self) -> None:
        (self.stage / "old.log").write_bytes(b"previous")
        with patch.object(package, "_new_archive", return_value=self.archive), patch.object(
            package.subprocess, "run"
        ) as run:
            run.return_value.returncode = 1
            self.assertEqual(package.build(), 1)
        self.assertEqual((self.dist / "settings.json").read_bytes(), b"old")
        self.assertEqual((self.archive / "work" / "stage" / "old.log").read_bytes(), b"previous")

    def test_failed_publication_restores_the_previous_release(self) -> None:
        (self.stage / "FREE.exe").write_bytes(b"new")
        rename = Path.rename

        def fail_publish(source, target):
            if source == self.stage:
                raise PermissionError("busy")
            return rename(source, target)

        with patch.object(Path, "rename", fail_publish), self.assertRaises(PermissionError):
            package._publish(self.archive)
        self.assertEqual((self.dist / "settings.json").read_bytes(), b"old")
        self.assertTrue((self.stage / "FREE.exe").exists())
