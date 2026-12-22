"""Checks run when the app opens: the WebView2 runtime the interface needs, and a self-test of
the files a packaged build must carry."""

import json
import subprocess
import sys
from pathlib import Path

WEBVIEW2_CLIENT = r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW2_DOWNLOAD = "https://developer.microsoft.com/microsoft-edge/webview2/"


def webview2_version() -> str | None:
    """Installed Evergreen WebView2 runtime version, per machine or per user, or None."""
    if sys.platform != "win32":
        return None
    import winreg

    locations = [
        (winreg.HKEY_LOCAL_MACHINE, WEBVIEW2_CLIENT.replace("SOFTWARE\\", "SOFTWARE\\WOW6432Node\\", 1)),
        (winreg.HKEY_LOCAL_MACHINE, WEBVIEW2_CLIENT),
        (winreg.HKEY_CURRENT_USER, WEBVIEW2_CLIENT),
    ]
    for hive, key in locations:
        try:
            with winreg.OpenKey(hive, key) as handle:
                version, _ = winreg.QueryValueEx(handle, "pv")
        except OSError:
            continue
        if version and version != "0.0.0.0":
            return str(version)
    return None


def show_error(title: str, message: str) -> None:
    """A native message box: works before, and without, the web interface."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
    else:
        print(f"{title}: {message}", file=sys.stderr)


def package_dir() -> Path:
    return Path(__file__).resolve().parent


def self_test(voice: Path | None = None) -> dict:
    """Confirm a build carries what the app loads at run time. Never touches user data.

    With a voice model, also synthesizes a short Ogg clip, which runs the whole narration path.
    """
    results = {}

    def check(name, action):
        try:
            results[name] = {"ok": True, "detail": action()}
        except Exception as error:  # noqa: BLE001 - every failure is reported, not raised
            results[name] = {"ok": False, "detail": f"{type(error).__name__}: {error}"}

    check("interface", lambda: (package_dir() / "ui" / "index.html").stat().st_size)
    check("catalogo", lambda: len(json.loads((package_dir() / "catalogo-inicial.json").read_text(encoding="utf-8"))["questions"]))

    def ffmpeg():
        from imageio_ffmpeg import get_ffmpeg_exe

        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        output = subprocess.run([get_ffmpeg_exe(), "-version"], capture_output=True, check=True, timeout=30, creationflags=flags)
        return output.stdout.decode("utf-8", "replace").splitlines()[0]

    def onnxruntime():
        import onnxruntime as ort

        return ort.__version__

    def piper():
        from piper_tts import PiperVoice  # noqa: F401
        from piper_tts.phonemize_espeak import ESPEAK_DATA_DIR, EspeakPhonemizer

        return f"{len(EspeakPhonemizer(ESPEAK_DATA_DIR).phonemize('pt-br', 'Olá, mundo.')[0])} fonemas"

    def interface_runtime():
        import webview  # noqa: F401

        return webview2_version() or "WebView2 não encontrado"

    check("ffmpeg", ffmpeg)
    check("onnxruntime", onnxruntime)
    check("piper", piper)
    check("webview", interface_runtime)
    if voice is not None:

        def narration():
            from .audio_format import AudioFormat, read_audio_format
            from .narration import NarrationGenerator

            clip = NarrationGenerator(Path(voice)).synthesize("Olá, mundo.", AudioFormat("audio/ogg", 44100, 1))
            produced = read_audio_format(clip)
            if (produced.media_type, produced.sample_rate, produced.channels) != ("audio/ogg", 44100, 1):
                raise ValueError(f"formato inesperado: {produced}")
            return f"{len(clip)} bytes em Ogg 44,1 kHz mono"

        check("voz", narration)
    return results
