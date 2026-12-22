"""Start the desktop app: logs, crash hooks, the WebView2 check, then the window.

``--self-test [arquivo]`` checks that a build carries its runtime files and exits; the result is
JSON, written to ``arquivo`` when given (a windowed build has no console).
"""

import json
import logging
import sys
from pathlib import Path

from . import __version__
from .diagnostics import install_exception_hooks, setup_logging
from .installation_state import default_state_path
from .runtime_check import WEBVIEW2_DOWNLOAD, self_test, show_error, webview2_version


def run_self_test(arguments: list[str]) -> int:
    """`--self-test [arquivo] [--voice modelo.onnx]`: the result goes to the file, or to stdout."""
    voice = None
    if "--voice" in arguments:
        position = arguments.index("--voice")
        if position + 1 >= len(arguments):
            print("--voice precisa do caminho de um modelo .onnx", file=sys.stderr)
            return 2
        voice = Path(arguments[position + 1])
        arguments = arguments[:position] + arguments[position + 2 :]
    target = arguments[0] if arguments else None
    results = self_test(voice)
    text = json.dumps({"version": __version__, "checks": results}, ensure_ascii=False, indent=2)
    if target:
        Path(target).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if all(item["ok"] for item in results.values()) else 1


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--self-test":
        return run_self_test(argv[1:])

    state_path = default_state_path()
    logger = setup_logging(state_path.parent)
    install_exception_hooks(logger)
    logger.info("Iniciando TMP2 BR Toolkit %s", __version__)

    version = webview2_version()
    if version is None:
        logger.error("WebView2 Runtime não encontrado")
        show_error(
            "TMP2 BR Toolkit",
            "O Microsoft Edge WebView2 Runtime não está instalado.\n\n"
            f"Instale a versão Evergreen em {WEBVIEW2_DOWNLOAD} e abra o aplicativo de novo.",
        )
        return 1
    logger.info("WebView2 %s", version)

    import webview

    from .desktop import create_window

    try:
        create_window(state_path)
        webview.start(gui="edgechromium")
    except Exception:
        logging.getLogger("tmp2_br_toolkit").exception("Falha ao abrir a janela")
        show_error("TMP2 BR Toolkit", "Não foi possível abrir a janela. Os detalhes ficaram no log do aplicativo.")
        return 1
    logger.info("Aplicativo encerrado")
    return 0
