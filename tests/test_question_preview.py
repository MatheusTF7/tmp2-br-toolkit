import base64
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.question_preview import (
    BUNDLED_CATALOG,
    build_preview,
    catalog_example,
    discover_positions,
    load_catalog,
)
from tmp2_br_toolkit.synthetic_installation import write_installation

try:
    import imageio_ffmpeg
except ImportError:
    imageio_ffmpeg = None


def snapshot(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


class QuestionPreviewTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(tempfile.mkdtemp(prefix="toolkit-preview-"))
        self.addCleanup(shutil.rmtree, self.workspace)
        self.tree = write_installation(self.workspace / "instalacao")
        self.inventory = inventory_folder(self.tree.root)
        self.question = load_catalog(BUNDLED_CATALOG)[0]

    def copy_catalog(self) -> Path:
        path = self.workspace / "catalogo.json"
        shutil.copyfile(BUNDLED_CATALOG, path)
        return path

    def test_preview_reads_position_and_audio_without_modifying_installation(self):
        before = snapshot(self.tree.root)

        preview = build_preview(self.inventory, "brisa", self.question)

        self.assertEqual(preview["current"]["prompt"], "Qual planeta é conhecido como planeta vermelho?")
        self.assertEqual(preview["current"]["correctIndex"], 1)
        self.assertEqual(preview["replacement"], self.question)
        self.assertNotEqual(preview["replacement"]["prompt"], preview["replacement"]["narrationScript"])
        self.assertEqual(base64.b64decode(preview["originalAudio"]), self.tree.narration_audio("brisa").read_bytes())
        self.assertNotIn("introductionAudio", preview)
        self.assertEqual(snapshot(self.tree.root), before)

    def test_preview_carries_the_introduction_audio_separately(self):
        self.tree.intro_audio("cometa").write_bytes(self.tree.audio + b"abertura")
        preview = build_preview(self.inventory, "cometa", self.question)
        self.assertEqual(preview["current"]["introduction"]["script"], "Prepare o passaporte para uma viagem rápida.")
        self.assertEqual(base64.b64decode(preview["introductionAudio"]), self.tree.audio + b"abertura")

    def test_bundled_catalog_and_visible_example_can_be_imported(self):
        bundled = load_catalog(BUNDLED_CATALOG)
        self.assertEqual(len(bundled), 5)
        self.assertTrue(all(len(question["options"]) == 4 for question in bundled))
        path = self.copy_catalog()
        path.write_text(json.dumps(catalog_example()), encoding="utf-8")
        self.assertEqual(load_catalog(path), bundled[:1])

    def test_blocked_position_cannot_be_previewed(self):
        self.tree.narration_audio("aurora").unlink()
        discovery = discover_positions(self.inventory)
        self.assertNotIn("aurora", [position["id"] for position in discovery["positions"]])
        with self.assertRaisesRegex(ValueError, "bloqueada"):
            build_preview(self.inventory, "aurora", self.question, discovery=discovery)

    def test_catalog_rejects_visually_duplicate_options(self):
        path = self.copy_catalog()
        catalog = json.loads(path.read_text(encoding="utf-8"))
        catalog["questions"][0]["options"][0]["text"] = "  FORTALEZA  "
        path.write_text(json.dumps(catalog), encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "alternativas distintas"):
            load_catalog(path)

    def test_preview_rejects_different_option_count(self):
        self.question["options"].pop()

        with self.assertRaisesRegex(ValueError, "número de alternativas"):
            build_preview(self.inventory, "brisa", self.question)

    @unittest.skipUnless(imageio_ffmpeg, "requer o codificador de requirements-desktop.txt")
    def test_demo_example_has_playable_tones_and_previews(self):
        from tmp2_br_toolkit.preview_demo import create_example

        example = self.workspace / "exemplo"
        create_example(example)
        inventory = inventory_folder(example / "instalacao")
        discovery = discover_positions(inventory)
        self.assertEqual(len(discovery["positions"]), 4)
        preview = build_preview(inventory, "duna", load_catalog(example / "catalogo.json")[0], discovery=discovery)
        self.assertGreater(len(base64.b64decode(preview["originalAudio"])), len(self.tree.audio))
        self.assertIn("introductionAudio", preview)


if __name__ == "__main__":
    unittest.main()
