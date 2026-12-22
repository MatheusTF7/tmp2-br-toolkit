import os
import shutil
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_drafts import FakeServer, answer, question

from tmp2_br_toolkit.apply import Installer
from tmp2_br_toolkit.desktop import InstallationApi
from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.store import LibraryError, LibraryStore
from tmp2_br_toolkit.synthetic_installation import vorbis_stub, write_installation


def content(prompt, **extra):
    return {"prompt": prompt, "options": ["Um", "Dois", "Três", "Quatro"], "correctIndex": 0, "narrationScript": prompt, **extra}


class BulkTests(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="toolkit-bulk-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.store = LibraryStore(folder / "library.sqlite")
        self.addCleanup(self.store.close)
        self.ids = [self.store.create(content(f"Pergunta {letter}?"))["id"] for letter in "ABCD"]
        ready = self.ids[0]
        self.store.set_fact_checked(ready, True)
        self.store.record_listening(ready, "narration", "Pergunta A?", "voz:1")

    def test_approve_keeps_the_ones_with_something_pending(self):
        result = self.store.bulk(self.ids, "approve")
        self.assertEqual((result["changed"], result["pending"]), (1, self.ids[1:]))
        self.assertEqual(self.store.get(self.ids[0])["status"], "approved")
        self.assertFalse(self.store.get(self.ids[0])["reviewWaived"])
        self.assertEqual(self.store.get(self.ids[1])["status"], "draft")

    def test_approve_waived_accepts_every_draft_and_says_so(self):
        result = self.store.bulk(self.ids, "approve_waived")
        self.assertEqual((result["changed"], result["pending"]), (4, []))
        items = [self.store.get(question_id) for question_id in self.ids]
        self.assertEqual({item["status"] for item in items}, {"approved"})
        self.assertEqual([item["reviewWaived"] for item in items], [False, True, True, True])
        self.assertEqual(len(self.store.list_questions(status="approved")), 4)

    def test_any_later_change_drops_the_waiver(self):
        self.store.bulk(self.ids, "approve_waived")
        edited = self.store.update(self.ids[1], {"prompt": "Pergunta B mudada?"})
        self.assertEqual((edited["status"], edited["reviewWaived"]), ("draft", False))
        reopened = self.store.reopen(self.ids[2])
        self.assertFalse(reopened["reviewWaived"])
        self.store.bulk([self.ids[3]], "archive")
        self.assertFalse(self.store.get(self.ids[3])["reviewWaived"])

    def test_archive_reopen_and_counts(self):
        self.assertEqual(self.store.bulk(self.ids, "archive")["changed"], 4)
        self.assertEqual(self.store.bulk(self.ids, "archive")["changed"], 0)
        self.assertEqual(self.store.bulk(self.ids[:2], "reopen")["changed"], 2)
        self.assertEqual(self.store.counts(), {"draft": 2, "approved": 0, "archived": 2})

    def test_errors_and_large_selections(self):
        with self.assertRaises(LibraryError):
            self.store.bulk([], "approve")
        with self.assertRaises(LibraryError):
            self.store.bulk(self.ids, "apagar")
        with self.assertRaises(LibraryError):
            self.store.bulk([*self.ids, "nao-existe"], "archive")
        many = [self.store.create(content(f"Pergunta extra número {index}?"))["id"] for index in range(620)]
        self.assertEqual(self.store.bulk(many, "approve_waived")["changed"], 620)


class FakeVoice:
    class model:
        label, key, identity = "Voz falsa", "falsa", "falsa:1"


class FakeGenerator:
    """Like NarrationGenerator: every clip lands in the audio cache."""

    def __init__(self, cache):
        self.cache = cache
        self.calls = []

    def synthesize(self, script, target):
        self.calls.append((script, target))
        return self.cache.get_or_create(script, "falsa:1", target, lambda *_: vorbis_stub() + script.encode())


class DesktopCase(unittest.TestCase):
    def setUp(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-testmode-"))
        self.addCleanup(shutil.rmtree, workspace, onexc=self.make_writable)
        self.tree = write_installation(workspace / "biblioteca" / "jogos" / "instalacao")
        self.api = InstallationApi(workspace / "app" / "installation.json")
        self.api._source = {"root": str(self.tree.root), "executable": None}
        self.api._inventory = inventory_folder(self.tree.root)
        self.addCleanup(lambda: self.api._library and self.api._library.close())
        self.generator = FakeGenerator(self.api._audio_cache)
        self.api._voices.active_model = lambda: FakeVoice()
        self.api._generator = lambda manager: self.generator
        real = InstallationApi._installer

        def installer(api):
            original = real(api)
            return Installer(original.root, original.store, processes=lambda _: [], locks=lambda *_: [])

        patcher = patch.object(InstallationApi, "_installer", installer)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def make_writable(function, target, _):
        os.chmod(target, stat.S_IREAD | stat.S_IWRITE)
        function(target)

    def snapshot(self):
        return {path: (self.tree.root / path).read_bytes() for path in inventory_folder(self.tree.root)["files"]}


class TestModeTests(DesktopCase):
    def test_one_draft_question_in_every_position_then_restore(self):
        pristine = self.snapshot()
        draft = self.api._store().create(content("Pergunta de teste para todas as posições?", topic="Teste"))
        options = self.api.test_mode_options()
        self.assertEqual(options["positions"], 4)
        self.assertEqual(next(item for item in options["questions"] if item["id"] == draft["id"])["positions"], 4)

        result = self.api.test_mode_apply(draft["id"])
        self.assertNotIn("error", result)
        status = result["status"]
        self.assertEqual(status["testMode"], {"question": draft["id"], "prompt": draft["prompt"], "positions": 4})
        # One clip per distinct script and format: the tree shares the format, so narration and introduction.
        self.assertEqual(sorted({script for script, _ in self.generator.calls}),
                         sorted({draft["narrationScript"], "Tema da próxima pergunta: Teste."}))
        self.assertEqual(len(self.generator.calls), 2)
        discovery = self.api.get_preview_positions()
        self.assertEqual({position["prompt"] for position in discovery["positions"]}, {draft["prompt"]})
        self.assertEqual(self.api._store().batches(), [])  # a test is not a batch: no history

        restored = self.api.restore_originals()
        self.assertNotIn("error", restored)
        self.assertEqual(self.snapshot(), pristine)
        self.assertIsNone(self.api.get_apply_status()["testMode"])

    def test_archived_or_incompatible_questions_are_refused(self):
        archived = self.api._store().create(content("Pergunta arquivada para o teste?"))
        self.api._store().archive(archived["id"])
        self.assertIn("arquivada", self.api.test_mode_apply(archived["id"])["error"])
        three = self.api._store().create({**content("Pergunta com três alternativas?"), "options": ["Um", "Dois", "Três"]})
        self.assertEqual(next(item for item in self.api.test_mode_options()["questions"] if item["id"] == three["id"])["positions"], 0)
        self.assertIn("número de alternativas", self.api.test_mode_apply(three["id"])["error"])


class DraftAudioTests(DesktopCase):
    def wait(self):
        for _ in range(300):
            job = self.api.drafts_job()
            if job["state"] != "running":
                return job
            time.sleep(0.02)
        self.fail("a geração não terminou")

    def test_each_draft_is_narrated_alongside_the_generation(self):
        server = FakeServer(content=answer(question("Qual é o maior rio do mundo em volume?"),
                                           question("Quantos jogadores tem um time de vôlei em quadra?")))
        self.addCleanup(server.close)
        self.api.save_draft_settings(server.url, "modelo-a")
        started = self.api.drafts_generate({"count": 2, "preset": "geek", "parallel": 2})
        self.assertTrue(started["audio"]["enabled"])
        job = self.wait()
        self.assertEqual((job["state"], len(job["created"])), ("done", 2))
        self.assertEqual((job["audio"]["total"], job["audio"]["done"], job["audio"]["failed"]), (4, 4, 0))
        target = self.api._listening_format()
        for entry in job["created"]:
            item = self.api._store().get(entry["id"])
            self.assertTrue(self.api._audio_cache.path(item["narrationScript"], "falsa:1", target).exists())
        self.assertIn("videogames", server.requests[0][1]["messages"][1]["content"])

    def generate_one(self, prompt, **options):
        server = FakeServer(content=answer(question(prompt)))
        self.addCleanup(server.close)
        self.api.save_draft_settings(server.url, "modelo-a")
        self.api.drafts_generate({"count": 1, "audio": False, **options})
        return self.wait()

    def test_auto_approve_only_when_asked(self):
        first = self.generate_one("Qual planeta tem os anéis mais visíveis?")
        self.assertEqual((first["approved"], self.api._store().get(first["created"][0]["id"])["status"]), (0, "draft"))
        job = self.generate_one("Qual metal é líquido à temperatura ambiente?", approve=True)
        self.assertEqual(job["approved"], 1)
        item = self.api._store().get(job["created"][0]["id"])
        self.assertEqual((item["status"], item["reviewWaived"]), ("approved", True))
        self.assertTrue(job["created"][0]["approved"])
        # Only a real true counts: a truthy string from a careless caller does not approve.
        loose = self.generate_one("Em que fase da Lua o céu fica mais claro à noite?", approve="sim")
        self.assertEqual((loose["approved"], len(loose["created"])), (0, 1))

    def test_without_a_voice_the_drafts_still_come(self):
        server = FakeServer(content=answer(question("Qual é a cor do céu num dia limpo?")))
        self.addCleanup(server.close)
        self.api.save_draft_settings(server.url, "modelo-a")

        def no_voice():
            raise RuntimeError("Nenhuma voz ativa.")

        self.api._voices.active_model = no_voice
        started = self.api.drafts_generate({"count": 1})
        self.assertFalse(started["audio"]["enabled"])
        self.assertIn("Nenhuma voz", started["audio"]["error"])
        job = self.wait()
        self.assertEqual((job["state"], len(job["created"])), ("done", 1))

    def test_bulk_through_the_api(self):
        ids = [self.api._store().create(content(f"Pergunta via API {letter}?"))["id"] for letter in "XY"]
        result = self.api.library_bulk(ids, "approve_waived")
        self.assertEqual(result["changed"], 2)
        self.assertIn("error", self.api.library_bulk([], "approve"))


if __name__ == "__main__":
    unittest.main()
