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
