"""Windows desktop entry point for the local toolkit."""

from pathlib import Path
from subprocess import SubprocessError

import webview

from .appearance import load_appearance, save_appearance
from .installation_state import default_state_path, load_state, save_state
from .inventory import (
    inventory_folder,
    inventory_installation,
    resolve_executable,
    resolve_folder,
)
from .narration import NarrationGenerator, introduction_script
from .question_preview import (
    BUNDLED_CATALOG,
    build_preview,
    catalog_example,
    discover_positions,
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
        self._voices = VoiceLibrary(self._state_path.parent / "models")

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
            generator = NarrationGenerator(self._voices.model(key).installed_model_path())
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
            self._discovery = None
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
            self._discovery = None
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
            self._discovery = discover_positions(self._inventory)
        return self._discovery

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
            generator = NarrationGenerator(voice.installed_model_path())
            return {**generator.generate(preview), "voice": voice.model.label}
        except (OSError, RuntimeError, ValueError, SubprocessError) as error:
            return {"error": str(error)}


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
