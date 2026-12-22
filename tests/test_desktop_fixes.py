import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tmp2_br_toolkit.apply import Installer
from tmp2_br_toolkit.desktop import InstallationApi
from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.synthetic_installation import vorbis_stub, write_installation


class FakeGenerator:
    def __init__(self):
        self.scripts = []

    def synthesize(self, script, target):
        self.scripts.append(script)
        return vorbis_stub(target.sample_rate, target.channels) + script.encode("utf-8")


class DesktopFixesTests(unittest.TestCase):
    def setUp(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-fixes-"))
        self.addCleanup(shutil.rmtree, workspace, onexc=self.make_writable)
        self.tree = write_installation(workspace / "biblioteca" / "jogos" / "instalacao")
        data = self.tree.read_catalog()
        layout = self.tree.layout
        rows = data[layout.rows_key]
        aurora = rows[0][layout.options_key]
        aurora[2][layout.option_text_key] = aurora[0][layout.option_text_key].upper() + " "
        duna = rows[3][layout.options_key]
        for option in duna:
            option[layout.option_flag_key] = True
        self.tree.write_catalog(data)
        self.pristine = self.snapshot()

        self.api = InstallationApi(workspace / "app" / "installation.json")
        self.api._source = {"root": str(self.tree.root), "executable": None}
        self.api._inventory = inventory_folder(self.tree.root)
        self.addCleanup(lambda: self.api._library and self.api._library.close())
        self.generator = FakeGenerator()
        voice = SimpleNamespace(model=SimpleNamespace(key="voz", identity="voz:1", label="Voz de teste"))
        self.api._voices = SimpleNamespace(active_model=lambda: voice)
        real = InstallationApi._installer

        def installer(api):
            original = real(api)
            return Installer(original.root, original.store, processes=lambda _: [], locks=lambda *_: [])

        for target, replacement in (("_installer", installer), ("_generator", lambda api, voice: self.generator)):
            patcher = patch.object(InstallationApi, target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def make_writable(function, target, _):
        os.chmod(target, stat.S_IREAD | stat.S_IWRITE)
        function(target)

    def snapshot(self):
        return {path: (self.tree.root / path).read_bytes() for path in inventory_folder(self.tree.root)["files"]}

    def item(self, listing, position):
        return next(item for item in listing["items"] if item["position"] == position)

    def fix(self, position, **changes):
        suggestion = self.api.fix_get(position)["suggestion"]
        options = list(suggestion["options"])
        for index, text in changes.pop("options", {}).items():
            options[index] = text
        result = self.api.fix_save(position, {**suggestion, "options": options, **changes})
        self.assertNotIn("error", result)
        return result["correction"]

    def approve(self, correction, *, listen=False):
        store = self.api._store()
        store.set_fact_checked(correction["id"], True)
        if listen:
            store.record_listening(correction["id"], "narration", correction["narrationScript"], "voz:1")
        return store.approve(correction["id"])

    def test_lists_the_original_problems(self):
        listing = self.api.fix_list()
        self.assertEqual(listing["total"], 4)
        aurora = self.item(listing, "aurora")
        self.assertEqual((aurora["severity"], aurora["installed"], aurora["correction"]), ("error", "original", None))
        self.assertEqual(aurora["issues"][0]["options"], [0, 2])
        self.assertIn("multiple_correct", {issue["code"] for issue in self.item(listing, "duna")["issues"]})
        self.assertEqual(self.item(listing, "brisa")["severity"], "info")
        self.assertEqual(listing["ready"], [])

        found = self.api.fix_get("aurora")
        self.assertEqual(found["suggestion"]["correctIndex"], found["original"]["correctFlags"].index(True))
        self.assertIsNone(self.api.fix_get("duna")["suggestion"]["correctIndex"])

    def test_apply_corrections_keeps_the_original_audio_when_the_script_is_unchanged(self):
        aurora = self.approve(self.fix("aurora", options={2: "Onze"}))
        self.assertTrue(aurora["keepsNarration"])
        duna = self.fix("duna", correctIndex=1, narrationScript="Pergunta revisada: qual é a alternativa certa?")
        self.assertIn("Ouça a narração até o fim.", duna["blockers"])
        self.approve(duna, listen=True)
        self.assertEqual(self.api.fix_list()["ready"], ["aurora", "duna"])

        result = self.api.fix_apply()
        self.assertNotIn("error", result)
        self.assertEqual(set(result["result"]["slots"]), {"aurora", "duna"})
        self.assertEqual(self.generator.scripts, ["Pergunta revisada: qual é a alternativa certa?"])

        after = self.snapshot()
        changed = {path for path in after if after[path] != self.pristine[path]}
        catalog = self.tree.relative(self.tree.catalog)
        self.assertEqual(changed, {
            catalog,
            self.tree.relative(self.tree.links("duna")),
            self.tree.relative(self.tree.narration_audio("duna")),
        })

        listing = self.api.fix_list()
        self.assertEqual(listing["ready"], [])
        self.assertEqual(self.item(listing, "aurora")["installed"], "correction")
        self.assertEqual(self.item(listing, "aurora")["issues"][0]["code"], "duplicate_options")
        positions = {item["id"]: item for item in self.api.get_preview_positions()["positions"]}
        self.assertEqual(positions["aurora"]["options"][2], "Onze")
        self.assertEqual(positions["aurora"]["issues"], [])
        self.assertEqual(positions["duna"]["correctIndex"], 1)

        undone = self.api.fix_undo(["aurora"])
        self.assertNotIn("error", undone)
        self.assertEqual(undone["result"]["slots"], {"aurora": None})
        self.assertEqual(self.item(self.api.fix_list(), "aurora")["installed"], "original")
        self.assertEqual(self.item(self.api.fix_list(), "duna")["installed"], "correction")
        self.assertEqual([slot["position"] for slot in self.api.get_apply_status()["slots"]], ["duna"])

        self.assertNotIn("error", self.api.fix_undo(["duna"]))
        self.assertEqual(self.snapshot(), self.pristine)

    def test_correction_survives_another_question_in_its_position(self):
        self.approve(self.fix("aurora", options={2: "Onze"}))
        self.assertNotIn("error", self.api.fix_apply())
        self.assertNotIn("error", self.api.library_import_bundled())
        store = self.api._store()
        question = store.list_questions(search="Ceará")[0]
        store.set_fact_checked(question["id"], True)
        store.record_listening(question["id"], "narration", question["narrationScript"], "voz:1")
        if question["introductionScript"]:
            store.record_listening(question["id"], "introduction", question["introductionScript"], "voz:1")
        store.approve(question["id"])
        self.api._generated = {
            "position": "aurora", "question": question["id"], "audio": {"narration": vorbis_stub() + b"nova"},
        }
        self.assertNotIn("error", self.api.apply_preview("aurora", question["id"]))

        aurora = self.item(self.api.fix_list(), "aurora")
        self.assertEqual(aurora["installed"], "question")
        self.assertEqual(aurora["correction"]["status"], "approved")
        self.assertEqual(self.api.fix_list()["ready"], ["aurora"])
        self.assertNotIn("error", self.api.fix_apply(["aurora"]))
        self.assertEqual(self.item(self.api.fix_list(), "aurora")["installed"], "correction")
        self.assertEqual(self.snapshot()[self.tree.relative(self.tree.narration_audio("aurora"))],
                         self.pristine[self.tree.relative(self.tree.narration_audio("aurora"))])

        self.assertNotIn("error", self.api.restore_originals())
        self.assertEqual(self.snapshot(), self.pristine)

    def test_corrections_are_not_offered_to_the_shuffle(self):
        correction = self.approve(self.fix("aurora", options={2: "Onze"}))
        self.assertEqual(self.api.get_shuffle_choices()["questions"], [])
        self.assertIn("aprovada", self.api.preview_question("aurora", correction["id"])["error"])

    def test_nothing_to_apply_or_undo(self):
        self.assertIn("Nenhuma correção", self.api.fix_apply()["error"])
        self.assertIn("Nenhuma das posições", self.api.fix_undo(["aurora"])["error"])
        self.fix("aurora", options={2: "Onze"})
        self.assertIn("Nenhuma correção", self.api.fix_apply()["error"])
        self.assertEqual(self.snapshot(), self.pristine)

    def test_without_an_installation(self):
        self.api._inventory = None
        self.assertIn("Leia a instalação", self.api.fix_list()["error"])
