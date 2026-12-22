"""Windows desktop entry point for the local toolkit."""

import json
import logging
import queue
import secrets
import sqlite3
import threading
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from subprocess import SubprocessError

import webview

from . import __version__
from .appearance import load_appearance, save_appearance
from .apply import ApplyError, GameRunningError, Installer, journal_slots
from .audio_cache import AudioCache
from .audio_format import AudioFormat
from .backup import BackupError, DivergedError
from .batch import CORRECTION, ORIGINAL, QUESTION, plan_batch
from .changeset import (
    Placement,
    StaleError,
    audio_targets,
    build_batch,
    build_changeset,
    build_revert,
)
from .diagnostics import report
from .drafts import (
    DraftError,
    DraftRequest,
    DraftRun,
    LocalChatProvider,
    detect_server,
    generate_drafts,
    list_models,
    load_settings,
    save_settings,
)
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
from .safe_files import atomic_write
from .shuffle import Candidate, Position, Settings, draw
from .store import LibraryStore, original_hash
from .voice_models import VoiceLibrary

DEFAULT_LISTENING_FORMAT = AudioFormat("audio/ogg", 44100, 1)
log = logging.getLogger("tmp2_br_toolkit.desktop")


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
        self._draw = None
        self._job = None
        self._job_lock = threading.Lock()
        self._draft_run = None
        self._draft_lock = threading.Lock()
        self._store_lock = threading.Lock()
        self._discovery_lock = threading.Lock()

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

    # Diagnostics ------------------------------------------------------------------------------

    def get_app_info(self):
        return {"version": __version__}

    def report_client_error(self, message, source=None, line=None):
        """Errors of the web interface, recorded in the local log."""
        log.error("Erro na interface: %s (%s:%s)", str(message)[:2000], str(source or "?")[-200:], line)
        return {"logged": True}

    def _diagnostic_facts(self) -> dict:
        facts = {}
        try:
            voice = self._voices.active_model()
            facts["Voz ativa"] = voice.model.key
        except (OSError, RuntimeError, ValueError):
            facts["Voz ativa"] = "nenhuma"
        facts["Instalação lida"] = "sim" if self._inventory is not None else "não"
        discovery = self._discovery
        if discovery is not None:
            facts["Posições"] = f"{len(discovery.slot_maps)} reconhecidas, {len(discovery.blocked)} bloqueadas"
        status = self.get_apply_status()
        if status.get("available"):
            facts["Trocas"] = (f"{len(status['slots'])} posição(ões) da toolkit, {status['changedFiles']} arquivo(s) alterado(s), "
                               f"{len(status['diverged'])} divergente(s), recuperação pendente: {'sim' if status['pending'] else 'não'}")
            facts["Pasta sem executável"] = "sim" if status["copyWarning"] else "não"
        try:
            store = self._store()
            counts = store.counts()
            facts["Biblioteca"] = (f"{counts['draft']} rascunho(s), {counts['approved']} aprovada(s), {counts['archived']} arquivada(s), "
                                   f"{len(store.corrections())} correção(ões), {len(store.batches(limit=1000))} lote(s)")
        except (OSError, ValueError, sqlite3.Error) as error:
            facts["Biblioteca"] = f"indisponível ({type(error).__name__})"
        return facts

    def get_diagnostics(self):
        """A report the user can paste when asking for help: no paths, names or question content."""
        extra = [self._source["root"]] if self._source else []
        try:
            facts = self._diagnostic_facts()
        except Exception as error:  # noqa: BLE001 - the report must be produced even when the app is broken
            facts = {"Falha ao coletar o estado": type(error).__name__}
        return {"text": report(self._state_path.parent, facts, extra_paths=extra)}

    # Library ---------------------------------------------------------------------------------

    def _store(self) -> LibraryStore:
        # pywebview runs each JS call on its own thread; the first calls arrive together.
        with self._store_lock:
            if self._library is None:
                self._library = LibraryStore(self._state_path.parent / "library.sqlite")
        return self._library

    def _library_call(self, action):
        try:
            return action()
        except (OSError, TypeError, ValueError, RuntimeError, sqlite3.Error) as error:
            log.warning("%s: %s", type(error).__name__, error, exc_info=not isinstance(error, ValueError))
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

    def library_bulk(self, question_ids, action):
        return self._library_call(lambda: self._store().bulk(list(question_ids or []), action))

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
        discovery = self._discovery
        if discovery is not None and discovery.slot_maps:
            return next(iter(discovery.slot_maps.values())).narration.format
        return DEFAULT_LISTENING_FORMAT

    def library_generate_audio(self, question_id):
        try:
            item = self._store().get(question_id)
            question = self._store().as_catalog_question(question_id)
            voice = self._voices.active_model()
            generator = self._generator(voice)
            target = self._listening_format()
            discovery = self._current_discovery() if "correction" in item else None
            slot = discovery.slot_maps.get(item["correction"]["slotId"]) if discovery else None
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

    # Draft generation ------------------------------------------------------------------------

    def _drafts_path(self) -> Path:
        return self._state_path.parent / "drafts.json"

    def get_draft_settings(self):
        """The saved local server, or the first one found at the usual addresses."""
        settings = load_settings(self._drafts_path())
        result = {"settings": settings or None, "detected": None, "models": [], "reachable": False}
        try:
            if settings:
                result["models"] = list_models(settings["url"])
                result["reachable"] = True
            else:
                detected = detect_server()
                if detected:
                    result.update(detected=detected, models=detected["models"], reachable=True)
        except DraftError as error:
            result["warning"] = str(error)
        return result

    def drafts_probe(self, url):
        try:
            return {"url": url, "models": list_models(url)}
        except DraftError as error:
            return {"error": str(error)}

    def save_draft_settings(self, url, model):
        try:
            return {"settings": save_settings(self._drafts_path(), url, model)}
        except (DraftError, OSError) as error:
            return {"error": str(error)}

    def drafts_generate(self, request):
        """Start a generation in the background; poll ``drafts_job`` for progress.

        With ``audio``, each saved draft goes straight to a narration queue that runs alongside the
        model's next requests, so its clips are already in the cache when someone listens or applies.
        """
        def start():
            settings = load_settings(self._drafts_path())
            if not settings:
                raise ValueError("Configure o servidor do modelo em Modelos antes de gerar rascunhos.")
            wanted = DraftRequest(
                count=int(request.get("count") or 0),
                topic=request.get("topic") or None,
                difficulty=request.get("difficulty") or None,
                options=int(request.get("options") or 4),
                preset=request.get("preset") or None,
                parallel=int(request.get("parallel") or 1),
            ).checked()
            provider = LocalChatProvider(settings["url"], settings["model"])
            store = self._store()
            try:
                installed = self.get_preview_positions()["positions"] if self._inventory else []
            except (OSError, RuntimeError, ValueError):
                installed = []
            with self._draft_lock:
                if self._draft_run and self._draft_run.state == "running":
                    raise ValueError("Uma geração de rascunhos já está em andamento.")
                run = DraftRun(wanted)
                self._draft_run = run

            clips: queue.Queue = queue.Queue()
            generator = voice = None
            if request.get("audio", True):
                try:
                    voice = self._voices.active_model()
                    generator = self._generator(voice)
                except (OSError, RuntimeError, ValueError) as error:
                    run.audio_error = f"Sem narração junto: {error}"
            run.audio_enabled = run.audio_active = generator is not None
            target = self._listening_format()

            def on_created(item):
                if generator is None:
                    return
                question = {key: value for key, value in item.items() if value is not None}
                for script in (question["narrationScript"], introduction_script(question)):
                    run.audio_total += 1
                    clips.put(script)

            def narrate():
                try:
                    while True:
                        try:
                            script = clips.get(timeout=0.2)
                        except queue.Empty:
                            if run.state != "running":
                                return
                            continue
                        if run.cancel:
                            continue  # drain without synthesizing
                        try:
                            generator.synthesize(script, target)
                            run.audio_done += 1
                        except (OSError, RuntimeError, ValueError, SubprocessError) as error:
                            run.audio_failed += 1
                            run.audio_error = str(error)
                finally:
                    run.audio_active = False

            def work():
                try:
                    generate_drafts(provider, wanted, store, installed=installed, run=run, on_created=on_created,
                                    approve=request.get("approve") is True)
                    log.info("Rascunhos gerados: %d criados, %d descartados", len(run.created), len(run.rejected))
                except (OSError, sqlite3.Error, ValueError) as error:
                    log.warning("Falha na geração de rascunhos: %s", error, exc_info=True)
                    run.state, run.error = "error", str(error)

            if generator is not None:
                threading.Thread(target=narrate, name="toolkit-draft-audio", daemon=True).start()
            threading.Thread(target=work, name="toolkit-draft-job", daemon=True).start()
            return run.snapshot()

        return self._library_call(start)  # DraftError is a RuntimeError: it comes back as {"error"}

    def drafts_job(self):
        run = self._draft_run
        return run.snapshot() if run else {"state": "idle"}

    def drafts_cancel(self):
        if self._draft_run and self._draft_run.state == "running":
            self._draft_run.cancel = True
        return self.drafts_job()

    def get_shuffle_choices(self):
        def choices():
            approved = self._store().list_questions(status="approved")
            questions = [self._store().as_catalog_question(item["id"]) for item in approved]
            return {"questions": questions, **self.get_preview_positions()}

        return self._library_call(choices)

    def _current_discovery(self):
        """The discovery of the selected installation, computed once until something changes it."""
        if self._inventory is None:
            return None
        try:
            self._resolve_source()
        except (OSError, RuntimeError, ValueError):
            return None
        with self._discovery_lock:
            if self._discovery is None:
                roles_path = self._roles_path()
                hints = self._read_roles(roles_path)
                discovery = discover_installation(self._inventory, hints=hints)
                if roles_path is not None and discovery.roles and discovery.roles != hints:
                    try:
                        roles_path.parent.mkdir(parents=True, exist_ok=True)
                        atomic_write(roles_path, json.dumps(discovery.roles, ensure_ascii=False).encode("utf-8"))
                    except OSError:
                        pass  # Only a hint for later readings; discovery itself succeeded.
                self._discovery = discovery
            return self._discovery

    def _roles_path(self) -> Path | None:
        """Field roles learned from this installation, kept with its backup (never in the repository)."""
        try:
            return self._installer().store.directory / "roles.json"
        except (ApplyError, OSError, RuntimeError, ValueError):
            return None

    @staticmethod
    def _read_roles(path: Path | None) -> dict | None:
        if path is None:
            return None
        try:
            roles = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return roles if isinstance(roles, dict) else None

    def get_preview_positions(self):
        discovery = self._current_discovery()
        return discovery.to_json() if discovery else {"positions": [], "blocked": []}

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
            discovery = self._current_discovery()
            slot = discovery.slot_maps.get(position_id) if discovery else None
            if slot is None:
                raise ValueError("A posição selecionada está bloqueada ou indisponível.")
            voice = self._voices.active_model()
            generator = self._generator(voice)
            question = preview["replacement"]
            # Each clip in the exact format of the track it replaces, as recorded in the slot map.
            scripts = {"narration": (question["narrationScript"], slot.narration.format)}
            if slot.introduction is not None:
                scripts["introduction"] = (introduction_script(question), slot.introduction.format)
            clips, audio = {}, {}
            for role, (script, target) in scripts.items():
                data = generator.synthesize(script, target)
                # Served from the cache by a local URL; the same clip is reused when applying.
                self._audio_cache.get_or_create(script, voice.model.identity, target, lambda *_, data=data: data)
                url = self._audio_cache.path(script, voice.model.identity, target).as_uri()
                clips[role], audio[role] = {"script": script, "url": url, "mediaType": target.media_type}, data
        except (OSError, RuntimeError, ValueError, SubprocessError) as error:
            return {"error": str(error)}
        # Applying uses exactly the clips the user generated and listened to.
        self._generated = {"position": position_id, "question": question_id, "audio": audio}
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
            diverged = [] if journal else installer.diverged()
        except (OSError, RuntimeError, ValueError) as error:
            return {"available": False, "error": str(error)}
        slots = [
            {"position": position, "question": item["question"], "appliedAt": item["appliedAt"]}
            for position, item in sorted(state["slots"].items())
        ]
        questions = {slot["question"] for slot in slots}
        test_mode = None
        if len(slots) > 1 and len(questions) == 1:
            question_id = next(iter(questions))
            try:
                prompt = self._store().get(question_id)["prompt"]
            except (ValueError, sqlite3.Error):
                prompt = None
            test_mode = {"question": question_id, "prompt": prompt, "positions": len(slots)}
        return {
            "testMode": test_mode,
            "available": True,
            "slots": slots,
            "changedFiles": len(state["files"]),
            "originals": len(originals),
            "pending": {"positions": sorted(journal_slots(journal))} if journal else None,
            "copyWarning": self._looks_like_copy(),
            "diverged": diverged,
        }

    def _pool_slots(self, slots: dict) -> dict[str, str]:
        """Positions holding questions of the shuffle pool (not corrections)."""
        corrections = {item["id"] for item in self._store().corrections()}
        return {slot: item["question"] for slot, item in slots.items() if item["question"] not in corrections}

    def _record_history(self, before: dict, after: dict, batch: dict | None) -> None:
        """Questions that entered or left the game, recorded only after the installation was written."""
        before, after = self._pool_slots(before), self._pool_slots(after)
        entered = {slot: question for slot, question in after.items() if before.get(slot) != question}
        left = sorted(set(before.values()) - set(after.values()))
        if entered or left:
            options = batch or {"kind": "test"}
            self._store().record_applied(entered, left, kind=options["kind"], seed=options.get("seed"), settings=options.get("settings"))

    def _write_result(self, action, batch: dict | None = None, *, record: bool = True):
        try:
            before = self._installer().state()["slots"]
        except (ApplyError, OSError, RuntimeError, ValueError):
            before = None
        try:
            result = action()
        except GameRunningError as error:
            log.info("Gravação recusada: %s", error)
            return {"error": str(error), "kind": "running"}
        except StaleError as error:
            log.info("Gravação recusada: %s", error)
            self._forget_discovery()
            return {"error": str(error), "kind": "stale"}
        except DivergedError as error:
            log.warning("Gravação recusada: %s", error)
            return {"error": str(error), "kind": "diverged", "paths": error.paths}
        except (ApplyError, BackupError, OSError, RuntimeError, ValueError) as error:
            log.error("Gravação falhou: %s", error, exc_info=not isinstance(error, ValueError))
            return {"error": str(error)}
        log.info("Gravação concluída: %s", {key: value for key, value in result.items() if key != "files"}
                 if isinstance(result, dict) else result)
        self._forget_discovery()
        response = {"result": result, "status": self.get_apply_status()}
        if before is not None and record:
            try:
                self._record_history(before, self._installer().state()["slots"], batch)
            except (ApplyError, OSError, ValueError, sqlite3.Error) as error:
                response["warning"] = f"A troca foi aplicada, mas o histórico não foi salvo: {error}"
        return response

    def apply_preview(self, position_id, question_id):
        generated = self._generated
        if not generated or generated["position"] != position_id or generated["question"] != question_id:
            return {"error": "Gere e ouça a narração desta pergunta nesta posição antes de aplicar."}
        question = self._approved_question(question_id)
        if question is None or self._inventory is None:
            return {"error": "A pergunta precisa estar aprovada e a instalação precisa estar lida."}

        def apply():
            installer = self._installer()
            discovery = self._current_discovery()
            slot = discovery.slot_maps.get(position_id) if discovery else None
            if slot is None:
                raise ValueError("A posição selecionada está bloqueada ou indisponível.")
            changeset = build_changeset(installer.root, slot, question, generated["audio"])
            return installer.apply(changeset)

        return self._write_result(apply)

    # Test mode: one question in every position -----------------------------------------------

    def test_mode_options(self):
        """How many positions the test can fill and which library questions fit them."""
        def options():
            discovery = self._current_discovery() if self._inventory else None
            if discovery is None:
                return {"available": False, "positions": 0, "questions": []}
            sizes = Counter(len(position["options"]) for position in discovery.to_json()["positions"])
            questions = [
                {"id": item["id"], "prompt": item["prompt"], "status": item["status"], "topic": item["topic"],
                 "positions": sizes.get(len(item["options"]), 0)}
                for item in self._store().list_questions() if item["status"] != "archived"
            ]
            return {
                "available": True,
                "positions": sum(sizes.values()),
                "introductions": sum(1 for slot in discovery.slot_maps.values() if slot.introduction),
                "byOptions": {str(size): count for size, count in sorted(sizes.items())},
                "questions": questions,
            }

        return self._library_call(options)

    def test_mode_apply(self, question_id):
        """Put one library question, even a draft, in every compatible position at once, so any
        question the game draws shows whether the replacement works. Not recorded in the history."""
        try:
            item = self._store().get(question_id)
            if item["status"] == "archived":
                raise ValueError("Escolha uma pergunta que não esteja arquivada.")
            question = self._store().as_catalog_question(question_id)
            voice = self._voices.active_model()
            generator = self._generator(voice)
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
            return {"error": str(error)}
        if self._inventory is None:
            return {"error": "Leia a instalação antes de usar o modo de teste."}

        def apply():
            installer = self._installer()
            discovery = self._current_discovery()
            if discovery is None:
                raise ValueError("Nenhuma posição reconhecida na instalação.")
            sizes = {position["id"]: len(position["options"]) for position in discovery.to_json()["positions"]}
            slots = [slot for slot_id, slot in discovery.slot_maps.items() if sizes.get(slot_id) == len(question["options"])]
            if not slots:
                raise ValueError("Nenhuma posição tem o mesmo número de alternativas desta pergunta.")
            clips: dict[tuple[str, AudioFormat], bytes] = {}

            def clip(script, target):
                if (script, target) not in clips:
                    clips[script, target] = generator.synthesize(script, target)
                return clips[script, target]

            placements = []
            for slot in slots:
                audio = {name: clip(script, target) for name, (script, target) in audio_targets(slot, question).items()}
                placements.append(Placement(slot, question, audio))
            log.info("Modo de teste: %d posições com uma pergunta", len(placements))
            return installer.apply(build_batch(installer.root, placements))

        return self._write_result(apply, record=False)

    # Fix Questions -----------------------------------------------------------------------------

    def _fix_context(self):
        """Installer, discovery and a reader of original file bytes; requires a read installation."""
        if self._inventory is None:
            raise ValueError("Leia a instalação para procurar problemas nas perguntas.")
        installer = self._installer()
        discovery = self._current_discovery()
        if discovery is None:
            raise ValueError("Instalação indisponível.")
        original = originals_reader(installer.root, installer.store.originals(), installer.store.read_original)
        return installer, discovery, original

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

    # Mix Shuffle in batches ------------------------------------------------------------------

    def _approved_corrections(self, discovery, original) -> dict[str, dict]:
        """Approved corrections of the originals currently in the game, by position."""
        store = self._store()
        found = {}
        for finding in analyze(discovery, original):
            correction = store.correction_for(finding["position"], original_hash(finding["original"]))
            if correction and correction["status"] == "approved":
                found[finding["position"]] = correction
        return found

    def shuffle_options(self):
        def options():
            store = self._store()
            approved = store.list_questions(status="approved")
            positions = self.get_preview_positions()["positions"] if self._inventory else []
            difficulties = sorted({item["difficulty"] for item in approved if item["difficulty"]})
            return {
                "approved": len(approved),
                "positions": len(positions),
                "topics": sorted({item["topic"] for item in approved if item["topic"]}),
                "difficulties": difficulties,
                "defaults": {"size": max(1, min(10, len(approved))), "repeatDays": 30},
            }

        return self._library_call(options)

    def _voice_identity(self) -> str | None:
        try:
            return self._voices.active_model().model.identity
        except (OSError, RuntimeError, ValueError):
            return None

    def _audio_tasks(self, plan_draw, discovery) -> list[tuple[str, AudioFormat]]:
        """Clips the batch needs that the voice must synthesize (scripts kept from the original reuse it)."""
        tasks = []
        for slot_id, target in plan_draw["plan"].items():
            slot = discovery.slot_maps[slot_id]
            if target["kind"] == QUESTION:
                tasks.extend(audio_targets(slot, self._plan_question(target)).values())
            elif target["kind"] == CORRECTION:
                item = self._store().get(target["id"])
                if not item["keepsNarration"]:
                    tasks.append((item["narrationScript"], slot.narration.format))
        return list(dict.fromkeys(tasks))

    def _pending_audio(self, tasks) -> int:
        identity = self._voice_identity()
        if identity is None:
            return len(tasks)
        return sum(1 for script, target in tasks if self._audio_cache.get(script, identity, target) is None)

    def _plan_preview(self, installer, discovery, original, placements, *, with_corrections, mode, seed, settings):
        """Store the plan that ``shuffle_apply`` will write and describe it. ``placements`` maps
        positions to ``(question, revision)``: the exact content each position receives."""
        if installer.diverged():
            raise ValueError("A instalação mudou fora da toolkit (atualização do jogo?). Crie uma nova linha de base em Instalação.")
        store = self._store()
        installed = {slot: item["question"] for slot, item in installer.state()["slots"].items()}
        pool = {item["id"] for item in store.list_questions()}
        corrections = self._approved_corrections(discovery, original)
        plan = plan_batch(
            {slot: question for slot, (question, _) in placements.items()}, installed, pool,
            {slot: item["id"] for slot, item in corrections.items()}, with_corrections=with_corrections,
        )
        current = {position["id"]: position for position in discovery.positions}
        revisions = {
            slot: placements[slot][1] if target.kind == QUESTION else store.get(target.id)["revision"]
            for slot, target in plan.items() if target.id
        }

        def describe(slot, target):
            occupant = installed.get(slot)
            entry = {
                "position": slot, "kind": target.kind, "current": current.get(slot, {}).get("prompt"),
                "leaving": store.get(occupant)["prompt"] if occupant else None,
            }
            if target.kind == QUESTION:
                question = store.question_revision(target.id, revisions[slot])
                entry["question"] = {"id": target.id, "prompt": question["prompt"], "topic": question.get("topic"),
                                     "revision": revisions[slot], "outdated": store.get(target.id)["revision"] != revisions[slot]}
            elif target.kind == CORRECTION:
                entry["question"] = {"id": target.id, "prompt": corrections[slot]["prompt"], "topic": None}
            return entry

        changes = [describe(slot, target) for slot, target in sorted(plan.items())]
        token = secrets.token_hex(8)
        self._draw = {
            "token": token,
            "mode": mode,
            "seed": seed,
            "settings": settings,
            "plan": {slot: {"kind": target.kind, "id": target.id, "revision": revisions.get(slot)} for slot, target in plan.items()},
            "installed": installed,
        }
        tasks = self._audio_tasks(self._draw, discovery)
        return {
            "token": token,
            "seed": seed,
            "changes": changes,
            "preserved": len(discovery.positions) - len(changes),
            "audio": {"total": len(tasks), "pending": self._pending_audio(tasks)},
        }

    def _plan_question(self, target) -> dict:
        return self._store().question_revision(target["id"], target["revision"])

    def shuffle_draw(self, settings):
        """Draw a batch and show what would change. Nothing is written or recorded."""
        def run():
            if self._job and self._job["state"] == "running":
                raise ValueError("Aguarde ou cancele a geração de áudios em andamento.")
            installer, discovery, original = self._fix_context()
            store = self._store()
            stats = store.application_stats()
            active = set(self._pool_slots(installer.state()["slots"]).values())
            approved = store.list_questions(status="approved")
            candidates = [
                Candidate(
                    item["id"], len(item["options"]), item["createdAt"], item["topic"], item["difficulty"],
                    stats.get(item["id"], {}).get("count", 0), stats.get(item["id"], {}).get("lastRemovedAt"),
                    item["id"] in active,
                )
                for item in approved
            ]
            positions = [Position(position["id"], len(position["options"])) for position in discovery.positions]
            config = Settings(
                size=int(settings.get("size") or 0),
                seed=str(settings.get("seed") or "").strip(),
                topic=settings.get("topic") or None,
                difficulty=settings.get("difficulty") or None,
                include_active=bool(settings.get("includeActive")),
                repeat_days=int(settings.get("repeatDays") or 0),
                relax_repeat=bool(settings.get("relaxRepeat")),
            )
            result = draw(candidates, positions, config)
            with_corrections = bool(settings.get("withCorrections", True))
            placements = {slot: (question, store.get(question)["revision"]) for slot, question in result.placements}
            preview = self._plan_preview(
                installer, discovery, original, placements, with_corrections=with_corrections, mode="draw",
                seed=result.seed, settings={**asdict(config), "seed": result.seed, "withCorrections": with_corrections},
            )
            return {
                **preview,
                "requested": result.requested,
                "drawn": len(result.placements),
                "missing": result.missing,
                "heldBack": result.held_back,
                "eligible": result.eligible,
                "excluded": result.excluded,
            }

        return self._library_call(run)

    def shuffle_prepare_audio(self, token):
        """Synthesize the batch's clips in the background; poll ``shuffle_job`` for progress."""
        def start():
            if not self._draw or self._draw["token"] != token:
                raise ValueError("Sorteie o lote de novo antes de gerar os áudios.")
            _, discovery, _ = self._fix_context()
            with self._job_lock:
                if self._job and self._job["state"] == "running":
                    raise ValueError("A geração de áudios já está em andamento.")
                tasks = self._audio_tasks(self._draw, discovery)
                voice = self._voices.active_model()
                generator = self._generator(voice)
                job = {"token": token, "state": "running", "done": 0, "total": len(tasks), "cancel": False, "error": None}
                self._job = job

            def work():
                try:
                    for script, target in tasks:
                        if job["cancel"]:
                            job["state"] = "cancelled"
                            return
                        generator.synthesize(script, target)
                        job["done"] += 1
                    job["state"] = "done"
                except (OSError, RuntimeError, ValueError, SubprocessError) as error:
                    job["state"], job["error"] = "error", str(error)

            threading.Thread(target=work, name="toolkit-audio-job", daemon=True).start()
            return self.shuffle_job()

        return self._library_call(start)

    def shuffle_job(self):
        job = self._job
        if job is None:
            return {"state": "idle"}
        return {key: job[key] for key in ("token", "state", "done", "total", "error")}

    def shuffle_cancel(self):
        if self._job and self._job["state"] == "running":
            self._job["cancel"] = True
        return self.shuffle_job()

    def shuffle_apply(self, token):
        """Apply the drawn batch exactly as previewed, with the clips already generated."""
        planned = self._draw
        if not planned or planned["token"] != token:
            return {"error": "Sorteie o lote de novo antes de aplicar."}
        if self._job and self._job["state"] == "running":
            return {"error": "Aguarde a geração de áudios terminar."}

        def apply():
            installer, discovery, original = self._fix_context()
            store = self._store()
            installed = {slot: item["question"] for slot, item in installer.state()["slots"].items()}
            if installed != planned["installed"]:
                raise ValueError("A instalação mudou depois do sorteio. Sorteie de novo.")
            for target in planned["plan"].values():
                if not target["id"]:
                    continue
                item = store.get(target["id"])
                if target["kind"] == CORRECTION or planned["mode"] == "draw":
                    if item["status"] != "approved" or item["revision"] != target["revision"]:
                        raise ValueError("Uma pergunta do lote mudou ou perdeu a aprovação depois do sorteio. Sorteie de novo.")
                elif item["status"] == "archived":
                    raise ValueError("Uma pergunta do lote foi arquivada. Desarquive-a para reproduzir o lote.")
            identity = self._voice_identity()

            def cached(script, target):
                clip = self._audio_cache.get(script, identity, target) if identity else None
                if clip is None:
                    raise ValueError("Faltam áudios do lote. Gere os áudios antes de aplicar.")
                return clip

            placements, restore = [], []
            for slot_id, target in planned["plan"].items():
                slot = discovery.slot_maps.get(slot_id)
                if slot is None:
                    raise ValueError(f"A posição {slot_id} não está mais disponível. Sorteie de novo.")
                if target["kind"] == ORIGINAL:
                    restore.append(slot)
                    continue
                question = self._plan_question(target)
                if target["kind"] == CORRECTION:
                    content = slot_content(slot, original(slot.catalog.path))
                    placements.append(correction_placement(slot, question, content, original, cached))
                else:
                    audio = {role: cached(script, fmt) for role, (script, fmt) in audio_targets(slot, question).items()}
                    placements.append(Placement(slot, question, audio))
            return installer.apply(build_batch(installer.root, placements, restore, original))

        response = self._write_result(apply, batch={"kind": "batch", "seed": planned["seed"], "settings": planned["settings"]})
        if "error" not in response:
            self._draw = None
        return response

    # History -----------------------------------------------------------------------------------

    def history_list(self):
        def listing():
            store = self._store()
            installed = {}
            if self._inventory is not None:
                try:
                    installed = {slot: item["question"] for slot, item in self._installer().state()["slots"].items()}
                except (ApplyError, OSError, RuntimeError, ValueError):
                    installed = {}
            stats = store.application_stats()
            batches = []
            for batch in store.batches():
                items = []
                for item in batch["items"]:
                    current = store.get(item["question"])
                    revision = store.question_revision(item["question"], item["revision"])
                    items.append({
                        **item,
                        "prompt": revision["prompt"],
                        "topic": revision.get("topic"),
                        "status": current["status"],
                        "outdated": current["revision"] != item["revision"],
                        "installed": installed.get(item["position"]) == item["question"],
                        "applications": stats.get(item["question"], {}).get("count", 0),
                    })
                batches.append({**batch, "items": items, "installed": bool(items) and all(i["installed"] for i in items)})
            return {"batches": batches}

        return self._library_call(listing)

    def history_reproduce(self, batch_id):
        """Prepare the exact positions, questions and revisions of a past batch, as a shuffle preview."""
        def run():
            if self._job and self._job["state"] == "running":
                raise ValueError("Aguarde ou cancele a geração de áudios em andamento.")
            store = self._store()
            batch = next((item for item in store.batches() if item["id"] == batch_id), None)
            if batch is None:
                raise ValueError("Lote não encontrado no histórico.")
            installer, discovery, original = self._fix_context()
            positions = {position["id"]: position for position in discovery.positions}
            missing = [item["position"] for item in batch["items"] if item["position"] not in positions]
            if missing:
                raise ValueError(f"Posições do lote que não existem nesta instalação: {', '.join(missing)}.")
            placements = {}
            for item in batch["items"]:
                question = store.question_revision(item["question"], item["revision"])
                if len(question["options"]) != len(positions[item["position"]]["options"]):
                    raise ValueError(f"A posição {item['position']} mudou de número de alternativas.")
                if store.get(item["question"])["status"] == "archived":
                    raise ValueError("Uma pergunta do lote foi arquivada. Desarquive-a para reproduzir o lote.")
                placements[item["position"]] = (item["question"], item["revision"])
            settings = {**batch["settings"], "reproduces": batch_id}
            preview = self._plan_preview(
                installer, discovery, original, placements, mode="reproduce", seed=batch["seed"], settings=settings,
                with_corrections=bool(batch["settings"].get("withCorrections", True)),
            )
            return {**preview, "requested": len(placements), "drawn": len(placements), "missing": 0, "heldBack": 0,
                    "eligible": len(placements), "excluded": {}, "reproduces": {"id": batch_id, "appliedAt": batch["appliedAt"]}}

        return self._library_call(run)

    # Game updates ------------------------------------------------------------------------------

    def new_baseline(self):
        return self._write_result(lambda: self._installer().new_baseline())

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
    from .app import main

    raise SystemExit(main())
