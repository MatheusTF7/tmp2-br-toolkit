import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tmp2_br_toolkit.apply import ApplyError, GameRunningError, Installer
from tmp2_br_toolkit.backup import DivergedError
from tmp2_br_toolkit.changeset import StaleError, audio_targets, build_changeset
from tmp2_br_toolkit.game_process import game_directories
from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.local_question_reader import discover_installation
from tmp2_br_toolkit.safe_files import atomic_write
from tmp2_br_toolkit.synthetic_installation import vorbis_stub, write_installation

QUESTION = {
    "id": "ciencia-042",
    "topic": "Ciências",
    "prompt": "Qual é o planeta mais próximo do Sol?",
    "options": ["Vênus", "Mercúrio", "Terra", "Marte"],
    "correctIndex": 1,
    "narrationScript": "Qual planeta fica mais perto do Sol?",
    "introductionScript": "Rumo ao centro do Sistema Solar.",
}
SECOND = {**QUESTION, "id": "ciencia-043", "prompt": "Qual planeta tem o dia mais longo?",
          "narrationScript": "Em que planeta o dia dura mais?", "correctIndex": 0}


class SimulatedCrash(BaseException):
    """Stands for the process dying: nothing after it runs."""


class ApplyTests(unittest.TestCase):
    def setUp(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-apply-"))
        self.addCleanup(shutil.rmtree, workspace, onexc=self.make_writable)
        self.workspace = workspace
        self.tree = write_installation(workspace / "instalacao")
        self.pristine = self.snapshot()

    @staticmethod
    def make_writable(function, target, _):
        os.chmod(target, stat.S_IREAD | stat.S_IWRITE)
        function(target)

    def installer(self, **options) -> Installer:
        options.setdefault("processes", lambda directories: [])
        options.setdefault("locks", lambda root, paths: [])
        return Installer.for_installation(self.tree.root, self.workspace / "backups", **options)

    def snapshot(self) -> dict[str, bytes]:
        return {path: (self.tree.root / path).read_bytes() for path in inventory_folder(self.tree.root)["files"]}

    def changeset(self, slot_id: str, question: dict = QUESTION):
        slot = discover_installation(inventory_folder(self.tree.root)).slot_maps[slot_id]
        audio = {name: vorbis_stub() + question["id"].encode() + name.encode() for name in audio_targets(slot, question)}
        return build_changeset(self.tree.root, slot, question, audio)

    def position(self, slot_id: str) -> dict:
        discovery = discover_installation(inventory_folder(self.tree.root))
        return next(position for position in discovery.positions if position["id"] == slot_id)

    def failing_writer(self, fail_at: int, error: BaseException, *, partial: bool = True):
        calls = []

        def writer(path, data):
            calls.append(path)
            if len(calls) == fail_at:
                if partial:
                    path.write_bytes(data[: len(data) // 2])
                raise error
            atomic_write(path, data)

        return writer

    def test_apply_writes_the_question_and_records_the_applied_state(self):
        installer = self.installer()
        changeset = self.changeset("cometa")

        result = installer.apply(changeset)

        self.assertEqual(result["files"], [change.path for change in changeset.changes])
        self.assertEqual(self.position("cometa")["prompt"], QUESTION["prompt"])
        self.assertEqual(installer.applied(), changeset.applied)
        self.assertEqual(installer.state()["slots"]["cometa"]["question"], "ciencia-042")
        self.assertIsNone(installer.pending_journal())
        self.assertEqual(installer.store.originals(), {ref.path: ref.sha256 for ref in changeset.originals})

    def test_restore_brings_back_every_original_byte_for_byte(self):
        installer = self.installer()
        installer.apply(self.changeset("cometa"))
        installer.apply(self.changeset("brisa", SECOND))

        restored = installer.restore()

        self.assertIn(self.tree.relative(self.tree.catalog), restored)
        self.assertEqual(self.snapshot(), self.pristine)
        self.assertEqual(installer.applied(), {})
        self.assertEqual(installer.state()["slots"], {})
        self.assertEqual([entry["action"] for entry in installer.state()["log"]], ["apply", "apply", "restore"])

    def test_second_apply_keeps_the_first_and_shares_the_catalog(self):
        installer = self.installer()
        installer.apply(self.changeset("cometa"))
        installer.apply(self.changeset("brisa", SECOND))
        self.assertEqual(self.position("cometa")["prompt"], QUESTION["prompt"])
        self.assertEqual(self.position("brisa")["prompt"], SECOND["prompt"])
        self.assertEqual(set(installer.state()["slots"]), {"cometa", "brisa"})

    def test_refuses_while_the_game_is_running_or_files_are_in_use(self):
        changeset = self.changeset("cometa")
        running = self.installer(processes=lambda directories: ["Jogo.exe"])
        with self.assertRaisesRegex(GameRunningError, "Feche o jogo"):
            running.apply(changeset)
        busy = self.installer(locks=lambda root, paths: paths[:1])
        with self.assertRaisesRegex(GameRunningError, "em uso"):
            busy.apply(changeset)
        self.assertEqual(self.snapshot(), self.pristine)
        self.assertEqual(running.store.originals(), {})

    def test_looks_for_the_game_in_its_folder_and_in_the_bundle_launcher_folder(self):
        package = self.workspace / "pacote"
        game = package / "jogos" / "tmp2"
        game.mkdir(parents=True)
        (package / "Pacote.exe").write_bytes(b"MZ")
        (package / "jogos" / "outro.exe").write_bytes(b"MZ")
        self.assertEqual(game_directories(game), [game.resolve(), (package / "jogos" / "outro.exe").resolve()])
        (package / "jogos" / "outro.exe").unlink()
        self.assertEqual(game_directories(game), [game.resolve(), (package / "Pacote.exe").resolve()])

    def test_refuses_a_stale_changeset(self):
        installer = self.installer()
        first, stale = self.changeset("cometa"), self.changeset("brisa", SECOND)
        installer.apply(first)
        with self.assertRaises(StaleError):
            installer.apply(stale)

    def test_failure_while_writing_undoes_every_file(self):
        installer = self.installer(writer=self.failing_writer(3, OSError("disco cheio")))
        with self.assertRaisesRegex(ApplyError, "desfeita"):
            installer.apply(self.changeset("cometa"))
        self.assertEqual(self.snapshot(), self.pristine)
        self.assertIsNone(installer.pending_journal())
        self.assertEqual(installer.applied(), {})

    def test_failure_on_a_later_apply_returns_to_the_previous_applied_state(self):
        self.installer().apply(self.changeset("cometa"))
        applied = self.snapshot()
        installer = self.installer(writer=self.failing_writer(2, OSError("arquivo travado")))
        with self.assertRaises(ApplyError):
            installer.apply(self.changeset("brisa", SECOND))
        self.assertEqual(self.snapshot(), applied)
        self.assertEqual(set(installer.state()["slots"]), {"cometa"})

    def test_interrupted_apply_is_undone_when_the_toolkit_reopens(self):
        # Atomic writes mean a crash leaves each file either before or after, never half written.
        installer = self.installer(writer=self.failing_writer(2, SimulatedCrash(), partial=False))
        changeset = self.changeset("cometa")
        with patch.object(Installer, "_roll_back", side_effect=SimulatedCrash), self.assertRaises(SimulatedCrash):
            installer.apply(changeset)
        leftover = self.tree.slot_dir("cometa") / ".faixas.json.0000.tmp"
        leftover.write_bytes(b"resto")

        reopened = self.installer()
        self.assertEqual(reopened.pending_journal()["slots"], {"cometa": "ciencia-042"})
        with self.assertRaisesRegex(ApplyError, "interrompida"):
            reopened.apply(changeset)
        with self.assertRaisesRegex(ApplyError, "interrompida"):
            reopened.restore()

        result = reopened.recover()

        self.assertEqual(result["result"], "rolled_back")
        self.assertEqual(self.snapshot(), self.pristine)
        self.assertFalse(leftover.exists())
        self.assertIsNone(reopened.pending_journal())
        self.assertEqual(reopened.state()["log"][-1]["action"], "recover-undo")

    def test_apply_interrupted_after_every_write_is_completed_on_recovery(self):
        installer = self.installer()
        with patch.object(Installer, "_finish", side_effect=SimulatedCrash), self.assertRaises(SimulatedCrash):
            installer.apply(self.changeset("cometa"))

        result = self.installer().recover()

        self.assertEqual(result["result"], "completed")
        self.assertEqual(self.installer().state()["slots"]["cometa"]["question"], "ciencia-042")
        self.assertEqual(self.position("cometa")["prompt"], QUESTION["prompt"])

    def test_recovery_with_unexpected_files_needs_review(self):
        installer = self.installer(writer=self.failing_writer(1, SimulatedCrash(), partial=False))
        changeset = self.changeset("cometa")
        with patch.object(Installer, "_roll_back", side_effect=SimulatedCrash), self.assertRaises(SimulatedCrash):
            installer.apply(changeset)
        (self.tree.root / changeset.changes[1].path).write_text('{"faixas": []}', encoding="utf-8")

        with self.assertRaises(DivergedError):
            self.installer().recover()
        self.assertEqual(self.installer().recover(force=True)["result"], "rolled_back")
        self.assertEqual(self.snapshot(), self.pristine)

    def test_game_update_after_apply_blocks_new_applies_and_restore(self):
        installer = self.installer()
        changeset = self.changeset("cometa")
        installer.apply(changeset)
        index = self.tree.root / changeset.changes[1].path
        index.write_bytes(index.read_bytes() + b"\n")

        with self.assertRaisesRegex(DivergedError, "fora da toolkit"):
            installer.apply(self.changeset("cometa", SECOND))
        with self.assertRaises(DivergedError):
            installer.restore()

        installer.restore(force=True)
        self.assertEqual(self.snapshot(), self.pristine)


if __name__ == "__main__":
    unittest.main()
