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
        self.assertNotIn("error", self.api.library_import_bundled())
        store = self.api._store()
        self.addCleanup(store.close)
        item = store.list_questions(search="Ceará")[0]
        store.set_fact_checked(item["id"], True)
        store.record_listening(item["id"], "narration", item["narrationScript"], "voz:1")
        if item["introductionScript"]:
            store.record_listening(item["id"], "introduction", item["introductionScript"], "voz:1")
        store.approve(item["id"])
        self.question = store.as_catalog_question(item["id"])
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

    def test_generated_preview_uses_slot_formats_and_cache_urls_then_applies(self):
        calls = []

        class Voice:
            class model:
                label, key, identity = "Voz falsa", "falsa", "falsa:1"

        class Generator:
            def synthesize(self, script, target):
                calls.append((script, target))
                return vorbis_stub() + script.encode()

        self.api._voices.active_model = lambda: Voice()
        self.api._generator = lambda manager: Generator()
        slot = self.api._current_discovery().slot_maps["cometa"]
        result = self.api.generate_preview_narration("cometa", self.question["id"])
        self.assertNotIn("error", result)
        self.assertEqual([target for _, target in calls], [slot.narration.format, slot.introduction.format])
        for role in ("narration", "introduction"):
            clip = result[role]
            self.assertTrue(clip["url"].startswith("file:///"))
            self.assertNotIn("audio", clip)
            cached = self.api._audio_cache.path(clip["script"], "falsa:1", calls[0][1] if role == "narration" else calls[1][1])
            self.assertEqual(cached.read_bytes(), self.api._generated["audio"][role])
        self.assertEqual(self.pristine, self.snapshot())
        narration = self.api._generated["audio"]["narration"]
        applied = self.api.apply_preview("cometa", self.question["id"])
        self.assertNotIn("error", applied)
        self.assertEqual(self.tree.narration_audio("cometa").read_bytes(), narration)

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

    def test_only_approved_questions_can_be_previewed_or_applied(self):
        self.api._store().reopen(self.question["id"])
        self.generate()
        self.assertIn("aprovada", self.api.preview_question("cometa", self.question["id"])["error"])
        self.assertIn("aprovada", self.api.apply_preview("cometa", self.question["id"])["error"])
        self.assertEqual(self.api.get_shuffle_choices()["questions"], [])

    def test_shuffle_offers_approved_questions_with_their_stable_id(self):
        choices = self.api.get_shuffle_choices()
        self.assertEqual([question["id"] for question in choices["questions"]], [self.question["id"]])
        self.assertEqual(len(choices["positions"]), 4)

    def test_nothing_to_recover_is_a_no_op(self):
        self.assertEqual(self.api.recover_installation()["result"], {"result": "nothing"})


if __name__ == "__main__":
    unittest.main()
