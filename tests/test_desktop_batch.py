import os
import shutil
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tmp2_br_toolkit.apply import Installer
from tmp2_br_toolkit.desktop import InstallationApi
from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.synthetic_installation import vorbis_stub, write_installation

IDENTITY = "voz:1"


class FakeGenerator:
    def __init__(self, api):
        self.api = api
        self.gate = None
        self.calls = 0

    def synthesize(self, script, target):
        if self.gate is not None:
            self.gate.wait(5)
        self.calls += 1
        return self.api._audio_cache.get_or_create(
            script, IDENTITY, target, lambda *_: vorbis_stub(target.sample_rate, target.channels) + script.encode("utf-8")
        )


class BatchCase(unittest.TestCase):
    def setUp(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-batch-"))
        self.addCleanup(shutil.rmtree, workspace, onexc=self.make_writable)
        self.tree = write_installation(workspace / "biblioteca" / "jogos" / "instalacao")
        self.pristine = self.snapshot()
        self.api = InstallationApi(workspace / "app" / "installation.json")
        self.api._source = {"root": str(self.tree.root), "executable": None}
        self.api._inventory = inventory_folder(self.tree.root)
        self.addCleanup(lambda: self.api._library and self.api._library.close())
        self.generator = FakeGenerator(self.api)
        voice = SimpleNamespace(model=SimpleNamespace(key="voz", identity=IDENTITY, label="Voz de teste"))
        self.api._voices = SimpleNamespace(active_model=lambda: voice)
        real = InstallationApi._installer

        def installer(api):
            original = real(api)
            return Installer(original.root, original.store, processes=lambda _: [], locks=lambda *_: [])

        for target, replacement in (("_installer", installer), ("_generator", lambda api, voice: self.generator)):
            patcher = patch.object(InstallationApi, target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.assertNotIn("error", self.api.library_import_bundled())
        self.store = self.api._store()
        for item in self.store.list_questions():
            self.store.set_fact_checked(item["id"], True)
            self.store.record_listening(item["id"], "narration", item["narrationScript"], IDENTITY)
            if item["introductionScript"]:
                self.store.record_listening(item["id"], "introduction", item["introductionScript"], IDENTITY)
            self.store.approve(item["id"])

    @staticmethod
    def make_writable(function, target, _):
        os.chmod(target, stat.S_IREAD | stat.S_IWRITE)
        function(target)

    def snapshot(self):
        return {path: (self.tree.root / path).read_bytes() for path in inventory_folder(self.tree.root)["files"]}

    def draw(self, **settings):
        result = self.api.shuffle_draw({"size": 3, "seed": "semente", "repeatDays": 30, "withCorrections": True, **settings})
        self.assertNotIn("error", result)
        return result

    def prepare(self, token):
        self.assertIsNone(self.api.shuffle_prepare_audio(token).get("error"))
        deadline = time.time() + 5
        while self.api.shuffle_job()["state"] == "running" and time.time() < deadline:
            time.sleep(0.01)
        return self.api.shuffle_job()

    def apply(self, preview):
        self.assertEqual(self.prepare(preview["token"])["state"], "done")
        result = self.api.shuffle_apply(preview["token"])
        self.assertNotIn("error", result)
        return result

    def installed(self):
        return {slot["position"]: slot["question"] for slot in self.api.get_apply_status()["slots"]}


class DesktopBatchTests(BatchCase):
    def test_draw_is_only_a_preview(self):
        preview = self.draw()
        self.assertEqual((preview["requested"], preview["drawn"], preview["missing"]), (3, 3, 0))
        self.assertEqual([change["kind"] for change in preview["changes"]], ["question"] * 3)
        self.assertEqual(preview["preserved"], 1)
        self.assertEqual(preview["seed"], "semente")
        self.assertGreater(preview["audio"]["pending"], 0)
        self.assertEqual(self.draw()["changes"], preview["changes"])
        self.assertEqual(self.snapshot(), self.pristine)
        self.assertEqual(self.store.batches(), [])

    def test_apply_needs_the_generated_audio_and_the_previewed_draw(self):
        preview = self.draw()
        self.assertIn("Faltam áudios", self.api.shuffle_apply(preview["token"])["error"])
        self.assertIn("Sorteie", self.api.shuffle_apply("outro")["error"])
        self.assertEqual(self.snapshot(), self.pristine)
        self.assertEqual(self.store.batches(), [])

    def test_batches_replace_each_other_and_build_the_history(self):
        first = self.draw()
        self.apply(first)
        self.assertEqual(first["audio"]["pending"], self.generator.calls)
        installed = self.installed()
        self.assertEqual(len(installed), 3)
        batches = self.store.batches()
        self.assertEqual((len(batches), batches[0]["seed"], batches[0]["kind"]), (1, "semente", "batch"))
        self.assertEqual({item["position"]: item["question"] for item in batches[0]["items"]}, installed)

        second = self.draw(size=2, seed="outra")
        entering = {change["question"]["id"] for change in second["changes"] if change["kind"] == "question"}
        self.assertFalse(entering & set(installed.values()))
        self.apply(second)
        now = self.installed()
        self.assertEqual(set(now.values()), entering)
        stats = self.store.application_stats()
        for question in installed.values():
            self.assertIsNotNone(stats[question]["lastRemovedAt"])
        for slot in set(installed) - set(now):
            for ref in self.api._installer().store.originals():
                if f"/{slot}/" in ref:
                    self.assertEqual(self.snapshot()[ref], self.pristine[ref])

        third = self.draw(size=3, seed="mais")
        self.assertEqual((third["drawn"], third["missing"], third["heldBack"]), (0, 3, 3))
        self.assertEqual(third["excluded"]["active"], 2)
        relaxed = self.draw(size=3, seed="mais", relaxRepeat=True)
        self.assertEqual(relaxed["drawn"], 3)

        self.assertNotIn("error", self.api.restore_originals())
        self.assertEqual(self.snapshot(), self.pristine)
        stats = self.store.application_stats()
        self.assertTrue(all(item["lastRemovedAt"] for item in stats.values()))
        self.assertEqual(len(self.store.batches()), 2)

    def test_deficit_when_the_batch_is_larger_than_the_positions(self):
        preview = self.draw(size=10)
        self.assertEqual((preview["drawn"], preview["missing"]), (4, 6))

    def test_question_changed_after_the_draw(self):
        preview = self.draw()
        self.prepare(preview["token"])
        changed = preview["changes"][0]["question"]["id"]
        self.store.update(changed, {"notes": "Revisada depois do sorteio."})
        self.assertIn("mudou", self.api.shuffle_apply(preview["token"])["error"])
        self.assertEqual(self.snapshot(), self.pristine)

    def test_cancel_the_audio_job(self):
        preview = self.draw()
        self.generator.gate = threading.Event()
        self.assertEqual(self.api.shuffle_prepare_audio(preview["token"])["state"], "running")
        self.assertIn("andamento", self.api.shuffle_draw({"size": 1})["error"])
        self.api.shuffle_cancel()
        self.generator.gate.set()
        deadline = time.time() + 5
        while self.api.shuffle_job()["state"] == "running" and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.api.shuffle_job()["state"], "cancelled")
        self.assertLess(self.api.shuffle_job()["done"], self.api.shuffle_job()["total"])

    def test_approved_corrections_join_the_batch(self):
        data = self.tree.read_catalog()
        layout = self.tree.layout
        options = data[layout.rows_key][0][layout.options_key]
        options[2][layout.option_text_key] = options[0][layout.option_text_key]
        self.tree.write_catalog(data)
        self.api._inventory = inventory_folder(self.tree.root)
        self.api._forget_discovery()
        suggestion = self.api.fix_get("aurora")["suggestion"]
        suggestion["options"][2] = "Onze"
        correction = self.api.fix_save("aurora", suggestion)["correction"]
        self.store.set_fact_checked(correction["id"], True)
        self.store.approve(correction["id"])

        without = self.draw(size=1, seed="b", withCorrections=False)
        self.assertNotIn("correction", {change["kind"] for change in without["changes"]})
        preview = self.draw(size=1, seed="b")
        kinds = {change["position"]: change["kind"] for change in preview["changes"]}
        self.assertIn(kinds.get("aurora"), {"correction", "question"})
        if kinds["aurora"] == "correction":
            self.assertEqual(len(kinds), 2)

        self.apply(preview)
        self.assertNotIn("error", self.api.restore_originals())
        self.assertEqual(self.snapshot()[self.tree.relative(self.tree.catalog)], self.tree.catalog.read_bytes())


class ConcurrentStartTests(unittest.TestCase):
    def test_the_first_calls_arriving_together_open_one_library(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-start-"))
        self.addCleanup(shutil.rmtree, workspace)
        api = InstallationApi(workspace / "app" / "installation.json")
        stores, errors = [], []
        barrier = threading.Barrier(8)

        def call():
            barrier.wait()
            try:
                stores.append(api._store())
            except Exception as error:  # noqa: BLE001 - any failure is the bug under test
                errors.append(error)

        threads = [threading.Thread(target=call) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.addCleanup(api._library.close)
        self.assertEqual(errors, [])
        self.assertEqual(len({id(store) for store in stores}), 1)


class HistoryTests(BatchCase):
    def items(self, batch):
        return {item["position"]: item["question"] for item in batch["items"]}

    def test_lists_batches_and_marks_the_installed_one(self):
        self.apply(self.draw(seed="um"))
        self.apply(self.draw(size=2, seed="dois"))
        batches = self.api.history_list()["batches"]
        self.assertEqual([batch["seed"] for batch in batches], ["dois", "um"])
        self.assertEqual([batch["installed"] for batch in batches], [True, False])
        item = batches[1]["items"][0]
        self.assertEqual((item["revision"], item["outdated"], item["applications"]), (1, False, 1))
        self.assertTrue(item["prompt"])

    def test_reproduce_puts_back_the_same_questions_and_revisions(self):
        self.apply(self.draw(seed="um"))
        first = self.api.history_list()["batches"][0]
        self.apply(self.draw(size=2, seed="dois"))
        edited = first["items"][0]
        old_prompt = edited["prompt"]
        self.store.update(edited["question"], {"prompt": old_prompt + " (revisada)"})

        preview = self.api.history_reproduce(first["id"])
        self.assertNotIn("error", preview)
        self.assertEqual(preview["reproduces"]["id"], first["id"])
        entering = {change["position"]: change["question"] for change in preview["changes"] if change["kind"] == "question"}
        self.assertEqual({slot: question["id"] for slot, question in entering.items()}, self.items(first))
        self.assertTrue(entering[edited["position"]]["outdated"])
        self.apply(preview)

        self.assertEqual(self.installed(), self.items(first))
        prompts = {position["id"]: position["prompt"] for position in self.api.get_preview_positions()["positions"]}
        self.assertEqual(prompts[edited["position"]], old_prompt)
        newest = self.api.history_list()["batches"][0]
        self.assertEqual((newest["seed"], newest["settings"]["reproduces"], newest["installed"]), ("um", first["id"], True))

    def test_reproduce_refuses_archived_questions_and_unknown_batches(self):
        self.apply(self.draw(seed="um"))
        batch = self.api.history_list()["batches"][0]
        self.store.archive(batch["items"][0]["question"])
        self.assertIn("arquivada", self.api.history_reproduce(batch["id"])["error"])
        self.assertIn("não encontrado", self.api.history_reproduce("nenhum")["error"])

    def test_new_baseline_after_a_game_update(self):
        self.apply(self.draw(seed="um"))
        catalog = self.tree.relative(self.tree.catalog)
        updated = self.pristine[catalog] + b"\n"
        self.tree.catalog.write_bytes(updated)
        status = self.api.get_apply_status()
        self.assertEqual(status["diverged"], [catalog])
        self.assertIn("nova linha de base", self.api.shuffle_draw({"size": 1, "seed": "dois"})["error"])

        result = self.api.new_baseline()
        self.assertNotIn("error", result)
        self.assertEqual(result["status"]["diverged"], [])
        self.assertEqual(result["status"]["slots"], [])
        self.assertEqual(self.snapshot(), {**self.pristine, catalog: updated})
        self.assertTrue(all(item["lastRemovedAt"] for item in self.store.application_stats().values()))
        self.assertIn("Nenhum arquivo mudou", self.api.new_baseline()["error"])


class RememberedRolesTests(BatchCase):
    def test_roles_are_saved_on_the_first_reading_and_keep_positions_readable(self):
        self.api.get_preview_positions()
        saved = self.api._read_roles(self.api._roles_path())
        self.assertEqual(set(saved), {"primary", "script", "prompt", "intro"})
        # Questions whose script equals the prompt in every position that told the fields apart.
        same = [item for item in self.store.list_questions() if item["prompt"] == item["narrationScript"]]
        positions = {position["id"]: position for position in self.api.get_preview_positions()["positions"]}
        divergent = [slot for slot, position in positions.items() if position["prompt"] != position["narrationScript"]]
        self.assertGreaterEqual(len(same), len(divergent))
        for slot, item in zip(divergent, same, strict=False):
            question = self.store.as_catalog_question(item["id"])
            self.api._generated = {"position": slot, "question": item["id"], "audio": {
                name: vorbis_stub() + name.encode() for name in (["narration", "introduction"] if positions[slot].get("introduction") else ["narration"])
            }}
            self.assertNotIn("error", self.api.apply_preview(slot, question["id"]))
        self.assertEqual(len(self.api.get_preview_positions()["positions"]), 4)
