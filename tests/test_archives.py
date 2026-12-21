"""Core archive tests: create, browse, extract, edit, and path-safety guards."""

from __future__ import annotations

import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from project_hub.core.archives import (
    ArchiveError,
    add_to_archive,
    archive_type,
    create_archive,
    default_extract_dir,
    delete_from_archive,
    extract_archive,
    is_editable,
    list_archive,
)


class ArchiveCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)
        self.work = self.base / "work"
        self.work.mkdir()
        self.out = self.base / "out"
        self.out.mkdir()

    def tearDown(self) -> None:
        self._temp.cleanup()

    def _make_source(self) -> Path:
        root = self.work / "photos"
        (root / "nested").mkdir(parents=True)
        (root / "a.txt").write_text("alpha", encoding="utf-8")
        (root / "nested" / "b.txt").write_text("beta", encoding="utf-8")
        (root / "nested" / "empty").mkdir()
        return root

    def test_create_list_extract_zip_never_overwrites(self) -> None:
        folder = self._make_source()
        loose = self.work / "loose.txt"
        loose.write_text("loose", encoding="utf-8")

        created = create_archive([folder, loose], self.out / "Bundle.zip")
        self.assertEqual(created, self.out / "Bundle.zip")
        self.assertEqual(archive_type(created), "ZIP")
        self.assertTrue(is_editable(created))
        entries = list_archive(created)
        files = sorted(entry.name for entry in entries if not entry.is_dir)
        self.assertEqual(
            files,
            ["loose.txt", "photos/a.txt", "photos/nested/b.txt"],
        )
        self.assertTrue(any(entry.is_dir and entry.name.rstrip("/") == "photos/nested/empty" for entry in entries))
        self.assertTrue(any(entry.packed is not None for entry in entries if not entry.is_dir))

        # A second create with the same name must not overwrite.
        second = create_archive([folder], self.out / "Bundle.zip")
        self.assertEqual(second, self.out / "Bundle (2).zip")
        self.assertTrue(created.is_file())

        # Extract all into a new folder next to the archive.
        result = extract_archive(created)
        self.assertEqual(result.destination, self.out / "Bundle")
        self.assertEqual(result.skipped, 0)
        self.assertEqual((result.destination / "photos" / "a.txt").read_text(encoding="utf-8"), "alpha")
        self.assertEqual(
            (result.destination / "photos" / "nested" / "b.txt").read_text(encoding="utf-8"), "beta"
        )
        self.assertEqual((result.destination / "loose.txt").read_text(encoding="utf-8"), "loose")
        self.assertTrue((result.destination / "photos" / "nested" / "empty").is_dir())

        # Extracting again picks a fresh folder and never overwrites.
        again = extract_archive(created)
        self.assertEqual(again.destination, self.out / "Bundle (2)")
        self.assertEqual(len(again.files), 3)

        # Selected folder extraction includes everything beneath it.
        selected = extract_archive(created, names=["photos"])
        self.assertEqual(selected.destination, self.out / "Bundle (3)")
        self.assertTrue((selected.destination / "photos" / "nested" / "b.txt").is_file())
        self.assertFalse((selected.destination / "loose.txt").exists())

    def test_extract_never_overwrites_inside_destination(self) -> None:
        folder = self._make_source()
        archive = create_archive([folder / "a.txt"], self.out / "one.zip")
        destination = self.base / "existing"
        destination.mkdir()
        (destination / "a.txt").write_text("keep me", encoding="utf-8")
        result = extract_archive(archive, destination=destination)
        self.assertEqual((destination / "a.txt").read_text(encoding="utf-8"), "keep me")
        self.assertEqual(result.files, (destination / "a (2).txt",))
        self.assertEqual((destination / "a (2).txt").read_text(encoding="utf-8"), "alpha")

    def test_zip_slip_and_unsafe_names_are_rejected(self) -> None:
        archive = self.out / "evil.zip"
        with zipfile.ZipFile(archive, "w") as handle:
            handle.writestr("../evil.txt", "escape")
            handle.writestr("ok.txt", "fine")
        with self.assertRaises(ArchiveError) as caught:
            extract_archive(archive)
        self.assertIn("unsafe path", str(caught.exception))
        self.assertFalse((self.out / "evil.txt").exists())
        self.assertFalse((self.out / "evil").exists())
        self.assertFalse((self.out / "evil-archive").exists())

        for bad in ("/absolute.txt", "C:\\drive.txt", "a/../../b.txt", "dir:stream"):
            crafted = self.out / "unsafe.zip"
            with zipfile.ZipFile(crafted, "w") as handle:
                handle.writestr(bad, "x")
            with self.assertRaises(ArchiveError, msg=bad):
                extract_archive(crafted, destination=self.out / "unsafe-dest")
            self.assertFalse((self.out / "unsafe-dest").exists())

    def test_add_and_delete_zip_entries(self) -> None:
        folder = self._make_source()
        archive = create_archive([folder / "a.txt"], self.out / "edit.zip")
        extra = self.work / "extra.txt"
        extra.write_text("extra", encoding="utf-8")
        other = self.base / "other"
        other.mkdir()
        (other / "extra.txt").write_text("second extra", encoding="utf-8")

        self.assertEqual(add_to_archive(archive, [extra, folder / "nested", other / "extra.txt"]), 3)
        names = sorted(entry.name for entry in list_archive(archive) if not entry.is_dir)
        self.assertEqual(
            names,
            ["a.txt", "extra (2).txt", "extra.txt", "nested/b.txt"],
        )

        # Deleting a folder removes its children too.
        removed = delete_from_archive(archive, ["nested"])
        self.assertEqual(removed, 3)
        names = sorted(entry.name for entry in list_archive(archive) if not entry.is_dir)
        self.assertEqual(names, ["a.txt", "extra (2).txt", "extra.txt"])
        extracted = extract_archive(archive)
        self.assertEqual(
            (extracted.destination / "extra (2).txt").read_text(encoding="utf-8"), "second extra"
        )

        # Deleting everything leaves a valid empty archive.
        everything = [entry.name for entry in list_archive(archive)]
        delete_from_archive(archive, everything)
        self.assertEqual(list_archive(archive), [])
        self.assertTrue(zipfile.is_zipfile(archive))
        empty_extract = extract_archive(archive)
        self.assertEqual(empty_extract.files, ())
        self.assertFalse(empty_extract.destination.exists())

        with self.assertRaises(ArchiveError):
            delete_from_archive(archive, [])
        with self.assertRaises(ArchiveError):
            add_to_archive(archive, [])

    def test_adding_parent_folder_skips_the_archive_and_its_temp_file(self) -> None:
        project = self.work / "project"
        (project / "inner").mkdir(parents=True)
        (project / "inner" / "data.txt").write_text("data", encoding="utf-8")
        (project / "readme.txt").write_text("readme", encoding="utf-8")
        archive = create_archive([project / "readme.txt"], project / "bundle.zip")
        self.assertEqual(add_to_archive(archive, [project]), 2)
        names = sorted(entry.name for entry in list_archive(archive) if not entry.is_dir)
        self.assertEqual(
            names,
            ["project/inner/data.txt", "project/readme.txt", "readme.txt"],
        )

    def test_tar_gz_browse_and_extract_skips_special_entries(self) -> None:
        archive = self.out / "docs.tar.gz"
        payload = b"hello tar"
        with tarfile.open(archive, "w:gz") as handle:
            folder = tarfile.TarInfo("docs")
            folder.type = tarfile.DIRTYPE
            handle.addfile(folder)
            member = tarfile.TarInfo("docs/readme.txt")
            member.size = len(payload)
            member.mtime = 1_700_000_000
            handle.addfile(member, io.BytesIO(payload))
            link = tarfile.TarInfo("docs/link.txt")
            link.type = tarfile.SYMTYPE
            link.linkname = "readme.txt"
            handle.addfile(link)

        self.assertEqual(archive_type(archive), "TAR.GZ")
        self.assertFalse(is_editable(archive))
        entries = list_archive(archive)
        self.assertTrue(any(entry.is_dir and entry.name.rstrip("/") == "docs" for entry in entries))
        files = [entry for entry in entries if not entry.is_dir]
        self.assertEqual([entry.name for entry in files], ["docs/readme.txt"])
        self.assertIsNone(files[0].packed)
        self.assertEqual(files[0].size, len(payload))

        result = extract_archive(archive)
        self.assertEqual(result.destination, self.out / "docs")
        self.assertEqual((result.destination / "docs" / "readme.txt").read_bytes(), payload)
        self.assertEqual(result.skipped, 1)
        self.assertFalse((result.destination / "docs" / "link.txt").exists())

        with self.assertRaises(ArchiveError):
            add_to_archive(archive, [self.work / "loose.txt"])
        with self.assertRaises(ArchiveError):
            delete_from_archive(archive, ["docs/readme.txt"])

    def test_tar_slip_is_rejected(self) -> None:
        archive = self.out / "slip.tar"
        with tarfile.open(archive, "w") as handle:
            payload = b"nope"
            member = tarfile.TarInfo("../outside.txt")
            member.size = len(payload)
            handle.addfile(member, io.BytesIO(payload))
        with self.assertRaises(ArchiveError):
            extract_archive(archive)
        self.assertFalse((self.base / "outside.txt").exists())

    def test_errors_and_sanitized_names(self) -> None:
        broken = self.out / "broken.zip"
        broken.write_bytes(b"PK not really a zip")
        with self.assertRaises(ArchiveError):
            list_archive(broken)
        with self.assertRaises(ArchiveError):
            list_archive(self.out / "missing.zip")
        with self.assertRaises(ArchiveError):
            create_archive([], self.out / "empty.zip")
        with self.assertRaises(ArchiveError):
            create_archive([self.out / "ghost.txt"], self.out / "empty.zip")
        with self.assertRaises(ArchiveError):
            add_to_archive(broken, [self.work])
        with self.assertRaises(ArchiveError):
            extract_archive(self.work / "not-an-archive.zip")

        source = self.work / "note.txt"
        source.write_text("hi", encoding="utf-8")
        sanitized = create_archive([source], self.out / 'bad:name?.zip')
        self.assertEqual(sanitized.parent, self.out)
        for character in '<>:"/\\|?*':
            self.assertNotIn(character, sanitized.name)
        self.assertTrue(sanitized.name.endswith(".zip"))
        no_suffix = create_archive([source], self.out / "plain")
        self.assertEqual(no_suffix, self.out / "plain.zip")

        self.assertEqual(default_extract_dir(self.out / "photos.tar.gz"), self.out / "photos")
        (self.out / "broken").mkdir()
        self.assertEqual(default_extract_dir(broken), self.out / "broken (2)")


if __name__ == "__main__":
    unittest.main()
