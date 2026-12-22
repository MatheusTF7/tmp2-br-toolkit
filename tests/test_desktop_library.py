import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlparse

from tmp2_br_toolkit.desktop import InstallationApi
from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.synthetic_installation import vorbis_stub, write_installation

CONTENT = {
    "topic": "Ciências",
    "prompt": "Qual é o planeta mais próximo do Sol?",
    "options": ["Vênus", "Mercúrio", "Terra", "Marte"],
    "correctIndex": 1,
    "narrationScript": "Qual planeta fica mais perto do Sol?",
    "introductionScript": "Rumo ao centro do Sistema Solar.",
}


class FakeGenerator:
    def __init__(self, cache, voice):
        self.cache = cache
        self.voice = voice
        self.calls = 0

    def synthesize(self, script, target):
        def make(text, audio_format):
            self.calls += 1
            return vorbis_stub(audio_format.sample_rate, audio_format.channels) + text.encode()

        return self.cache.get_or_create(script, self.voice, target, make)


class DesktopLibraryTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(tempfile.mkdtemp(prefix="toolkit-library-api-"))
        self.addCleanup(shutil.rmtree, self.workspace)
        self.api = InstallationApi(self.workspace / "app" / "installation.json")
        self.addCleanup(lambda: self.api._library and self.api._library.close())
        voice = SimpleNamespace(model=SimpleNamespace(label="Voz falsa", key="falsa", identity="falsa:1"))
        self.api._voices.active_model = lambda: voice
        self.generator = FakeGenerator(self.api._audio_cache, "falsa:1")
        self.api._generator = lambda manager: self.generator

    def save(self, content=CONTENT, question_id=None):
        result = self.api.library_save(question_id, content)
        self.assertNotIn("error", result)
        return result["question"]

    def test_save_creates_then_revises_and_reports_validation_errors(self):
        item = self.save()
        self.assertEqual((item["status"], item["revision"]), ("draft", 1))
        revised = self.save({**CONTENT, "prompt": "Que planeta orbita mais perto do Sol?"}, item["id"])
        self.assertEqual(revised["revision"], 2)
        self.assertEqual(len(self.api.library_get(item["id"])["revisions"]), 2)
        self.assertIn("repetidas", self.api.library_save(None, {**CONTENT, "options": ["Terra", "terra"]})["error"])

    def test_list_filters_with_counts_and_topics(self):
        self.save()
        self.save({**CONTENT, "prompt": "Quantas luas tem Marte?", "topic": "Astronomia"})
        listing = self.api.library_list("draft", "Astronomia", "")
        self.assertEqual([item["prompt"] for item in listing["questions"]], ["Quantas luas tem Marte?"])
        self.assertEqual(listing["counts"]["draft"], 2)
        self.assertEqual(listing["topics"], ["Astronomia", "Ciências"])

    def test_generated_audio_is_served_from_the_cache_by_url(self):
        item = self.save()
        result = self.api.library_generate_audio(item["id"])
        self.assertEqual(set(result["clips"]), {"narration", "introduction"})
        path = Path(unquote(urlparse(result["clips"]["narration"]["url"]).path.lstrip("/")))
        self.assertTrue(path.read_bytes().endswith(CONTENT["narrationScript"].encode()))
        self.api.library_generate_audio(item["id"])
        self.assertEqual(self.generator.calls, 2)

    def test_full_approval_flow_through_the_api(self):
        item = self.save()
        self.assertIn("revisão factual", self.api.library_approve(item["id"])["error"])
        self.api.library_generate_audio(item["id"])
        self.api.library_fact_check(item["id"], True)
        self.api.library_record_listening(item["id"], "narration", CONTENT["narrationScript"])
        result = self.api.library_record_listening(item["id"], "introduction", CONTENT["introductionScript"])
        self.assertEqual(result["question"]["blockers"], [])
        self.assertEqual(self.api.library_approve(item["id"])["question"]["status"], "approved")
        self.assertEqual(self.api.library_archive(item["id"])["question"]["status"], "archived")
        self.assertEqual(self.api.library_reopen(item["id"])["question"]["status"], "draft")

    def test_listening_to_a_stale_script_is_refused(self):
        item = self.save()
        self.save({**CONTENT, "narrationScript": "Outro roteiro."}, item["id"])
        result = self.api.library_record_listening(item["id"], "narration", CONTENT["narrationScript"])
        self.assertIn("mudou", result["error"])

    def test_revert_through_the_api(self):
        item = self.save()
        self.save({**CONTENT, "correctIndex": 2}, item["id"])
        result = self.api.library_revert(item["id"], 1)
        self.assertEqual((result["question"]["revision"], result["question"]["correctIndex"]), (3, 1))

    def test_duplicates_include_installed_positions(self):
        tree = write_installation(self.workspace / "a" / "b" / "instalacao")
        self.api._source = {"root": str(tree.root), "executable": None}
        self.api._inventory = inventory_folder(tree.root)
        self.save()
        matches = self.api.library_duplicates("Quantas patas tem uma aranha?", None)["matches"]
        self.assertEqual([(match["origin"], match["id"]) for match in matches], [("installation", "aurora")])

    def test_listening_format_follows_the_installation(self):
        self.assertEqual(self.api._listening_format().sample_rate, 44100)
        tree = write_installation(self.workspace / "a" / "b" / "instalacao")
        self.api._source = {"root": str(tree.root), "executable": None}
        self.api._inventory = inventory_folder(tree.root)
        self.api.get_preview_positions()
        self.assertEqual(self.api._listening_format().sample_rate, 22050)

    def test_import_bundled_and_export_approved(self):
        report = self.api.library_import_bundled()["report"]
        self.assertEqual(len(report["added"]), 5)
        self.assertIn("Nenhuma", self.api.library_export()["error"])

        item = self.api.library_list(search="Ceará")["questions"][0]
        self.api.library_fact_check(item["id"], True)
        self.api.library_record_listening(item["id"], "narration", item["narrationScript"])
        if item["introductionScript"]:
            self.api.library_record_listening(item["id"], "introduction", item["introductionScript"])
        self.api.library_approve(item["id"])
        target = self.workspace / "saida.json"
        self.api._window = SimpleNamespace(create_file_dialog=lambda *args, **kwargs: str(target))
        self.assertEqual(self.api.library_export(), {"exported": 1, "file": "saida.json"})
        self.assertEqual(len(json.loads(target.read_text(encoding="utf-8"))["questions"]), 1)


if __name__ == "__main__":
    unittest.main()
