import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tmp2_br_toolkit.question_preview import BUNDLED_CATALOG, load_catalog
from tmp2_br_toolkit.store import MIGRATIONS, LibraryError, LibraryStore, original_hash

CONTENT = {
    "topic": "Ciências",
    "prompt": "Qual é o planeta mais próximo do Sol?",
    "options": ["Vênus", "Mercúrio", "Terra", "Marte"],
    "correctIndex": 1,
    "narrationScript": "Qual planeta fica mais perto do Sol?",
}


class LibraryStoreTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(tempfile.mkdtemp(prefix="toolkit-store-"))
        self.addCleanup(shutil.rmtree, self.workspace)
        self.path = self.workspace / "library.sqlite"
        self.store = LibraryStore(self.path)
        self.addCleanup(self.store.close)

    def ready_to_approve(self, item):
        self.store.set_fact_checked(item["id"], True)
        return self.store.record_listening(item["id"], "narration", item["narrationScript"], "voz:1")

    def test_new_question_is_a_draft_with_a_stable_id(self):
        item = self.store.create(CONTENT)
        self.assertEqual(item["status"], "draft")
        self.assertEqual(item["revision"], 1)
        self.assertEqual(len(item["id"]), 36)
        self.assertEqual(item["options"], CONTENT["options"])
        self.assertIsNone(item["introductionScript"])
        self.assertEqual(item["blockers"], ["Confirme a revisão factual desta versão.", "Ouça a narração até o fim."])

    def test_rejects_invalid_content(self):
        cases = {
            "repetidas": {"options": ["Terra", " terra ", "Marte"]},
            "Gabarito": {"correctIndex": 7},
            "Enunciado": {"prompt": " "},
            "Roteiro": {"narrationScript": None},
            "duas alternativas": {"options": ["Só uma"], "correctIndex": 0},
            "Dificuldade": {"difficulty": "extrema"},
        }
        for message, override in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.store.create({**CONTENT, **override})

    def test_approval_needs_fact_check_and_listening(self):
        item = self.store.create(CONTENT)
        with self.assertRaisesRegex(LibraryError, "revisão factual"):
            self.store.approve(item["id"])
        self.store.set_fact_checked(item["id"], True)
        with self.assertRaisesRegex(LibraryError, "narração"):
            self.store.approve(item["id"])
        self.store.record_listening(item["id"], "narration", CONTENT["narrationScript"], "voz:1")
        approved = self.store.approve(item["id"])
        self.assertEqual(approved["status"], "approved")
        self.assertIsNotNone(approved["approvedAt"])

    def test_own_introduction_must_also_be_heard(self):
        item = self.store.create({**CONTENT, "introductionScript": "Rumo ao Sol."})
        item = self.ready_to_approve(item)
        self.assertEqual(item["blockers"], ["Ouça a introdução até o fim."])
        self.store.record_listening(item["id"], "introduction", "Rumo ao Sol.", "voz:1")
        self.assertEqual(self.store.approve(item["id"])["status"], "approved")

    def test_editing_creates_a_revision_and_sends_an_approved_question_back_to_draft(self):
        item = self.store.approve(self.ready_to_approve(self.store.create(CONTENT))["id"])

        edited = self.store.update(item["id"], {"prompt": "Que planeta orbita mais perto do Sol?"})

        self.assertEqual(edited["revision"], 2)
        self.assertEqual(edited["status"], "draft")
        self.assertIsNone(edited["approvedAt"])
        self.assertFalse(edited["factChecked"])
        # The speech did not change, so the earlier listening still counts.
        self.assertTrue(edited["narrationListened"])
        self.assertEqual(self.store.update(item["id"], {"prompt": "Que planeta orbita mais perto do Sol?"})["revision"], 2)

    def test_changing_the_speech_requires_listening_again(self):
        item = self.ready_to_approve(self.store.create(CONTENT))
        edited = self.store.update(item["id"], {"narrationScript": "Diga o planeta mais próximo do Sol."})
        self.assertFalse(edited["narrationListened"])

    def test_revert_restores_old_content_as_a_new_revision(self):
        item = self.store.create(CONTENT)
        self.store.update(item["id"], {"correctIndex": 2})
        reverted = self.store.revert(item["id"], 1)
        self.assertEqual(reverted["revision"], 3)
        self.assertEqual(reverted["correctIndex"], 1)
        self.assertEqual([entry["number"] for entry in self.store.revisions(item["id"])], [3, 2, 1])
        self.assertEqual(self.store.revisions(item["id"])[0]["source"], "reversão para 1")

    def test_unchecking_the_fact_check_withdraws_approval(self):
        item = self.store.approve(self.ready_to_approve(self.store.create(CONTENT))["id"])
        self.assertEqual(self.store.set_fact_checked(item["id"], False)["status"], "draft")

    def test_archive_and_reopen(self):
        item = self.store.create(CONTENT)
        self.assertEqual(self.store.archive(item["id"])["status"], "archived")
        self.assertEqual(self.store.update(item["id"], {"topic": "Astronomia"})["status"], "archived")
        self.assertEqual(self.store.reopen(item["id"])["status"], "draft")

    def test_filters_and_counts(self):
        first = self.store.create(CONTENT)
        self.store.create({**CONTENT, "prompt": "Quantas luas tem Marte?", "topic": "Astronomia", "correctIndex": 0})
        self.store.archive(first["id"])
        self.assertEqual(self.store.counts(), {"draft": 1, "approved": 0, "archived": 1})
        self.assertEqual(len(self.store.list_questions(status="draft")), 1)
        self.assertEqual(len(self.store.list_questions(topic="Ciências")), 1)
        self.assertEqual(len(self.store.list_questions(search="luas")), 1)
        self.assertEqual(self.store.topics(), ["Astronomia", "Ciências"])

    def test_import_adds_drafts_and_turns_changes_into_revisions(self):
        report = self.store.import_catalog(BUNDLED_CATALOG)
        self.assertEqual(len(report["added"]), 5)
        self.assertEqual(self.store.import_catalog(BUNDLED_CATALOG)["unchanged"], report["added"])

        catalog = json.loads(BUNDLED_CATALOG.read_text(encoding="utf-8"))
        catalog["questions"][0]["prompt"] = "Qual cidade é a capital do Ceará?"
        changed = self.workspace / "catalogo.json"
        changed.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
        report = self.store.import_catalog(changed)
        self.assertEqual(report["updated"], [catalog["questions"][0]["id"]])
        item = self.store.list_questions(search="capital do Ceará")[0]
        self.assertEqual((item["revision"], item["source"]), (2, "importação de catalogo.json"))

    def test_export_round_trips_through_the_catalog_loader(self):
        self.store.import_catalog(BUNDLED_CATALOG)
        for item in self.store.list_questions():
            self.store.record_listening(item["id"], "narration", item["narrationScript"], "voz:1")
            if item["introductionScript"]:
                self.store.record_listening(item["id"], "introduction", item["introductionScript"], "voz:1")
            self.store.set_fact_checked(item["id"], True)
            self.store.approve(item["id"])
        exported = self.workspace / "exportado.json"
        exported.write_text(json.dumps(self.store.export_catalog(), ensure_ascii=False), encoding="utf-8")
        key = lambda question: question["id"]
        self.assertEqual(sorted(load_catalog(exported), key=key), sorted(load_catalog(BUNDLED_CATALOG), key=key))
        self.assertEqual(self.store.export_catalog(("draft",))["questions"], [])

    def test_question_for_apply_uses_the_stable_id(self):
        item = self.store.create({**CONTENT, "notes": "conferido em atlas"}, external_id="ciencia-001")
        question = self.store.as_catalog_question(item["id"])
        self.assertEqual(question["id"], item["id"])
        self.assertNotIn("notes", question)
        self.assertEqual(question["correctIndex"], 1)

    def test_duplicate_external_ids_are_rejected(self):
        self.store.create(CONTENT, external_id="x")
        with self.assertRaisesRegex(LibraryError, "identificador x"):
            self.store.create({**CONTENT, "prompt": "Outra?"}, external_id="x")

    def test_finds_similar_prompts_in_the_library_and_the_installation(self):
        item = self.store.create(CONTENT)
        installed = [{"id": "p1", "prompt": "QUAL é o planeta mais próximo do sol?"}, {"id": "p2", "prompt": "Outra coisa"}]
        matches = self.store.duplicates("Qual é o planeta mais próximo do Sol ?", installed=installed)
        self.assertEqual({(match["origin"], match["id"]) for match in matches}, {("installation", "p1"), ("library", item["id"])})
        self.assertEqual(self.store.duplicates(CONTENT["prompt"], exclude_id=item["id"]), [])

    def test_survives_reopening_and_refuses_a_newer_schema(self):
        item = self.store.create(CONTENT)
        self.store.close()
        reopened = LibraryStore(self.path)
        self.assertEqual(reopened.get(item["id"])["prompt"], CONTENT["prompt"])
        reopened.close()
        db = sqlite3.connect(self.path)
        db.execute(f"PRAGMA user_version = {len(MIGRATIONS) + 1}")
        db.close()
        with self.assertRaisesRegex(LibraryError, "mais nova"):
            LibraryStore(self.path)


