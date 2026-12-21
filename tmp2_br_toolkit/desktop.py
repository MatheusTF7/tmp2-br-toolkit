"""Windows desktop entry point for the local toolkit."""

from pathlib import Path

import webview

from .inventory import (
    inventory_folder,
    inventory_installation,
    resolve_executable,
    resolve_folder,
)


class InstallationApi:
    def __init__(self):
        self._window = None
        self._folder = None
        self._executable = None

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

        self._executable = executable
        self._folder = executable.parent
        return {"root": str(self._folder), "executable": executable.name}

    def choose_folder(self):
        paths = self._window.create_file_dialog(
            webview.FileDialog.FOLDER, directory=str(self._folder or "")
        )
        if not paths:
            return {"cancelled": True}

        try:
            folder = resolve_folder(Path(paths[0]))
        except (OSError, RuntimeError, ValueError) as error:
            return {"error": str(error)}

        self._folder = folder
        self._executable = None
        return {"root": str(folder), "executable": None}

    def scan_installation(self):
        if self._folder is None:
            return {"error": "Selecione a pasta do jogo ou um executável."}

        try:
            if self._executable is not None:
                return inventory_installation(self._executable)
            return inventory_folder(self._folder)
        except (OSError, ValueError, RuntimeError) as error:
            return {"error": str(error)}


def create_window():
    api = InstallationApi()
    page = Path(__file__).resolve().parent / "ui" / "index.html"
    window = webview.create_window(
        "TMP2 BR Toolkit", url=page.as_uri(), js_api=api, width=960, height=720,
        min_size=(620, 520), background_color="#1d1018",
    )
    api._window = window
    return window


if __name__ == "__main__":
    create_window()
    webview.start(gui="edgechromium")
