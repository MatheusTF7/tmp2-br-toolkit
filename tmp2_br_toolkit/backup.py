"""Keep immutable copies of the original installation files before the first write.

Each installation gets its own store. Originals are kept by content hash and marked read-only,
and a manifest maps each installation path to the hash of its original. A file that is already
in the manifest is never captured again, so a modified file can never replace its original.
"""

import json
import os
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from .installation_state import default_state_path
from .inventory import listed_file
from .local_question_reader import FileRef
from .safe_files import atomic_write, sha256

MANIFEST_VERSION = 1


class BackupError(RuntimeError):
    pass


class DivergedError(BackupError):
    """Installation files are not in the state the operation expected."""

    def __init__(self, message: str, paths: list[str]):
        super().__init__(f"{message} {', '.join(paths)}")
        self.paths = paths


def default_backup_root() -> Path:
    return default_state_path().parent / "backups"


def installation_key(root: Path) -> str:
    return sha256(os.path.normcase(str(root.resolve())).encode("utf-8"))[:16]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class BackupStore:
    def __init__(self, directory: Path, root: Path):
        self.directory = directory
        self.root = root.resolve()
        self._manifest = self._load_manifest()

    @classmethod
    def for_installation(cls, root: Path, backups_root: Path | None = None) -> "BackupStore":
        base = backups_root if backups_root is not None else default_backup_root()
        return cls(base / installation_key(root), root)

    @property
    def manifest_path(self) -> Path:
        return self.directory / "manifest.json"

    def _object(self, digest: str) -> Path:
        return self.directory / "objects" / digest

    def _load_manifest(self) -> dict:
        try:
            manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"version": MANIFEST_VERSION, "root": str(self.root), "created": None, "files": {}}
        except (OSError, ValueError) as error:
            raise BackupError("O manifesto dos originais está ilegível.") from error
        if manifest.get("version") != MANIFEST_VERSION or not isinstance(manifest.get("files"), dict):
            raise BackupError("O manifesto dos originais tem um formato desconhecido.")
        if os.path.normcase(manifest.get("root", "")) != os.path.normcase(str(self.root)):
            raise BackupError("Os originais guardados pertencem a outra instalação.")
        return manifest

    def _save_manifest(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        data = json.dumps(self._manifest, ensure_ascii=False, indent=2).encode("utf-8")
        atomic_write(self.manifest_path, data)

    def _read_installed(self, path: str) -> bytes:
        return listed_file(self.root, {path}, path).read_bytes()

    def rebase(self, paths: list[str]) -> Path:
        """Forget the originals of ``paths``: their current version becomes the next capture.

        The previous manifest is archived first, and stored objects are kept, so nothing that
        was ever captured is deleted.
        """
        archive = self.directory / "baselines" / f"manifest-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}.json"
        archive.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(archive, json.dumps(self._manifest, ensure_ascii=False, indent=2).encode("utf-8"), read_only=True)
        for path in paths:
            self._manifest["files"].pop(path, None)
        self._save_manifest()
        return archive

    def originals(self) -> dict[str, str]:
        return {path: entry["sha256"] for path, entry in self._manifest["files"].items()}

    def capture(self, refs: Iterable[FileRef]) -> list[str]:
        """Store the originals of files not captured yet; all of them or none."""
        known = self._manifest["files"]
        pending = {}
        for ref in refs:
            if ref.path in known or ref.path in pending:
                continue
            data = self._read_installed(ref.path)
            pending[ref.path] = (ref.sha256, data)

        diverged = sorted(path for path, (expected, data) in pending.items() if sha256(data) != expected)
        if diverged:
            raise DivergedError("Arquivos mudaram desde a leitura. Atualize o inventário:", diverged)
        if not pending:
            return []

        for data in {digest: data for digest, data in pending.values()}.values():
            self.stash(data)

        captured_at = _now()
        self._manifest["created"] = self._manifest["created"] or captured_at
        for path, (digest, data) in pending.items():
            known[path] = {"sha256": digest, "size": len(data), "capturedAt": captured_at}
        self._save_manifest()
        return sorted(pending)

    def stash(self, data: bytes) -> str:
        """Keep any file state by content, read-only, and return its hash."""
        digest = sha256(data)
        target = self._object(digest)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or sha256(target.read_bytes()) != digest:
            atomic_write(target, data, read_only=True)
        if sha256(target.read_bytes()) != digest:
            raise BackupError("A cópia guardada não confere com o arquivo lido.")
        return digest

    def read_object(self, digest: str) -> bytes:
        try:
            data = self._object(digest).read_bytes()
        except OSError as error:
            raise BackupError("Uma cópia guardada está ausente.") from error
        if sha256(data) != digest:
            raise BackupError("Uma cópia guardada foi alterada.")
        return data

    def verify(self, paths: Iterable[str] | None = None) -> list[str]:
        """List captured paths whose stored original is missing or altered."""
        problems = []
        for path in sorted(paths if paths is not None else self._manifest["files"]):
            entry = self._manifest["files"].get(path)
            try:
                if entry is None or sha256(self._object(entry["sha256"]).read_bytes()) != entry["sha256"]:
                    problems.append(path)
            except OSError:
                problems.append(path)
        return problems

    def read_original(self, path: str) -> bytes:
        entry = self._manifest["files"].get(path)
        if entry is None:
            raise BackupError(f"Não há original guardado para {path}.")
        try:
            data = self._object(entry["sha256"]).read_bytes()
        except OSError as error:
            raise BackupError(f"O original de {path} está ausente.") from error
        if sha256(data) != entry["sha256"]:
            raise BackupError(f"O original de {path} foi alterado.")
        return data

    def restore(
        self,
        expected_current: Mapping[str, str] | None = None,
        *,
        paths: Iterable[str] | None = None,
        force: bool = False,
    ) -> list[str]:
        """Put the originals back and confirm each file byte for byte.

        A file is overwritten only when it is installed as ``expected_current`` says (the last
        applied state). Files already original are skipped. Any other state stops the restore
        before anything is written, unless ``force`` is set after the user reviewed it.
        """
        expected_current = expected_current or {}
        targets = sorted(paths if paths is not None else self._manifest["files"])
        missing = [path for path in targets if path not in self._manifest["files"]]
        if missing:
            raise BackupError(f"Não há original guardado para: {', '.join(missing)}")
        damaged = self.verify(targets)
        if damaged:
            raise BackupError(f"Originais guardados danificados: {', '.join(damaged)}")

        writes, diverged = [], []
        for path in targets:
            original = self._manifest["files"][path]["sha256"]
            try:
                current = sha256(self._read_installed(path))
            except FileNotFoundError:
                current = None
            if current == original:
                continue
            if current is None or current != expected_current.get(path):
                diverged.append(path)
            writes.append(path)
        if diverged and not force:
            raise DivergedError("Arquivos em estado inesperado; revise antes de restaurar:", diverged)

        for path in writes:
            original = self.read_original(path)
            target = self.root.joinpath(*Path(path).parts)
            atomic_write(target, original)
            if target.read_bytes() != original:
                raise BackupError(f"A restauração de {path} não confere byte a byte.")
        return writes
