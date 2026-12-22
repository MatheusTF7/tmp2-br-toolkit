import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path

from tmp2_br_toolkit.audio_format import AudioFormat
from tmp2_br_toolkit.backup import BackupStore
from tmp2_br_toolkit.changeset import StaleError, audio_targets, build_changeset
from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.local_question_reader import discover_installation
from tmp2_br_toolkit.synthetic_installation import vorbis_stub, write_installation

QUESTION = {
    "id": "musica-007",
    "topic": "Música",
    "prompt": "Quantas cordas tem um violão tradicional?",
    "options": ["Quatro", "Cinco", "Seis", "Sete"],
    "correctIndex": 2,
    "narrationScript": "Conte as cordas: quantas tem um violão tradicional?",
    "introductionScript": "Afinem os instrumentos.",
}


def clip(label: bytes, sample_rate: int = 22050) -> bytes:
    return vorbis_stub(sample_rate) + label


class ChangeSetTests(unittest.TestCase):
    def setUp(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-changeset-"))
        self.addCleanup(shutil.rmtree, workspace, onexc=self.make_writable)
        self.workspace = workspace
        self.tree = write_installation(workspace / "instalacao")
        self.discovery = discover_installation(inventory_folder(self.tree.root))
        self.question = dict(QUESTION)

    @staticmethod
    def make_writable(function, target, _):
        os.chmod(target, stat.S_IREAD | stat.S_IWRITE)
        function(target)

    def snapshot(self) -> dict[str, bytes]:
        return {path: (self.tree.root / path).read_bytes() for path in inventory_folder(self.tree.root)["files"]}

    def build(self, slot_id: str, audio: dict | None = None, question: dict | None = None):
        slot = self.discovery.slot_maps[slot_id]
        if audio is None:
            audio = {name: clip(name.encode()) for name in audio_targets(slot, question or self.question)}
        return build_changeset(self.tree.root, slot, question or self.question, audio)

    def write(self, changeset):
        for change in changeset.changes:
            (self.tree.root / change.path).write_bytes(change.data)

    def position(self, slot_id: str) -> dict:
        discovery = discover_installation(inventory_folder(self.tree.root))
        return next(position for position in discovery.positions if position["id"] == slot_id)

    def test_position_with_introduction_changes_catalog_index_and_both_clips(self):
        before = self.snapshot()
        slot = self.discovery.slot_maps["cometa"]

        changeset = self.build("cometa")

        self.assertEqual(self.snapshot(), before)
        self.assertEqual(changeset.slot_id, "cometa")
        self.assertEqual(changeset.question_id, "musica-007")
        self.assertEqual(changeset.originals, slot.files)
        self.assertEqual(changeset.changes[2].data, clip(b"narration"))
        self.assertEqual(changeset.changes[3].data, clip(b"introduction"))

        self.write(changeset)
        position = self.position("cometa")
        self.assertEqual(position["prompt"], QUESTION["prompt"])
        self.assertEqual(position["narrationScript"], QUESTION["narrationScript"])
        self.assertEqual(position["options"], QUESTION["options"])
        self.assertEqual(position["correctIndex"], 2)
        self.assertEqual(position["introduction"]["script"], "Afinem os instrumentos.")
        changed = {change.path for change in changeset.changes}
        self.assertEqual({path for path, data in self.snapshot().items() if before[path] != data}, changed)

    def test_plain_position_ignores_the_question_introduction(self):
        with self.assertRaisesRegex(ValueError, "sem lugar"):
            self.build("brisa", {"narration": clip(b"n"), "introduction": clip(b"i")})
        changeset = self.build("brisa")
        self.assertEqual(len(changeset.changes), 3)
        self.write(changeset)
        self.assertNotIn("introduction", self.position("brisa"))
        with self.assertRaises(StaleError):
            self.build("brisa")

    def test_introduction_falls_back_to_the_topic(self):
        question = {key: value for key, value in QUESTION.items() if key != "introductionScript"}
        targets = audio_targets(self.discovery.slot_maps["duna"], question)
        self.assertEqual(targets["introduction"], ("Tema da próxima pergunta: Música.", AudioFormat("audio/ogg", 22050, 1)))
        self.write(self.build("duna", question=question))
        self.assertEqual(self.position("duna")["introduction"]["script"], "Tema da próxima pergunta: Música.")

    def test_requires_every_clip_in_the_position_format(self):
        with self.assertRaisesRegex(ValueError, "ausente: introduction"):
            self.build("cometa", {"narration": clip(b"n")})
        with self.assertRaisesRegex(ValueError, "formato da posição"):
            self.build("brisa", {"narration": clip(b"n", 44100)})
        with self.assertRaisesRegex(ValueError, "inválido"):
            self.build("brisa", {"narration": b"RIFF nada"})

    def test_rejects_incompatible_questions(self):
        cases = {
            "número de alternativas": {"options": ["Sim", "Não", "Talvez"]},
            "repetidas": {"options": ["Seis", "Cinco", " SEIS ", "Sete"]},
            "Gabarito": {"correctIndex": 4},
            "Enunciado": {"prompt": "   "},
            "Roteiro da narração": {"narrationScript": ""},
        }
        for message, override in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.build("brisa", {"narration": clip(b"n")}, {**QUESTION, **override})

    def test_refuses_files_changed_since_discovery(self):
        slot = self.discovery.slot_maps["cometa"]
        (self.tree.root / slot.narration.index.path).write_text('{"faixas": []}', encoding="utf-8")
        with self.assertRaises(StaleError) as raised:
            self.build("cometa")
        self.assertEqual(raised.exception.paths, [slot.narration.index.path])

    def test_accents_in_an_index_without_accents_follow_the_catalog(self):
        # The synthetic catalog keeps raw UTF-8; aurora's index has no accents of its own yet.
        changeset = self.build("aurora")
        index = next(change for change in changeset.changes if change.path.endswith("faixas.json"))
        self.assertIn("violão".encode(), index.data)
        self.assertNotIn(b"\\u00e3", index.data)

    def test_backup_and_restore_round_trip_with_the_changeset_hashes(self):
        before = self.snapshot()
        changeset = self.build("cometa")
        store = BackupStore.for_installation(self.tree.root, self.workspace / "backups")
        store.capture(changeset.originals)
        self.write(changeset)

        self.assertEqual(sorted(store.restore(changeset.applied)), sorted(changeset.applied))
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
