import json
import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path

from tmp2_br_toolkit.backup import (
    BackupError,
    BackupStore,
    DivergedError,
    installation_key,
)
from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.local_question_reader import FileRef, discover_installation
from tmp2_br_toolkit.safe_files import sha256
from tmp2_br_toolkit.synthetic_installation import write_installation


class BackupStoreTests(unittest.TestCase):
    def setUp(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-backup-"))
        self.addCleanup(self.remove, workspace)
        self.workspace = workspace
        self.tree = write_installation(workspace / "instalacao")
        self.backups = workspace / "backups"
        self.slot = discover_installation(inventory_folder(self.tree.root)).slot_maps["cometa"]
        self.store = BackupStore.for_installation(self.tree.root, self.backups)

    @staticmethod
    def remove(path: Path):
        def make_writable(function, target, _):
            os.chmod(target, stat.S_IREAD | stat.S_IWRITE)
            function(target)

        shutil.rmtree(path, onexc=make_writable)

    def installed(self, ref: FileRef) -> Path:
        return self.tree.root / ref.path

    def snapshot(self) -> dict[str, bytes]:
        return {ref.path: self.installed(ref).read_bytes() for ref in self.slot.files}

    def modify(self, ref: FileRef, suffix: bytes = b" ") -> str:
        data = self.installed(ref).read_bytes() + suffix
        self.installed(ref).write_bytes(data)
        return sha256(data)

    def test_captures_each_affected_file_once_and_read_only(self):
        captured = self.store.capture(self.slot.files)
        self.assertEqual(captured, sorted(ref.path for ref in self.slot.files))
        self.assertEqual(self.store.originals(), {ref.path: ref.sha256 for ref in self.slot.files})
        self.assertEqual(self.store.verify(), [])
        for ref in self.slot.files:
            self.assertEqual(self.store.read_original(ref.path), self.installed(ref).read_bytes())
            self.assertFalse(os.access(self.backups / installation_key(self.tree.root) / "objects" / ref.sha256, os.W_OK))
        # Narration and introduction share the same placeholder audio: one stored object.
        objects = list((self.store.directory / "objects").iterdir())
        self.assertEqual(len(objects), len({ref.sha256 for ref in self.slot.files}))
        self.assertEqual(self.store.capture(self.slot.files), [])

    def test_manifest_survives_reopening(self):
        self.store.capture(self.slot.files)
        reopened = BackupStore.for_installation(self.tree.root, self.backups)
        self.assertEqual(reopened.originals(), self.store.originals())
        manifest = json.loads(reopened.manifest_path.read_text(encoding="utf-8"))
        self.assertTrue(all(entry["size"] > 0 for entry in manifest["files"].values()))

    def test_refuses_to_capture_files_changed_since_discovery(self):
        self.modify(self.slot.catalog)
        with self.assertRaises(DivergedError) as raised:
            self.store.capture(self.slot.files)
        self.assertEqual(raised.exception.paths, [self.slot.catalog.path])
        self.assertEqual(self.store.originals(), {})
        self.assertFalse(self.store.manifest_path.exists())

    def test_never_replaces_an_original_with_a_modified_file(self):
        original = self.installed(self.slot.catalog).read_bytes()
        self.store.capture(self.slot.files)
        modified = self.modify(self.slot.catalog)
        self.assertEqual(self.store.capture([FileRef(self.slot.catalog.path, modified)]), [])
        self.assertEqual(self.store.read_original(self.slot.catalog.path), original)

    def test_detects_damaged_or_missing_originals(self):
        self.store.capture(self.slot.files)
        damaged = self.store.directory / "objects" / self.slot.catalog.sha256
        os.chmod(damaged, stat.S_IREAD | stat.S_IWRITE)
        damaged.write_bytes(b"{}")
        lost = self.store.directory / "objects" / self.slot.narration.index.sha256
        with self.assertRaises(PermissionError):
            lost.unlink()
        os.chmod(lost, stat.S_IREAD | stat.S_IWRITE)
        lost.unlink()
        self.assertEqual(self.store.verify(), sorted([self.slot.catalog.path, self.slot.narration.index.path]))
        with self.assertRaisesRegex(BackupError, "alterado"):
            self.store.read_original(self.slot.catalog.path)
        with self.assertRaisesRegex(BackupError, "danificados"):
            self.store.restore()

    def test_restores_the_applied_state_byte_for_byte(self):
        before = self.snapshot()
        self.store.capture(self.slot.files)
        applied = {ref.path: self.modify(ref, b"novo") for ref in self.slot.files}

        restored = self.store.restore(applied)

        self.assertEqual(restored, sorted(applied))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.store.restore(applied), [])

    def test_skips_files_that_are_already_original(self):
        self.store.capture(self.slot.files)
        applied = {self.slot.catalog.path: self.modify(self.slot.catalog)}
        self.assertEqual(self.store.restore(applied), [self.slot.catalog.path])

    def test_unexpected_state_stops_restore_before_writing(self):
        self.store.capture(self.slot.files)
        applied = {self.slot.catalog.path: self.modify(self.slot.catalog)}
        self.modify(self.slot.narration.index, b"atualizacao do jogo")
        current = self.snapshot()

        with self.assertRaises(DivergedError) as raised:
            self.store.restore(applied)

        self.assertEqual(raised.exception.paths, [self.slot.narration.index.path])
        self.assertEqual(self.snapshot(), current)

    def test_forced_restore_after_review_puts_back_every_original(self):
        before = self.snapshot()
        self.store.capture(self.slot.files)
        self.modify(self.slot.narration.index, b"atualizacao do jogo")
        self.installed(self.slot.introduction.audio).unlink()

        restored = self.store.restore(force=True)

        self.assertEqual(restored, sorted([self.slot.narration.index.path, self.slot.introduction.audio.path]))
        self.assertEqual(self.snapshot(), before)

    def test_restores_only_the_selected_paths(self):
        self.store.capture(self.slot.files)
        applied = {ref.path: self.modify(ref) for ref in self.slot.files}
        self.assertEqual(self.store.restore(applied, paths=[self.slot.catalog.path]), [self.slot.catalog.path])
        with self.assertRaisesRegex(BackupError, "Não há original"):
            self.store.restore(applied, paths=["outro/arquivo.json"])

    def test_each_installation_has_its_own_store(self):
        other = write_installation(self.workspace / "outra")
        self.assertNotEqual(installation_key(other.root), installation_key(self.tree.root))
        self.store.capture(self.slot.files)
        shutil.copytree(self.store.directory, self.backups / installation_key(other.root))
        with self.assertRaisesRegex(BackupError, "outra instalação"):
            BackupStore.for_installation(other.root, self.backups)

    def test_rejects_paths_outside_the_installation(self):
        with self.assertRaises(ValueError):
            self.store.capture([FileRef("../fora.json", "0" * 64)])


if __name__ == "__main__":
    unittest.main()
