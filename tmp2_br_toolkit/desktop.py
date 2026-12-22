"""Windows desktop entry point for the local toolkit."""

import base64
import json
import sqlite3
from pathlib import Path
from subprocess import SubprocessError

import webview

from .appearance import load_appearance, save_appearance
from .apply import ApplyError, GameRunningError, Installer, journal_slots
from .audio_cache import AudioCache
from .audio_format import AudioFormat
from .backup import BackupError, DivergedError
from .changeset import StaleError, build_batch, build_changeset, build_revert
from .fixes import (
    analyze,
    correction_placement,
    originals_reader,
    slot_content,
    suggestion,
)
from .game_process import game_directories
from .installation_state import default_state_path, load_state, save_state
from .inventory import (
    inventory_folder,
    inventory_installation,
    resolve_executable,
    resolve_folder,
)
from .local_question_reader import discover_installation
from .narration import VOICE_FILTER, NarrationGenerator, introduction_script
from .question_preview import BUNDLED_CATALOG, build_preview, catalog_example
from .store import LibraryStore, original_hash
from .voice_models import VoiceLibrary

DEFAULT_LISTENING_FORMAT = AudioFormat("audio/ogg", 44100, 1)


class InstallationApi:
    def __init__(self, state_path: Path | None = None):
        self._window = None
        self._state_path = state_path if state_path is not None else default_state_path()
        self._source, self._inventory = load_state(self._state_path)
        self._library = None
        self._discovery = None
        self._generated = None
        self._voices = VoiceLibrary(self._state_path.parent / "models")
        self._audio_cache = AudioCache(self._state_path.parent / "cache" / "audio", VOICE_FILTER)
        self._generators = {}

    def _generator(self, manager) -> NarrationGenerator:
        """Load each voice once per session; loading the model takes seconds."""
        key = manager.model.key
        if key not in self._generators:
            self._generators[key] = NarrationGenerator(
                manager.installed_model_path(), cache=self._audio_cache, voice_id=manager.model.identity
            )
        return self._generators[key]

    def get_appearance(self):
        return load_appearance(self._state_path.with_name("appearance.json"))

    def update_appearance(self, theme, backdrop):
        try:
            return save_appearance(self._state_path.with_name("appearance.json"), theme, backdrop)
        except (OSError, ValueError) as error:
            return {"error": str(error)}

    def get_voice_models(self):
        return self._voices.status()

    def download_voice_model(self, key):
        self._voices.model(key).start_download()
        return self.get_voice_models()

    def remove_voice_model(self, key):
        self._generators.pop(key, None)
        self._voices.remove(key)
        return self.get_voice_models()

    def select_voice_model(self, key):
        try:
            self._voices.select(key)
        except (OSError, ValueError) as error:
            return {"error": str(error)}
        return self.get_voice_models()

    def preview_voice_model(self, key):
        try:
            generator = self._generator(self._voices.model(key))
            return generator.sample()
        except (OSError, RuntimeError, ValueError) as error:
            return {"error": str(error)}

    def load_installation(self):
        if self._source is None:
            return {}

        try:
            self._resolve_source()
        except (OSError, RuntimeError, ValueError):
            return {**self._source, "warning": "Local salvo indisponível. Confira o caminho ou selecione outro."}

        return {**self._source, "inventory": self._inventory}

    def _resolve_source(self):
        root = Path(self._source["root"])
        executable = self._source["executable"]
        if executable:
            executable_path = resolve_executable(root / executable)
            current_root = executable_path.parent
        else:
            executable_path = None
            current_root = resolve_folder(root)
        if current_root != root:
            raise ValueError("A pasta mudou de destino. Selecione a instalação novamente.")
        return root, executable_path

    def _persist(self):
        try:
            save_state(self._state_path, self._source, self._inventory)
        except OSError:
            return {"warning": "Não foi possível salvar a seleção e o cache neste computador."}
        return {}

    def _select(self, folder: Path, executable: str | None):
        source = {"root": str(folder), "executable": executable}
        if source != self._source:
            self._inventory = None
            self._forget_discovery()
        self._source = source
        return {**source, "inventory": self._inventory, **self._persist()}

    def choose_executable(self):
        paths = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=("Executáveis (*.exe)",)
        )
        if not paths:
            return {"cancelled": True}

        try:
            executable = resolve_executable(Path(paths[0]))
        except (OSError, RuntimeError, ValueError) as error:
            return {"error": str(error)}

        return self._select(executable.parent, executable.name)

    def choose_folder(self):
        paths = self._window.create_file_dialog(
            webview.FileDialog.FOLDER, directory=self._source["root"] if self._source else ""
        )
        if not paths:
            return {"cancelled": True}

        try:
            folder = resolve_folder(Path(paths[0]))
        except (OSError, RuntimeError, ValueError) as error:
            return {"error": str(error)}

        return self._select(folder, None)

    def scan_installation(self):
        if self._source is None:
            return {"error": "Selecione a pasta do jogo ou um executável."}

        try:
            root, executable = self._resolve_source()
            self._inventory = (
                inventory_installation(executable) if executable else inventory_folder(root)
            )
            self._forget_discovery()
        except (OSError, ValueError, RuntimeError) as error:
            return {"error": str(error)}

        return {**self._inventory, **self._persist()}

    def get_catalog_example(self):
        try:
            return {"example": catalog_example()}
        except (OSError, TypeError, ValueError) as error:
            return {"error": str(error)}

    # Library ---------------------------------------------------------------------------------

    def _store(self) -> LibraryStore:
        if self._library is None:
            self._library = LibraryStore(self._state_path.parent / "library.sqlite")
        return self._library

    def _library_call(self, action):
        try:
            return action()
        except (OSError, TypeError, ValueError, RuntimeError, sqlite3.Error) as error:
            return {"error": str(error)}

    def library_list(self, status=None, topic=None, search=None):
        def listing():
            store = self._store()
            questions = store.list_questions(status=status or None, topic=topic or None, search=search or None)
            return {"questions": questions, "counts": store.counts(), "topics": store.topics()}

        return self._library_call(listing)

    def _library_item(self, question_id):
        store = self._store()
        return {"question": store.get(question_id), "revisions": store.revisions(question_id)}

    def library_get(self, question_id):
        return self._library_call(lambda: self._library_item(question_id))

    def library_save(self, question_id, content):
        def save():
            store = self._store()
            item = store.update(question_id, content) if question_id else store.create(content)
            return self._library_item(item["id"])

        return self._library_call(save)

    def library_duplicates(self, prompt, question_id=None):
        def duplicates():
            installed = self.get_preview_positions()["positions"] if self._inventory else []
            return {"matches": self._store().duplicates(prompt, exclude_id=question_id or None, installed=installed)}

        return self._library_call(duplicates)

    def _change(self, question_id, method, *args):
        def change():
            getattr(self._store(), method)(question_id, *args)
            return self._library_item(question_id)

        return self._library_call(change)

    def library_fact_check(self, question_id, checked):
        return self._change(question_id, "set_fact_checked", bool(checked))

    def library_approve(self, question_id):
        return self._change(question_id, "approve")

    def library_archive(self, question_id):
        return self._change(question_id, "archive")

    def library_reopen(self, question_id):
        return self._change(question_id, "reopen")

    def library_revert(self, question_id, number):
        return self._change(question_id, "revert", int(number))

    def _import_catalog(self, path: Path):
        return self._library_call(lambda: {"report": self._store().import_catalog(path)})

    def library_import(self):
        paths = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=("Catálogo JSON (*.json)",))
        if not paths:
            return {"cancelled": True}
        return self._import_catalog(Path(paths[0]))

    def library_import_bundled(self):
        return self._import_catalog(BUNDLED_CATALOG)

    def library_export(self):
        catalog = self._library_call(lambda: self._store().export_catalog())
        if "error" in catalog:
            return catalog
        if not catalog["questions"]:
            return {"error": "Nenhuma pergunta aprovada para exportar."}
        path = self._window.create_file_dialog(
            webview.FileDialog.SAVE, save_filename="catalogo-aprovado.json", file_types=("Catálogo JSON (*.json)",)
        )
        if not path:
            return {"cancelled": True}
        target = Path(path if isinstance(path, str) else path[0])
        try:
            target.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError as error:
            return {"error": str(error)}
        return {"exported": len(catalog["questions"]), "file": target.name}

    def _listening_format(self) -> AudioFormat:
        """Listen in the installation's format when known, so the same clip is reused on apply."""
        if self._discovery is not None and self._discovery.slot_maps:
            return next(iter(self._discovery.slot_maps.values())).narration.format
        return DEFAULT_LISTENING_FORMAT

    def library_generate_audio(self, question_id):
        try:
            item = self._store().get(question_id)
            question = self._store().as_catalog_question(question_id)
            voice = self._voices.active_model()
            generator = self._generator(voice)
            target = self._listening_format()
            slot = self._discovery.slot_maps.get(item["correction"]["slotId"]) if "correction" in item and self._discovery else None
            if slot is not None:
                target = slot.narration.format
            scripts = {}
            if not item.get("keepsNarration"):
                scripts["narration"] = question["narrationScript"]
            if question.get("introductionScript") and not item.get("keepsIntroduction"):
                scripts["introduction"] = question["introductionScript"]
            if not scripts:
                raise ValueError("A correção mantém os áudios originais do jogo. Não há o que gerar.")
            clips = {}
            for role, script in scripts.items():
                generator.synthesize(script, target)
                path = self._audio_cache.path(script, voice.model.identity, target)
                clips[role] = {"script": script, "url": path.as_uri()}
        except (OSError, RuntimeError, ValueError, SubprocessError, sqlite3.Error) as error:
            return {"error": str(error)}
        return {"clips": clips, "voice": voice.model.label}

    def library_record_listening(self, question_id, role, script):
        def record():
            store = self._store()
            current = store.get(question_id)
            expected = current["narrationScript"] if role == "narration" else current["introductionScript"]
            if script != expected:
                raise ValueError("A pergunta mudou depois de gerar o áudio. Gere e ouça de novo.")
            store.record_listening(question_id, role, script, self._voices.active_model().model.identity)
            return self._library_item(question_id)

        return self._library_call(record)

    def _approved_question(self, question_id):
        try:
            item = self._store().get(question_id)
        except (ValueError, sqlite3.Error):
            return None
        if item["status"] != "approved" or "correction" in item:
            return None
        return self._store().as_catalog_question(question_id)

    def get_shuffle_choices(self):
        def choices():
            approved = self._store().list_questions(status="approved")
            questions = [self._store().as_catalog_question(item["id"]) for item in approved]
            return {"questions": questions, **self.get_preview_positions()}

        return self._library_call(choices)

    def get_preview_positions(self):
        if self._inventory is None:
            return {"positions": [], "blocked": []}

        try:
            self._resolve_source()
        except (OSError, RuntimeError, ValueError):
            return {"positions": [], "blocked": []}
        if self._discovery is None:
            self._discovery = discover_installation(self._inventory)
        return self._discovery.to_json()

    def _forget_discovery(self):
        self._discovery = None
        self._generated = None

    def preview_question(self, position_id, question_id):
        question = self._approved_question(question_id)
        if question is None:
            return {"error": "Selecione uma pergunta aprovada na Biblioteca."}
        if self._inventory is None:
            return {"error": "Leia a instalação para comparar com uma posição."}

        try:
            self._resolve_source()
            preview = build_preview(
                self._inventory, position_id, question, discovery=self.get_preview_positions()
            )
        except (OSError, RuntimeError, ValueError) as error:
            return {"error": str(error)}
        if preview["current"].get("introduction"):
            preview["replacementIntroductionScript"] = introduction_script(question)
        return preview

    def generate_preview_narration(self, position_id, question_id):
        preview = self.preview_question(position_id, question_id)
        if "error" in preview:
            return preview
        try:
            voice = self._voices.active_model()
            generator = self._generator(voice)
            clips = generator.generate(preview)
        except (OSError, RuntimeError, ValueError, SubprocessError) as error:
            return {"error": str(error)}
        if position_id:
            # Applying uses exactly the clips the user generated and listened to.
            self._generated = {
                "position": position_id,
                "question": question_id,
                "audio": {name: base64.b64decode(clip["audio"]) for name, clip in clips.items()},
            }
        return {**clips, "voice": voice.model.label}

    def _installer(self) -> Installer:
        root, _ = self._resolve_source()
        return Installer.for_installation(root, self._state_path.parent / "backups")

    def _looks_like_copy(self) -> bool:
        files = self._inventory["files"] if self._inventory else []
        has_executable = any(name.casefold().endswith(".exe") for name in files)
        return not has_executable and len(game_directories(Path(self._source["root"]))) == 1

    def get_apply_status(self):
        if self._source is None or self._inventory is None:
            return {"available": False}
        try:
            installer = self._installer()
            state = installer.state()
            journal = installer.pending_journal()
            originals = installer.store.originals()
        except (OSError, RuntimeError, ValueError) as error:
            return {"available": False, "error": str(error)}
        slots = [
            {"position": position, "question": item["question"], "appliedAt": item["appliedAt"]}
            for position, item in sorted(state["slots"].items())
        ]
        return {
            "available": True,
            "slots": slots,
            "changedFiles": len(state["files"]),
            "originals": len(originals),
            "pending": {"positions": sorted(journal_slots(journal))} if journal else None,
            "copyWarning": self._looks_like_copy(),
        }

    def _write_result(self, action):
        try:
            result = action()
        except GameRunningError as error:
            return {"error": str(error), "kind": "running"}
        except StaleError as error:
            self._forget_discovery()
            return {"error": str(error), "kind": "stale"}
        except DivergedError as error:
            return {"error": str(error), "kind": "diverged", "paths": error.paths}
        except (ApplyError, BackupError, OSError, RuntimeError, ValueError) as error:
            return {"error": str(error)}
        self._forget_discovery()
        return {"result": result, "status": self.get_apply_status()}

    def apply_preview(self, position_id, question_id):
        generated = self._generated
        if not generated or generated["position"] != position_id or generated["question"] != question_id:
            return {"error": "Gere e ouça a narração desta pergunta nesta posição antes de aplicar."}
        question = self._approved_question(question_id)
        if question is None or self._inventory is None:
            return {"error": "A pergunta precisa estar aprovada e a instalação precisa estar lida."}

        def apply():
            installer = self._installer()
            self.get_preview_positions()
            slot = self._discovery.slot_maps.get(position_id)
            if slot is None:
                raise ValueError("A posição selecionada está bloqueada ou indisponível.")
            changeset = build_changeset(installer.root, slot, question, generated["audio"])
            return installer.apply(changeset)

        return self._write_result(apply)

    # Fix Questions -----------------------------------------------------------------------------

    def _fix_context(self):
        """Installer, discovery and a reader of original file bytes; requires a read installation."""
        if self._inventory is None:
            raise ValueError("Leia a instalação para procurar problemas nas perguntas.")
        installer = self._installer()
        self.get_preview_positions()
        if self._discovery is None:
            raise ValueError("Instalação indisponível.")
        original = originals_reader(installer.root, installer.store.originals(), installer.store.read_original)
        return installer, self._discovery, original

    def _fix_entry(self, finding, corrections, installed):
        digest = original_hash(finding["original"])
        correction = corrections.get((finding["position"], digest))
        occupant = installed.get(finding["position"], {}).get("question")
        state = "original"
        if occupant:
            state = "correction" if correction and occupant == correction["id"] else "question"
        return {
            **finding,
            "correction": correction,
            "installed": state,
            "severity": max((item["severity"] for item in finding["issues"]), key=("info", "warning", "error").index, default=None),
        }

    def fix_list(self):
        def listing():
            installer, discovery, original = self._fix_context()
            store = self._store()
            corrections = {(item["correction"]["slotId"], item["correction"]["originalSha256"]): item for item in store.corrections()}
            installed = installer.state()["slots"]
            entries = [self._fix_entry(finding, corrections, installed) for finding in analyze(discovery, original)]
            current = {(entry["position"], entry["correction"]["correction"]["originalSha256"]) for entry in entries if entry["correction"]}
            stale = [item for key, item in corrections.items() if key not in current]
            items = [
                {
                    "position": entry["position"],
                    "prompt": entry["original"]["prompt"],
                    "issues": entry["issues"],
                    "severity": entry["severity"],
                    "installed": entry["installed"],
                    "correction": {"id": entry["correction"]["id"], "status": entry["correction"]["status"]} if entry["correction"] else None,
                }
                for entry in entries if entry["issues"] or entry["correction"]
            ]
            ready = [
                item["position"] for item in items
                if item["correction"] and item["correction"]["status"] == "approved" and item["installed"] != "correction"
            ]
            return {
                "items": items,
                "stale": [{"position": item["correction"]["slotId"], "id": item["id"], "prompt": item["prompt"]} for item in stale],
                "ready": ready,
                "blocked": discovery.blocked,
                "total": len(entries),
            }

        return self._library_call(listing)

    def _fix_finding(self, position_id):
        installer, discovery, original = self._fix_context()
        slot = discovery.slot_maps.get(position_id)
        if slot is None:
            raise ValueError("A posição está bloqueada ou não existe nesta instalação.")
        finding = next(item for item in analyze(discovery, original) if item["position"] == position_id)
        store = self._store()
        correction = store.correction_for(position_id, original_hash(finding["original"]))
        corrections = {(position_id, correction["correction"]["originalSha256"]): correction} if correction else {}
        return installer, slot, original, self._fix_entry(finding, corrections, installer.state()["slots"])

    def fix_get(self, position_id):
        def get():
            _, _, _, entry = self._fix_finding(position_id)
            correction = entry["correction"]
            return {
                **entry,
                "suggestion": suggestion(entry["original"]),
                "revisions": self._store().revisions(correction["id"]) if correction else [],
            }

        return self._library_call(get)

    def fix_save(self, position_id, content):
        def save():
            _, _, _, entry = self._fix_finding(position_id)
            store = self._store()
            fields = {**content, "introductionScript": entry["original"]["introductionScript"]}
            if entry["correction"]:
                store.update(entry["correction"]["id"], fields, source="correção")
            else:
                store.create_correction(position_id, entry["original"], fields)
            return self.fix_get(position_id)

        return self._library_call(save)

    def fix_apply(self, position_ids=None):
        """Apply approved corrections in one change set: all ready ones, or those given."""
        def apply():
            installer, discovery, original = self._fix_context()
            listing = self.fix_list()
            if "error" in listing:
                raise ValueError(listing["error"])
            chosen = listing["ready"] if not position_ids else [p for p in position_ids if p in listing["ready"]]
            if not chosen:
                raise ValueError("Nenhuma correção aprovada aguardando aplicação.")
            voices = []

            def synthesize(script, target):
                # Only a changed script needs the voice; most corrections keep the game's audio.
                if not voices:
                    voices.append(self._voices.active_model())
                return self._generator(voices[0]).synthesize(script, target)

            placements = []
            store = self._store()
            for position_id in chosen:
                slot = discovery.slot_maps[position_id]
                content = slot_content(slot, original(slot.catalog.path))
                correction = store.correction_for(position_id, original_hash(content))
                question = store.as_catalog_question(correction["id"])
                placements.append(correction_placement(slot, question, content, original, synthesize))
            return installer.apply(build_batch(installer.root, placements))

        return self._write_result(apply)

    def fix_undo(self, position_ids):
        """Put positions back to the game's original content, keeping every other change."""
        def undo():
            installer, discovery, original = self._fix_context()
            occupied = installer.state()["slots"]
            chosen = [position for position in position_ids or [] if position in occupied]
            if not chosen:
                raise ValueError("Nenhuma das posições está alterada pela toolkit.")
            missing = [position for position in chosen if position not in discovery.slot_maps]
            if missing:
                raise ValueError(f"Posições indisponíveis nesta leitura: {', '.join(missing)}.")
            slots = [discovery.slot_maps[position] for position in chosen]
            return installer.apply(build_revert(installer.root, slots, original))

        return self._write_result(undo)

    def restore_originals(self, force=False):
        return self._write_result(lambda: {"files": self._installer().restore(force=bool(force))})

    def recover_installation(self, force=False):
        return self._write_result(lambda: self._installer().recover(force=bool(force)))


def create_window(state_path: Path | None = None):
    api = InstallationApi(state_path)
    page = Path(__file__).resolve().parent / "ui" / "index.html"
    window = webview.create_window(
        "TMP2 BR Toolkit", url=page.as_uri(), js_api=api, width=960, height=720,
        min_size=(360, 440), background_color="#1d1018",
    )
    api._window = window
    return window


if __name__ == "__main__":
    create_window()
    webview.start(gui="edgechromium")
