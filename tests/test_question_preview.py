import base64
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.preview_demo import create_example
from tmp2_br_toolkit.question_preview import (
    BUNDLED_CATALOG,
    FIXTURE_SUFFIX,
    build_preview,
    catalog_example,
    discover_positions,
    load_catalog,
)


class QuestionPreviewTests(unittest.TestCase):
    def setUp(self):
        example = Path(tempfile.gettempdir()) / f"toolkit-preview-{uuid4().hex}"
        create_example(example)
        self.addCleanup(shutil.rmtree, example)
        self.installation = example / "instalacao"
        self.catalog = example / "catalogo.json"
        self.record = self.installation / f"exemplo{FIXTURE_SUFFIX}"
        self.audio = self.installation / "midias" / "amostra.wav"

    def test_preview_resolves_grade_and_audio_without_modifying_installation(self):
        inventory = inventory_folder(self.installation)
        before = {name: (self.installation / name).read_bytes() for name in inventory["files"]}
        question = load_catalog(self.catalog)[0]

        preview = build_preview(inventory, "posicao-exemplo", question)

        self.assertEqual(preview["current"]["correctIndex"], 0)
        self.assertEqual(preview["replacement"]["correctIndex"], 1)
        self.assertEqual(preview["replacement"]["options"][1], "Fortaleza")
        self.assertNotEqual(preview["replacement"]["prompt"], preview["replacement"]["narrationScript"])
        self.assertEqual(base64.b64decode(preview["originalAudio"]), before["midias/amostra.wav"])
        self.assertEqual(
            {name: (self.installation / name).read_bytes() for name in inventory["files"]}, before
        )

    def test_bundled_catalog_and_visible_example_can_be_imported(self):
        bundled = load_catalog(BUNDLED_CATALOG)
        self.assertEqual(len(bundled), 5)
        self.assertTrue(all(len(question["options"]) == 4 for question in bundled))
        self.catalog.write_text(json.dumps(catalog_example()), encoding="utf-8")
        self.assertEqual(load_catalog(self.catalog), bundled[:1])

    def test_ambiguous_audio_links_block_preview(self):
        record = json.loads(self.record.read_text(encoding="utf-8"))
        record["voiceLinks"].append("midias/outro.wav")
        self.record.write_text(json.dumps(record), encoding="utf-8")
        inventory = inventory_folder(self.installation)

        discovery = discover_positions(inventory)
        self.assertEqual(discovery["positions"], [])
        self.assertIn("ambíguo", discovery["blocked"][0]["reason"])
        with self.assertRaisesRegex(ValueError, "bloqueada"):
            build_preview(inventory, "posicao-exemplo", load_catalog(self.catalog)[0])

    def test_duplicate_position_blocks_both_records(self):
        shutil.copyfile(self.record, self.installation / f"duplicada{FIXTURE_SUFFIX}")
        discovery = discover_positions(inventory_folder(self.installation))
        self.assertEqual(discovery["positions"], [])
        self.assertEqual(len(discovery["blocked"]), 2)

    def test_missing_required_audio_blocks_preview_even_with_cached_inventory(self):
        inventory = inventory_folder(self.installation)
        self.audio.unlink()
        question = load_catalog(self.catalog)[0]

        discovery = discover_positions(inventory)
        self.assertEqual(discovery["positions"], [])
        self.assertIn("Narração obrigatória ausente", discovery["blocked"][0]["reason"])
        with self.assertRaisesRegex(ValueError, "bloqueada"):
            build_preview(inventory, "posicao-exemplo", question)

    def test_catalog_rejects_visually_duplicate_options(self):
        catalog = json.loads(self.catalog.read_text(encoding="utf-8"))
        catalog["questions"][0]["options"][0]["text"] = "  FORTALEZA  "
        self.catalog.write_text(json.dumps(catalog), encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "alternativas distintas"):
            load_catalog(self.catalog)

    def test_preview_rejects_different_option_count(self):
        question = load_catalog(self.catalog)[0]
        question["options"].pop()

        with self.assertRaisesRegex(ValueError, "número de alternativas"):
            build_preview(inventory_folder(self.installation), "posicao-exemplo", question)
