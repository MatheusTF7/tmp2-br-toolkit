import base64
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.question_preview import (
    BUNDLED_CATALOG,
    build_preview,
    discover_positions,
    load_catalog,
)


class LocalQuestionReaderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.gettempdir()) / f"toolkit-local-{uuid4().hex}"
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)
        self.catalog = self.root / "idiomas" / "pt-BR" / "fichas.bundle"
        self.slot = self.catalog.with_suffix("") / "primeira"
        self.slot.mkdir(parents=True)
        self.prompt = "Qual é o dobro de quatro?"
        self.catalog.write_text(json.dumps({"fichas": [{
            "identificador": self.slot.name,
            "texto_exibido": self.prompt,
            "texto_falado": self.prompt,
            "alternativas": [
                {"valor": "Dez", "marcada": False},
                {"valor": "Oito", "marcada": True},
                {"valor": "Dois", "marcada": False},
                {"valor": "Quatro", "marcada": False},
            ],
        }]}), encoding="utf-8")
        self.audio = self.slot / "fala.bin"
        self.audio.write_bytes(b"OggS" + bytes(22) + b"\x01\x07\x01vorbis")
        self.links = self.slot / "indice.txt"
        self.write_links(1)

    def write_links(self, count):
        entries = [{"nome": self.audio.stem, "roteiro": self.prompt}] * count
        self.links.write_text(json.dumps({"linhas": entries}), encoding="utf-8")

    def test_resolves_a_position_without_known_file_names_or_field_names(self):
        inventory = inventory_folder(self.root)
        discovery = discover_positions(inventory)
        position = discovery["positions"][0]
        preview = build_preview(inventory, position["id"], load_catalog(BUNDLED_CATALOG)[0])
        self.assertEqual(preview["current"]["prompt"], self.prompt)
        self.assertEqual(preview["current"]["correctIndex"], 1)
        self.assertEqual(preview["current"]["audioType"], "audio/ogg")

    def test_blocks_missing_or_ambiguous_audio_link(self):
        inventory = inventory_folder(self.root)
        self.write_links(2)
        self.assertFalse(discover_positions(inventory)["positions"])
        self.write_links(1)
        self.audio.unlink()
        self.assertFalse(discover_positions(inventory)["positions"])

    def test_separates_displayed_text_narration_and_introduction(self):
        data = json.loads(self.catalog.read_text(encoding="utf-8"))
        original = data["fichas"][0]
        original["abertura"] = "  "
        record = {
            **original,
            "identificador": "segunda",
            "texto_exibido": "Quanto é oito dividido por dois?",
            "texto_falado": "Divida o número oito por dois.",
            "abertura": "Hora da matemática.",
        }
        data["fichas"].extend([record, {**record, "identificador": "sem-intro"}])
        self.catalog.write_text(json.dumps(data), encoding="utf-8")

        audio_bytes = self.audio.read_bytes()
        for label in ("segunda", "sem-intro"):
            slot = self.slot.parent / label
            slot.mkdir()
            (slot / self.audio.name).write_bytes(audio_bytes)
            links = [{"nome": self.audio.stem, "roteiro": record["texto_falado"]}]
            if label == "segunda":
                (slot / "abertura.bin").write_bytes(audio_bytes + b"intro")
                links.append({"nome": "abertura", "roteiro": record["abertura"]})
            (slot / self.links.name).write_text(json.dumps({"linhas": links}), encoding="utf-8")

        inventory = inventory_folder(self.root)
        discovery = discover_positions(inventory)
        self.assertEqual([position["id"] for position in discovery["positions"]], ["segunda", "primeira"])
        preview = build_preview(inventory, "segunda", load_catalog(BUNDLED_CATALOG)[0], discovery=discovery)
        self.assertEqual(preview["current"]["prompt"], record["texto_exibido"])
        self.assertEqual(preview["current"]["narrationScript"], record["texto_falado"])
        self.assertEqual(preview["current"]["introduction"]["script"], record["abertura"])
        self.assertEqual(base64.b64decode(preview["originalAudio"]), audio_bytes)
        self.assertEqual(base64.b64decode(preview["introductionAudio"]), audio_bytes + b"intro")
