import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tmp2_br_toolkit.apply import Installer
from tmp2_br_toolkit.desktop import InstallationApi
from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.synthetic_installation import vorbis_stub, write_installation


class DesktopApplyTests(unittest.TestCase):
    def setUp(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-desktop-"))
        self.addCleanup(shutil.rmtree, workspace, onexc=self.make_writable)
        # Deep enough that no executable from the system temp folder counts as a launcher.
        self.tree = write_installation(workspace / "biblioteca" / "jogos" / "instalacao")
        self.pristine = self.snapshot()
        self.api = InstallationApi(workspace / "app" / "installation.json")
        self.api._source = {"root": str(self.tree.root), "executable": None}
        self.api._inventory = inventory_folder(self.tree.root)
        self.assertNotIn("error", self.api.use_bundled_catalog())
        self.question = self.api._catalog[0]
        self.running = []
        real = InstallationApi._installer

        def installer(api):
            original = real(api)
            return Installer(original.root, original.store, processes=lambda _: self.running, locks=lambda *_: [])

        patcher = patch.object(InstallationApi, "_installer", installer)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def make_writable(function, target, _):
        os.chmod(target, stat.S_IREAD | stat.S_IWRITE)
        function(target)

    def snapshot(self):
        return {path: (self.tree.root / path).read_bytes() for path in inventory_folder(self.tree.root)["files"]}

    def generate(self, position="cometa"):
        """Stand in for the TTS: the clips the user would have listened to."""
        names = ["narration", "introduction"] if position in ("cometa", "duna") else ["narration"]
        self.api._generated = {
            "position": position,
            "question": self.question["id"],
            "audio": {name: vorbis_stub() + name.encode() for name in names},
        }

    def test_status_before_any_change_warns_about_a_folder_without_the_game_executable(self):
        status = self.api.get_apply_status()
        self.assertEqual(status["slots"], [])
        self.assertIsNone(status["pending"])
        self.assertTrue(status["copyWarning"])
        (self.tree.root / "Jogo.exe").write_bytes(b"MZ")
        self.api._inventory = inventory_folder(self.tree.root)
        self.assertFalse(self.api.get_apply_status()["copyWarning"])

    def test_apply_requires_the_narration_generated_for_that_position_and_question(self):
        self.assertIn("Gere e ouça", self.api.apply_preview("cometa", self.question["id"])["error"])
        self.generate("brisa")
        self.assertIn("Gere e ouça", self.api.apply_preview("cometa", self.question["id"])["error"])
        self.assertEqual(self.snapshot(), self.pristine)

    def test_apply_then_restore_through_the_interface_api(self):
        self.generate()
        result = self.api.apply_preview("cometa", self.question["id"])

        self.assertNotIn("error", result)
        self.assertEqual(result["status"]["slots"][0]["position"], "cometa")
        self.assertEqual(result["status"]["slots"][0]["question"], self.question["id"])
        positions = {item["id"]: item for item in self.api.get_preview_positions()["positions"]}
        self.assertEqual(positions["cometa"]["prompt"], self.question["prompt"])
        self.assertIsNone(self.api._generated)

        restored = self.api.restore_originals()

        self.assertNotIn("error", restored)
        self.assertEqual(restored["status"]["slots"], [])
        self.assertEqual(self.snapshot(), self.pristine)

    def test_running_game_is_reported_without_writing(self):
        self.running = ["Jogo.exe"]
        self.generate()
        result = self.api.apply_preview("cometa", self.question["id"])
        self.assertEqual(result["kind"], "running")
        self.assertEqual(self.snapshot(), self.pristine)

    def test_files_changed_outside_need_a_new_reading(self):
        self.generate()
        self.api.get_preview_positions()
        catalog = self.tree.catalog
        catalog.write_bytes(catalog.read_bytes() + b"\n")
        result = self.api.apply_preview("cometa", self.question["id"])
        self.assertEqual(result["kind"], "stale")
        self.assertIsNone(self.api._generated)

    def test_diverged_restore_lists_the_files_and_can_be_forced(self):
        self.generate()
        self.api.apply_preview("cometa", self.question["id"])
        index = self.tree.links("cometa")
        index.write_bytes(index.read_bytes() + b"\n")

        result = self.api.restore_originals()
        self.assertEqual(result["kind"], "diverged")
        self.assertEqual(result["paths"], [self.tree.relative(index)])

        self.assertNotIn("error", self.api.restore_originals(True))
        self.assertEqual(self.snapshot(), self.pristine)

    def test_nothing_to_recover_is_a_no_op(self):
        self.assertEqual(self.api.recover_installation()["result"], {"result": "nothing"})


if __name__ == "__main__":
    unittest.main()
