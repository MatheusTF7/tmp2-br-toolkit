"""Persistent question library in SQLite.

Each question has a stable internal id that never changes, whatever position it later occupies
in the game. Every content change creates a new revision, so edits can be reviewed and undone.
Only approved questions are offered to the shuffle: approval needs the current revision to be
fact-checked and its narration to have been listened to.

A correction (Fix Questions) is a question tied to one installed position and to the original
content it repairs. It shares revisions, fact check and approval with ordinary questions but never
enters the shuffle pool. A spoken script left as in the original keeps the game's own audio, so
only a changed script needs to be listened to.
"""

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from uuid import uuid4

from .installation_state import default_state_path
from .question_preview import load_catalog
from .questions import CONTENT_FIELDS, find_similar, validate_content

STATUSES = ("draft", "approved", "archived")
CATALOG_FIELDS = ("topic", "prompt", "options", "correctIndex", "narrationScript", "introductionScript")

MIGRATIONS = (
    """
    CREATE TABLE questions (
        id TEXT PRIMARY KEY,
        external_id TEXT,
        status TEXT NOT NULL CHECK (status IN ('draft', 'approved', 'archived')),
        current_revision INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        approved_at TEXT
    );
    CREATE UNIQUE INDEX questions_external_id ON questions(external_id) WHERE external_id IS NOT NULL;
    CREATE TABLE revisions (
        question_id TEXT NOT NULL REFERENCES questions(id),
        number INTEGER NOT NULL,
        source TEXT NOT NULL,
        topic TEXT,
        difficulty TEXT,
        prompt TEXT NOT NULL,
        options TEXT NOT NULL,
        correct_index INTEGER NOT NULL,
        narration_script TEXT NOT NULL,
        introduction_script TEXT,
        notes TEXT,
        fact_checked_at TEXT,
        created_at TEXT NOT NULL,
        PRIMARY KEY (question_id, number)
    );
    CREATE TABLE listenings (
        question_id TEXT NOT NULL REFERENCES questions(id),
        role TEXT NOT NULL CHECK (role IN ('narration', 'introduction')),
        script_sha256 TEXT NOT NULL,
        voice TEXT NOT NULL,
        listened_at TEXT NOT NULL,
        PRIMARY KEY (question_id, role, script_sha256, voice)
    );
    """,
    """
    CREATE TABLE corrections (
        question_id TEXT PRIMARY KEY REFERENCES questions(id),
        slot_id TEXT NOT NULL,
        original_sha256 TEXT NOT NULL,
        original TEXT NOT NULL
    );
    CREATE UNIQUE INDEX corrections_original ON corrections(slot_id, original_sha256);
    """,
    """
    CREATE TABLE batches (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL CHECK (kind IN ('batch', 'test')),
        applied_at TEXT NOT NULL,
        seed TEXT,
        settings TEXT NOT NULL
    );
    CREATE TABLE batch_items (
        batch_id TEXT NOT NULL REFERENCES batches(id),
        slot_id TEXT NOT NULL,
        question_id TEXT NOT NULL REFERENCES questions(id),
        revision INTEGER NOT NULL,
        PRIMARY KEY (batch_id, slot_id)
    );
    CREATE TABLE applications (
        question_id TEXT PRIMARY KEY REFERENCES questions(id),
        count INTEGER NOT NULL,
        last_applied_at TEXT NOT NULL,
        last_removed_at TEXT
    );
    """,
    # Approved in bulk without the individual fact check and listening; cleared by any later change.
    """
    ALTER TABLE questions ADD COLUMN review_waived_at TEXT
    """,
)


def default_library_path() -> Path:
    return default_state_path().parent / "library.sqlite"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _script_hash(script: str) -> str:
    return hashlib.sha256(script.encode("utf-8")).hexdigest()


ORIGINAL_FIELDS = ("prompt", "narrationScript", "options", "correctFlags", "introductionScript")


