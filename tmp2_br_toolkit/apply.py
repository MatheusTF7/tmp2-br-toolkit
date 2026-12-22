"""Apply a ChangeSet to the installation with a journal, roll back on failure, and restore.

State lives next to the installation's backup store:
- ``journal.json`` exists only while files are being written. It lists each file's hash before
  and after, and the previous bytes are kept as read-only objects, so an interrupted apply can
  be completed or undone the next time the toolkit opens.
- ``applied.json`` records the hash each changed file should have now, which question occupies
  which position, and a log. ``restore`` expects exactly these hashes. A position put back to
  its original content (``ChangeSet.slots`` maps it to ``None``) leaves the list of positions.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from .backup import BackupError, BackupStore, DivergedError
from .changeset import ChangeSet, StaleError
from .game_process import game_directories, locked_files, running_game_processes
from .inventory import listed_file
from .safe_files import atomic_write, sha256

STATE_VERSION = 1


def journal_slots(journal: dict) -> dict[str, str | None]:
    """Positions and questions of a journal; older journals held a single position."""
    if "slots" in journal:
        return dict(journal["slots"])
    return {journal["slot"]: journal["question"]}


class ApplyError(RuntimeError):
    pass


class GameRunningError(ApplyError):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Installer:
    def __init__(
        self,
        root: Path,
        store: BackupStore,
        *,
        processes: Callable[[list[Path]], list[str]] = running_game_processes,
        locks: Callable[[Path, list[str]], list[str]] = locked_files,
        writer: Callable[[Path, bytes], None] = atomic_write,
    ):
        self.root = root.resolve()
        self.store = store
        self._processes = processes
        self._locks = locks
        self._write = writer

    @classmethod
    def for_installation(cls, root: Path, backups_root: Path | None = None, **options) -> "Installer":
        return cls(root, BackupStore.for_installation(root, backups_root), **options)

    @property
    def journal_path(self) -> Path:
        return self.store.directory / "journal.json"

    @property
    def state_path(self) -> Path:
        return self.store.directory / "applied.json"

    def _read_json(self, path: Path) -> dict | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            raise ApplyError(f"Registro local ilegível: {path.name}.") from error
        if data.get("version") != STATE_VERSION:
            raise ApplyError(f"Registro local com formato desconhecido: {path.name}.")
        return data

    def _write_json(self, path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))

    def state(self) -> dict:
        return self._read_json(self.state_path) or {"version": STATE_VERSION, "files": {}, "slots": {}, "log": []}

    def applied(self) -> dict[str, str]:
        return dict(self.state()["files"])

    def pending_journal(self) -> dict | None:
        return self._read_json(self.journal_path)

    def _current(self, path: str) -> str | None:
        try:
            return sha256(listed_file(self.root, {path}, path).read_bytes())
        except FileNotFoundError:
            return None

    def ensure_game_closed(self, paths: list[str]) -> None:
        running = self._processes(game_directories(self.root))
        if running:
            raise GameRunningError("Feche o jogo antes de continuar. Em execução: " + ", ".join(running))
        locked = self._locks(self.root, paths)
        if locked:
            raise GameRunningError("Arquivos em uso por outro programa: " + ", ".join(locked))

    def _check_known_files(self, paths: list[str]) -> None:
        """Every captured file must still be original or exactly as the toolkit left it."""
        originals = self.store.originals()
        applied = self.applied()
        diverged = sorted(
            path for path in paths
            if path in originals and self._current(path) not in {originals[path], applied.get(path)}
        )
        if diverged:
            raise DivergedError("A instalação mudou fora da toolkit (atualização do jogo?). Revise:", diverged)

    def apply(self, changeset: ChangeSet) -> dict:
        if self.pending_journal():
            raise ApplyError("Há uma aplicação interrompida. Recupere-a antes de aplicar outra.")
        paths = [change.path for change in changeset.changes]
        if not paths:
            raise ApplyError("A troca não altera nenhum arquivo.")
        self.ensure_game_closed(paths)

        stale = sorted(change.path for change in changeset.changes if self._current(change.path) != change.expected_sha256)
        if stale:
            raise StaleError(stale)
        self._check_known_files(paths)
        self.store.capture(changeset.originals)
        damaged = self.store.verify(paths)
        if damaged:
            raise BackupError(f"Originais guardados danificados: {', '.join(damaged)}")

        for change in changeset.changes:
            self.store.stash(listed_file(self.root, {change.path}, change.path).read_bytes())
        journal = {
            "version": STATE_VERSION,
            "startedAt": _now(),
            "slots": changeset.slots,
            "files": {change.path: {"before": change.expected_sha256, "after": change.sha256} for change in changeset.changes},
        }
        self._write_json(self.journal_path, journal)

        try:
            for change in changeset.changes:
                target = self.root.joinpath(*Path(change.path).parts)
                self._write(target, change.data)
                if sha256(target.read_bytes()) != change.sha256:
                    raise ApplyError(f"O arquivo gravado não confere: {change.path}.")
        except BaseException as error:
            # The toolkit itself was writing these files, so any partial state is its own.
            rolled_back = self._roll_back(journal, force=True)
            self.journal_path.unlink()
            if isinstance(error, Exception):
                raise ApplyError(f"A troca falhou e foi desfeita ({len(rolled_back)} arquivo(s)): {error}") from error
            raise

        self._finish(journal, "apply")
        return {"slots": changeset.slots, "files": paths}

    def _finish(self, journal: dict, action: str) -> None:
        state = self.state()
        for path, hashes in journal["files"].items():
            state["files"][path] = hashes["after"]
        slots = journal_slots(journal)
        for slot, question in slots.items():
            if question is None:
                state["slots"].pop(slot, None)
            else:
                state["slots"][slot] = {"question": question, "appliedAt": _now()}
        state["log"].append({"action": action, "at": _now(), "slots": slots})
        self._write_json(self.state_path, state)
        self.journal_path.unlink()

    def _clean_temporary(self, paths) -> None:
        for path in paths:
            target = self.root.joinpath(*Path(path).parts)
            for leftover in target.parent.glob(f".{target.name}.*.tmp"):
                leftover.unlink()

    def _roll_back(self, journal: dict, *, force: bool = False) -> list[str]:
        files = journal["files"]
        unexpected = sorted(
            path for path, hashes in files.items() if self._current(path) not in {hashes["before"], hashes["after"]}
        )
        if unexpected and not force:
            raise DivergedError("Arquivos em estado inesperado durante a recuperação:", unexpected)
        rolled_back = []
        for path, hashes in files.items():
            if self._current(path) == hashes["before"]:
                continue
            target = self.root.joinpath(*Path(path).parts)
            atomic_write(target, self.store.read_object(hashes["before"]))
            if sha256(target.read_bytes()) != hashes["before"]:
                raise BackupError(f"A recuperação de {path} não confere byte a byte.")
            rolled_back.append(path)
        self._clean_temporary(files)
        return sorted(rolled_back)

    def recover(self, *, force: bool = False) -> dict:
        """Finish or undo an apply that was interrupted before it was recorded."""
        journal = self.pending_journal()
        if journal is None:
            return {"result": "nothing"}
        paths = list(journal["files"])
        self.ensure_game_closed(paths)
        if all(self._current(path) == hashes["after"] for path, hashes in journal["files"].items()):
            self._clean_temporary(paths)
            self._finish(journal, "recover-complete")
            return {"result": "completed", "files": sorted(paths)}
        rolled_back = self._roll_back(journal, force=force)
        state = self.state()
        state["log"].append({"action": "recover-undo", "at": _now(), "slots": journal_slots(journal)})
        self._write_json(self.state_path, state)
        self.journal_path.unlink()
        return {"result": "rolled_back", "files": rolled_back}

    def diverged(self) -> list[str]:
        """Captured files that are neither original nor as the toolkit left them (a game update?)."""
        applied = self.applied()
        return sorted(
            path for path, original in self.store.originals().items()
            if self._current(path) not in {original, applied.get(path)}
        )

    def new_baseline(self) -> dict:
        """Adopt the game's current version after it changed outside the toolkit.

        Files the toolkit still holds as it left them go back to their originals, so no position
        mixes versions; the changed files become the new originals. The toolkit's positions are
        cleared, and the previous manifest is archived.
        """
        if self.pending_journal():
            raise ApplyError("Há uma aplicação interrompida. Recupere-a antes de criar uma nova linha de base.")
        diverged = self.diverged()
        if not diverged:
            raise ApplyError("Nenhum arquivo mudou fora da toolkit. Não é preciso uma nova linha de base.")
        originals = self.store.originals()
        self.ensure_game_closed(sorted(originals))
        state = self.state()
        kept = [path for path in originals if path not in diverged]
        restored = self.store.restore(state["files"], paths=kept) if kept else []
        archive = self.store.rebase(diverged)
        state["files"] = {}
        state["slots"] = {}
        state["log"].append({"action": "new-baseline", "at": _now(), "rebased": diverged, "restored": restored,
                             "archive": archive.name})
        self._write_json(self.state_path, state)
        return {"rebased": diverged, "restored": restored}

    def restore(self, *, force: bool = False) -> list[str]:
        """Put every original back and forget which questions were applied."""
        if self.pending_journal():
            raise ApplyError("Há uma aplicação interrompida. Recupere-a antes de restaurar.")
        state = self.state()
        paths = sorted(self.store.originals())
        self.ensure_game_closed(paths)
        restored = self.store.restore(state["files"], force=force)
        state["files"] = {}
        state["slots"] = {}
        state["log"].append({"action": "restore", "at": _now(), "files": restored, "forced": force})
        self._write_json(self.state_path, state)
        return restored