if __name__ == "__main__":
    unittest.main()


ORIGINAL = {
    "prompt": "Qual é a capital da Austrália?",
    "narrationScript": "Qual é a capital da Austrália?",
    "options": ["Sydney", "Camberra", "sydney ", "Perth"],
    "correctFlags": [False, True, False, False],
    "introductionScript": None,
}


class CorrectionTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(tempfile.mkdtemp(prefix="toolkit-store-"))
        self.addCleanup(shutil.rmtree, self.workspace)
        self.store = LibraryStore(self.workspace / "library.sqlite")
        self.addCleanup(self.store.close)
        self.content = {
            "prompt": ORIGINAL["prompt"],
            "options": ["Sydney", "Camberra", "Melbourne", "Perth"],
            "correctIndex": 1,
            "narrationScript": ORIGINAL["narrationScript"],
        }

    def test_correction_keeping_the_script_needs_no_listening(self):
        item = self.store.create_correction("posicao-9", ORIGINAL, self.content)
        self.assertEqual(item["correction"]["slotId"], "posicao-9")
        self.assertEqual(item["correction"]["original"], ORIGINAL)
        self.assertTrue(item["keepsNarration"])
        self.assertEqual(item["blockers"], ["Confirme a revisão factual desta versão."])
        self.store.set_fact_checked(item["id"], True)
        self.assertEqual(self.store.approve(item["id"])["status"], "approved")

    def test_changed_script_must_be_listened_to(self):
        item = self.store.create_correction("posicao-9", ORIGINAL, self.content)
        item = self.store.update(item["id"], {"narrationScript": "Qual cidade é a capital da Austrália?"})
        self.assertFalse(item["keepsNarration"])
        self.assertIn("Ouça a narração até o fim.", item["blockers"])

    def test_corrections_stay_out_of_the_question_pool(self):
        self.store.create(CONTENT)
        item = self.store.create_correction("posicao-9", ORIGINAL, self.content)
        self.assertEqual([question["prompt"] for question in self.store.list_questions()], [CONTENT["prompt"]])
        self.assertEqual(self.store.counts()["draft"], 1)
        self.assertEqual(self.store.duplicates(ORIGINAL["prompt"]), [])
        self.assertEqual([found["id"] for found in self.store.corrections()], [item["id"]])

    def test_one_correction_per_original_and_a_changed_original_is_another_question(self):
        item = self.store.create_correction("posicao-9", ORIGINAL, self.content)
        with self.assertRaisesRegex(LibraryError, "já tem uma correção"):
            self.store.create_correction("posicao-9", ORIGINAL, self.content)
        digest = item["correction"]["originalSha256"]
        self.assertEqual(self.store.correction_for("posicao-9", digest)["id"], item["id"])
        updated_game = {**ORIGINAL, "options": ["Sydney", "Camberra", "Melbourne", "Perth"]}
        self.assertIsNone(self.store.correction_for("posicao-9", original_hash(updated_game)))

    def test_correction_content_is_validated(self):
        with self.assertRaisesRegex(ValueError, "repetidas"):
            self.store.create_correction("posicao-9", ORIGINAL, {**self.content, "options": ORIGINAL["options"]})
        self.assertEqual(self.store.corrections(), [])
