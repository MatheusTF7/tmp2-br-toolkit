"""Windows desktop entry point for the local toolkit."""

import base64
from pathlib import Path
from subprocess import SubprocessError

import webview

from .appearance import load_appearance, save_appearance
from .apply import ApplyError, GameRunningError, Installer
from .audio_cache import AudioCache
from .backup import BackupError, DivergedError
from .changeset import StaleError, build_changeset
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
from .question_preview import (
    BUNDLED_CATALOG,
    build_preview,
    catalog_example,
    load_catalog,
)
from .voice_models import VoiceLibrary


class InstallationApi:
    def __init__(self, state_path: Path | None = None):
        self._window = None
        self._state_path = state_path if state_path is not None else default_state_path()
        self._source, self._inventory = load_state(self._state_path)
        self._catalog = []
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

    def choose_preview_catalog(self):
        paths = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=("Catálogo JSON (*.json)",)
        )
        if not paths:
            return {"cancelled": True}
        return self._open_preview_catalog(Path(paths[0]))

    def use_bundled_catalog(self):
        return self._open_preview_catalog(BUNDLED_CATALOG)

    def get_catalog_example(self):
        try:
            return {"example": catalog_example()}
        except (OSError, TypeError, ValueError) as error:
            return {"error": str(error)}

    def _open_preview_catalog(self, path: Path):
        try:
            self._catalog = load_catalog(path)
        except (OSError, TypeError, ValueError) as error:
            return {"error": str(error)}
        return {"questions": self._catalog, **self.get_preview_positions()}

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
        question = next((item for item in self._catalog if item["id"] == question_id), None)
        if question is None:
            return {"error": "Importe um catálogo e selecione uma pergunta."}
        if not position_id:
            return {"replacement": question}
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
            "pending": {"position": journal["slot"], "question": journal["question"]} if journal else None,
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
        question = next((item for item in self._catalog if item["id"] == question_id), None)
        if question is None or self._inventory is None:
            return {"error": "Carregue o catálogo e leia a instalação novamente."}

        def apply():
            installer = self._installer()
            self.get_preview_positions()
            slot = self._discovery.slot_maps.get(position_id)
            if slot is None:
                raise ValueError("A posição selecionada está bloqueada ou indisponível.")
            changeset = build_changeset(installer.root, slot, question, generated["audio"])
            return installer.apply(changeset)

        return self._write_result(apply)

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