def original_hash(original: dict) -> str:
    """Identify an installed question by its content, so a game update makes its correction stale."""
    canonical = json.dumps({field: original.get(field) for field in ORIGINAL_FIELDS}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class LibraryError(ValueError):
    pass


class LibraryStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("PRAGMA foreign_keys = ON")
            self._migrate()
        except BaseException:
            self._db.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _migrate(self) -> None:
        with self._lock:
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            if version > len(MIGRATIONS):
                raise LibraryError("A biblioteca foi criada por uma versão mais nova da toolkit.")
            for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
                self._db.execute("BEGIN")
                try:
                    for statement in filter(str.strip, script.split(";")):
                        self._db.execute(statement)
                    self._db.execute(f"PRAGMA user_version = {number}")
                    self._db.execute("COMMIT")
                except BaseException:
                    self._db.execute("ROLLBACK")
                    raise

    def _transaction(self):
        store = self

        class Transaction:
            def __enter__(self):
                store._lock.acquire()
                store._db.execute("BEGIN IMMEDIATE")
                return store._db

            def __exit__(self, kind, error, trace):
                try:
                    store._db.execute("ROLLBACK" if kind else "COMMIT")
                finally:
                    store._lock.release()

        return Transaction()

    # Reading -------------------------------------------------------------------------------

    def _revision_content(self, row) -> dict:
        return {
            "topic": row["topic"],
            "difficulty": row["difficulty"],
            "prompt": row["prompt"],
            "options": json.loads(row["options"]),
            "correctIndex": row["correct_index"],
            "narrationScript": row["narration_script"],
            "introductionScript": row["introduction_script"],
            "notes": row["notes"],
        }

    def _current_rows(self, where: str = "", params: tuple = (), *, kind: str | None = "question"):
        """Current revisions; ``kind`` limits them to ordinary questions or corrections (None: both)."""
        clauses = [where.removeprefix("WHERE ")] if where else []
        if kind == "question":
            clauses.append("c.question_id IS NULL")
        elif kind == "correction":
            clauses.append("c.question_id IS NOT NULL")
        condition = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            return self._db.execute(
                "SELECT q.*, r.source, r.topic, r.difficulty, r.prompt, r.options, r.correct_index,"
                " r.narration_script, r.introduction_script, r.notes, r.fact_checked_at,"
                " c.slot_id, c.original_sha256, c.original"
                " FROM questions q JOIN revisions r ON r.question_id = q.id AND r.number = q.current_revision"
                " LEFT JOIN corrections c ON c.question_id = q.id"
                f" {condition} ORDER BY q.updated_at DESC, q.id",
                params,
            ).fetchall()

    def _listened(self, question_id: str) -> set[tuple[str, str]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT role, script_sha256 FROM listenings WHERE question_id = ?", (question_id,)
            ).fetchall()
        return {(row["role"], row["script_sha256"]) for row in rows}

    def _summary(self, row) -> dict:
        content = self._revision_content(row)
        listened = self._listened(row["id"])
        item = {
            "id": row["id"],
            "externalId": row["external_id"],
            "status": row["status"],
            "revision": row["current_revision"],
            "source": row["source"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "approvedAt": row["approved_at"],
            "factChecked": row["fact_checked_at"] is not None,
            "reviewWaived": row["review_waived_at"] is not None,
            "narrationListened": ("narration", _script_hash(content["narrationScript"])) in listened,
            "introductionListened": bool(content["introductionScript"])
            and ("introduction", _script_hash(content["introductionScript"])) in listened,
            **content,
        }
        if row["slot_id"] is not None:
            original = json.loads(row["original"])
            item["correction"] = {"slotId": row["slot_id"], "originalSha256": row["original_sha256"], "original": original}
            item["keepsNarration"] = content["narrationScript"] == original["narrationScript"]
            item["keepsIntroduction"] = content["introductionScript"] == original.get("introductionScript")
        item["blockers"] = self._blockers(item)
        return item

    def list_questions(self, *, status: str | None = None, topic: str | None = None, search: str | None = None) -> list[dict]:
        clauses, params = [], []
        if status:
            clauses.append("q.status = ?")
            params.append(status)
        if topic:
            clauses.append("r.topic = ?")
            params.append(topic)
        if search:
            clauses.append("(r.prompt LIKE ? OR r.narration_script LIKE ? OR q.external_id LIKE ?)")
            params.extend([f"%{search}%"] * 3)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return [self._summary(row) for row in self._current_rows(where, tuple(params))]

    def get(self, question_id: str) -> dict:
        rows = self._current_rows("WHERE q.id = ?", (question_id,), kind=None)
        if not rows:
            raise LibraryError("Pergunta não encontrada na biblioteca.")
        return self._summary(rows[0])

    def revisions(self, question_id: str) -> list[dict]:
        self.get(question_id)
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM revisions WHERE question_id = ? ORDER BY number DESC", (question_id,)
            ).fetchall()
        return [
            {"number": row["number"], "source": row["source"], "createdAt": row["created_at"],
             "factChecked": row["fact_checked_at"] is not None, **self._revision_content(row)}
            for row in rows
        ]

    def topics(self) -> list[str]:
        with self._lock:
            rows = self._db.execute(
                "SELECT DISTINCT r.topic FROM questions q JOIN revisions r"
                " ON r.question_id = q.id AND r.number = q.current_revision"
                " WHERE r.topic IS NOT NULL AND q.id NOT IN (SELECT question_id FROM corrections) ORDER BY r.topic"
            ).fetchall()
        return [row[0] for row in rows]

    def counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._db.execute(
                "SELECT status, COUNT(*) FROM questions"
                " WHERE id NOT IN (SELECT question_id FROM corrections) GROUP BY status"
            ).fetchall()
        return {status: 0 for status in STATUSES} | {row[0]: row[1] for row in rows}

    def question_revision(self, question_id: str, number: int) -> dict:
        """One stored revision in the format used by preview, narration and apply."""
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM revisions WHERE question_id = ? AND number = ?", (question_id, number)
            ).fetchone()
        if row is None:
            raise LibraryError("Revisão não encontrada.")
        content = self._revision_content(row)
        question = {field: content[field] for field in CATALOG_FIELDS if content[field] is not None}
        return {"id": question_id, "revision": number, **question}

    def as_catalog_question(self, question_id: str) -> dict:
        """The question in the format used by preview, narration and apply."""
        item = self.get(question_id)
        question = {field: item[field] for field in CATALOG_FIELDS if item[field] is not None}
        return {"id": item["id"], **question}

    # Writing -------------------------------------------------------------------------------

    def _insert_revision(self, db, question_id: str, number: int, content: dict, source: str) -> None:
        db.execute(
            "INSERT INTO revisions (question_id, number, source, topic, difficulty, prompt, options, correct_index,"
            " narration_script, introduction_script, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                question_id, number, source, content["topic"], content["difficulty"], content["prompt"],
                json.dumps(content["options"], ensure_ascii=False), content["correctIndex"],
                content["narrationScript"], content["introductionScript"], content["notes"], _now(),
            ),
        )

    def create(self, content: dict, *, source: str = "manual", external_id: str | None = None) -> dict:
        content = validate_content(content)
        question_id = str(uuid4())
        now = _now()
        try:
            with self._transaction() as db:
                db.execute(
                    "INSERT INTO questions (id, external_id, status, current_revision, created_at, updated_at)"
                    " VALUES (?, ?, 'draft', 1, ?, ?)",
                    (question_id, external_id, now, now),
                )
                self._insert_revision(db, question_id, 1, content, source)
        except sqlite3.IntegrityError as error:
            raise LibraryError(f"Já existe uma pergunta com o identificador {external_id}.") from error
        return self.get(question_id)

    def update(self, question_id: str, changes: dict, *, source: str = "edição") -> dict:
        """Save a new revision when the content changes. An approved question goes back to draft."""
        current = self.get(question_id)
        content = validate_content({**{field: current[field] for field in CONTENT_FIELDS}, **changes})
        if content == {field: current[field] for field in CONTENT_FIELDS}:
            return current
        number = current["revision"] + 1
        status = "draft" if current["status"] == "approved" else current["status"]
        with self._transaction() as db:
            self._insert_revision(db, question_id, number, content, source)
            db.execute(
                "UPDATE questions SET current_revision = ?, status = ?, updated_at = ?, review_waived_at = NULL,"
                " approved_at = CASE WHEN ? = 'approved' THEN approved_at END WHERE id = ?",
                (number, status, _now(), status, question_id),
            )
        return self.get(question_id)

    def revert(self, question_id: str, number: int) -> dict:
        old = next((item for item in self.revisions(question_id) if item["number"] == number), None)
        if old is None:
            raise LibraryError("Revisão não encontrada.")
        return self.update(question_id, {field: old[field] for field in CONTENT_FIELDS}, source=f"reversão para {number}")

    def set_fact_checked(self, question_id: str, checked: bool) -> dict:
        current = self.get(question_id)
        with self._transaction() as db:
            db.execute(
                "UPDATE revisions SET fact_checked_at = ? WHERE question_id = ? AND number = ?",
                (_now() if checked else None, question_id, current["revision"]),
            )
            if not checked and current["status"] == "approved":
                db.execute("UPDATE questions SET status = 'draft', approved_at = NULL, review_waived_at = NULL WHERE id = ?",
                           (question_id,))
        return self.get(question_id)

    def record_listening(self, question_id: str, role: str, script: str, voice: str) -> dict:
        """Remember that the user played this script to the end with this voice."""
        self.get(question_id)
        with self._transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO listenings (question_id, role, script_sha256, voice, listened_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (question_id, role, _script_hash(script), voice, _now()),
            )
        return self.get(question_id)

    @staticmethod
    def _blockers(item: dict) -> list[str]:
        blockers = []
        if not item["factChecked"]:
            blockers.append("Confirme a revisão factual desta versão.")
        if not item["narrationListened"] and not item.get("keepsNarration"):
            blockers.append("Ouça a narração até o fim.")
        if item["introductionScript"] and not item["introductionListened"] and not item.get("keepsIntroduction"):
            blockers.append("Ouça a introdução até o fim.")
        return blockers

    def create_correction(self, slot_id: str, original: dict, content: dict) -> dict:
        """Start the correction of one installed question; ``original`` is its content as installed."""
        digest = original_hash(original)
        if self.correction_for(slot_id, digest) is not None:
            raise LibraryError("Esta posição já tem uma correção. Edite a existente.")
        content = validate_content({"topic": None, "difficulty": None, "notes": None, **content})
        snapshot = json.dumps({field: original.get(field) for field in ORIGINAL_FIELDS}, ensure_ascii=False)
        question_id = str(uuid4())
        now = _now()
        try:
            with self._transaction() as db:
                db.execute(
                    "INSERT INTO questions (id, status, current_revision, created_at, updated_at) VALUES (?, 'draft', 1, ?, ?)",
                    (question_id, now, now),
                )
                self._insert_revision(db, question_id, 1, content, "correção")
                db.execute(
                    "INSERT INTO corrections (question_id, slot_id, original_sha256, original) VALUES (?, ?, ?, ?)",
                    (question_id, slot_id, digest, snapshot),
                )
        except sqlite3.IntegrityError as error:
            raise LibraryError("Esta posição já tem uma correção. Edite a existente.") from error
        return self.get(question_id)

    def correction_for(self, slot_id: str, digest: str) -> dict | None:
        rows = self._current_rows("WHERE c.slot_id = ? AND c.original_sha256 = ?", (slot_id, digest), kind="correction")
        return self._summary(rows[0]) if rows else None

    def corrections(self) -> list[dict]:
        """Every correction, current or stale (its original no longer installed)."""
        return [self._summary(row) for row in self._current_rows(kind="correction")]

    # History -----------------------------------------------------------------------------------

    def record_applied(self, entered: dict[str, str], left: list[str], *, kind: str, seed: str | None = None,
                       settings: dict | None = None) -> str | None:
        """Record what an apply confirmed: questions that entered positions and those that left the game.

        Called only after the installation was written; a preview, a cancel or a failure records nothing.
        """
        now = _now()
        batch_id = str(uuid4()) if entered else None
        with self._transaction() as db:
            if batch_id:
                db.execute(
                    "INSERT INTO batches (id, kind, applied_at, seed, settings) VALUES (?, ?, ?, ?, ?)",
                    (batch_id, kind, now, seed, json.dumps(settings or {}, ensure_ascii=False)),
                )
            for slot_id, question_id in entered.items():
                revision = db.execute("SELECT current_revision FROM questions WHERE id = ?", (question_id,)).fetchone()
                if revision is None:
                    raise LibraryError("Pergunta aplicada não encontrada na biblioteca.")
                db.execute(
                    "INSERT INTO batch_items (batch_id, slot_id, question_id, revision) VALUES (?, ?, ?, ?)",
                    (batch_id, slot_id, question_id, revision[0]),
                )
                db.execute(
                    "INSERT INTO applications (question_id, count, last_applied_at) VALUES (?, 1, ?)"
                    " ON CONFLICT (question_id) DO UPDATE SET count = count + 1, last_applied_at = excluded.last_applied_at",
                    (question_id, now),
                )
            for question_id in left:
                db.execute("UPDATE applications SET last_removed_at = ? WHERE question_id = ?", (now, question_id))
        return batch_id

    def application_stats(self) -> dict[str, dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM applications").fetchall()
        return {
            row["question_id"]: {"count": row["count"], "lastAppliedAt": row["last_applied_at"], "lastRemovedAt": row["last_removed_at"]}
            for row in rows
        }

    def batches(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM batches ORDER BY applied_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
            items = self._db.execute("SELECT * FROM batch_items").fetchall()
        by_batch: dict[str, list] = {}
        for item in items:
            by_batch.setdefault(item["batch_id"], []).append(
                {"position": item["slot_id"], "question": item["question_id"], "revision": item["revision"]}
            )
        return [
            {"id": row["id"], "kind": row["kind"], "appliedAt": row["applied_at"], "seed": row["seed"],
             "settings": json.loads(row["settings"]), "items": sorted(by_batch.get(row["id"], []), key=lambda i: i["position"])}
            for row in rows
        ]

    def _set_status(self, question_id: str, status: str) -> dict:
        with self._transaction() as db:
            db.execute(
                "UPDATE questions SET status = ?, updated_at = ?, review_waived_at = NULL,"
                " approved_at = CASE WHEN ? = 'approved' THEN ? END WHERE id = ?",
                (status, _now(), status, _now(), question_id),
            )
        return self.get(question_id)

    def approve(self, question_id: str) -> dict:
        item = self.get(question_id)
        if item["blockers"]:
            raise LibraryError(" ".join(item["blockers"]))
        return self._set_status(question_id, "approved")

    def bulk(self, question_ids: list[str], action: str) -> dict:
        """Apply ``action`` to many library questions in one transaction.

        ``approve`` approves only drafts with nothing pending; ``approve_waived`` approves every draft and
        records, for those with something pending, that the individual review was waived; ``archive`` and
        ``reopen`` change the status. Returns how many changed and, for ``approve``, which ones still wait.
        """
        if action not in {"approve", "approve_waived", "archive", "reopen"}:
            raise LibraryError("Ação em lote desconhecida.")
        ids = list(dict.fromkeys(question_ids))
        if not ids:
            raise LibraryError("Selecione pelo menos uma pergunta.")
        items = {}
        for start in range(0, len(ids), 500):  # SQLite caps the number of parameters
            chunk = ids[start : start + 500]
            for row in self._current_rows(f"WHERE q.id IN ({','.join('?' * len(chunk))})", tuple(chunk)):
                items[row["id"]] = self._summary(row)
        missing = [question_id for question_id in ids if question_id not in items]
        if missing:
            raise LibraryError(f"{len(missing)} pergunta(s) não encontrada(s) na biblioteca.")
        now = _now()
        changed, pending = 0, []
        with self._transaction() as db:
            for question_id in ids:
                item = items[question_id]
                if action in {"archive", "reopen"}:
                    status = "archived" if action == "archive" else "draft"
                    if item["status"] == status:
                        continue
                    db.execute("UPDATE questions SET status = ?, approved_at = NULL, review_waived_at = NULL,"
                               " updated_at = ? WHERE id = ?", (status, now, question_id))
                else:
                    if item["status"] != "draft":
                        continue
                    if action == "approve" and item["blockers"]:
                        pending.append(question_id)
                        continue
                    waived = now if item["blockers"] else None
                    db.execute("UPDATE questions SET status = 'approved', approved_at = ?, review_waived_at = ?,"
                               " updated_at = ? WHERE id = ?", (now, waived, now, question_id))
                changed += 1
        return {"changed": changed, "pending": pending, "selected": len(ids)}

    def archive(self, question_id: str) -> dict:
        self.get(question_id)
        return self._set_status(question_id, "archived")

    def reopen(self, question_id: str) -> dict:
        self.get(question_id)
        return self._set_status(question_id, "draft")

    # Catalog files -------------------------------------------------------------------------

    def import_catalog(self, path: Path) -> dict:
        """Add new questions as drafts and turn changed ones into new revisions."""
        report = {"added": [], "updated": [], "unchanged": []}
        source = f"importação de {path.name}"
        for question in load_catalog(path):
            external_id = question["id"]
            content = {field: question.get(field) for field in CATALOG_FIELDS}
            rows = self._current_rows("WHERE q.external_id = ?", (external_id,))
            if not rows:
                self.create(content, source=source, external_id=external_id)
                report["added"].append(external_id)
                continue
            before = self._summary(rows[0])
            after = self.update(before["id"], content, source=source)
            report["updated" if after["revision"] != before["revision"] else "unchanged"].append(external_id)
        return report

    def export_catalog(self, statuses: tuple[str, ...] = ("approved",)) -> dict:
        questions = []
        for item in self.list_questions():
            if item["status"] not in statuses:
                continue
            option_ids = [chr(ord("a") + index) if index < 26 else f"o{index}" for index in range(len(item["options"]))]
            entry = {
                "id": item["externalId"] or item["id"],
                "topic": item["topic"],
                "prompt": item["prompt"],
                "options": [{"id": option_id, "text": text} for option_id, text in zip(option_ids, item["options"], strict=True)],
                "correctOptionId": option_ids[item["correctIndex"]],
                "narrationScript": item["narrationScript"],
                "introductionScript": item["introductionScript"],
                "difficulty": item["difficulty"],
                "notes": item["notes"],
            }
            questions.append({key: value for key, value in entry.items() if value is not None})
        return {"schemaVersion": 1, "locale": "pt-BR", "questions": questions}

    def duplicates(self, prompt: str, *, exclude_id: str | None = None, installed: list[dict] | None = None) -> list[dict]:
        """Library questions and installed positions whose prompt resembles ``prompt``."""
        library = [(item["id"], item["prompt"]) for item in self.list_questions() if item["id"] != exclude_id]
        matches = [{**match, "origin": "library"} for match in find_similar(prompt, library)]
        positions = [(item["id"], item["prompt"]) for item in installed or []]
        matches += [{**match, "origin": "installation"} for match in find_similar(prompt, positions)]
        return sorted(matches, key=lambda item: -item["score"])
