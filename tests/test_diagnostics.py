import getpass
import json
import logging
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tmp2_br_toolkit import __version__, app
from tmp2_br_toolkit.desktop import InstallationApi
from tmp2_br_toolkit.diagnostics import (
    LOG_FILE,
    LOGGER_NAME,
    redact,
    report,
    setup_logging,
)
from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.synthetic_installation import write_installation


class RedactTests(unittest.TestCase):
    def test_removes_paths_users_and_emails(self):
        home = str(Path.home())
        text = (
            rf"Falha em {home}\Documentos\perguntas.json e D:\Jogos\TMP2\conteudo\x.dados, "
            r"\\servidor\pasta\a.txt, file:///C:/Users/Alguem/ui/index.html, "
            f"{home.replace(os.sep, '/')}/x e contato@exemplo.com.br"
        )
        clean = redact(text, extra_paths=[r"D:\Jogos\TMP2"])
        for leaked in (home, home.replace(os.sep, "/"), "Documentos", "Jogos", "servidor", "Alguem", "contato@", "exemplo.com"):
            self.assertNotIn(leaked, clean)
        self.assertIn("<instalação>", clean)
        self.assertIn("<arquivo>", clean)
        self.assertEqual(redact("Escreva para contato@exemplo.com.br."), "Escreva para <email>.")

    def test_removes_the_user_name(self):
        user = getpass.getuser()
        if len(user) < 3:
            self.skipTest("nome de usuário curto demais para o teste")
        self.assertNotIn(user, redact(f"Usuário {user} abriu o app").replace("<usuário>", ""))

    def test_paths_with_spaces_are_removed_whole(self):
        clean = redact(r"Lendo E:\Steam Library\steamapps\common\Pacote 9\dados.json agora")
        for leaked in ("Steam", "Library", "steamapps", "Pacote", "dados.json"):
            self.assertNotIn(leaked, clean)
        self.assertTrue(clean.startswith("Lendo <caminho>"))

    def test_keeps_ordinary_text(self):
        self.assertEqual(redact("Versão 1.0 · 913 posições: ok/erro"), "Versão 1.0 · 913 posições: ok/erro")


class LoggingTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(tempfile.mkdtemp(prefix="toolkit-logs-"))
        logger = logging.getLogger(LOGGER_NAME)
        self.previous = list(logger.handlers)
        self.addCleanup(self.restore_handlers)

    def restore_handlers(self):
        logger = logging.getLogger(LOGGER_NAME)
        for handler in list(logger.handlers):
            if handler not in self.previous:
                handler.close()
                logger.removeHandler(handler)
        shutil.rmtree(self.workspace, ignore_errors=True)

    def test_rotates_and_report_has_no_paths(self):
        logger = setup_logging(self.workspace, max_bytes=2_000, backups=2)
        self.assertIs(setup_logging(self.workspace), logger)
        for index in range(200):
            logger.info("linha %s em %s", index, self.workspace / "arquivo.json")
        files = sorted(path.name for path in (self.workspace / "logs").iterdir())
        self.assertEqual(files, [LOG_FILE, f"{LOG_FILE}.1", f"{LOG_FILE}.2"])

        text = report(self.workspace, {"Posições": "4 reconhecidas"})
        self.assertIn(f"TMP2 BR Toolkit {__version__}", text)
        self.assertIn("Posições: 4 reconhecidas", text)
        self.assertIn("linha 199", text)
        self.assertNotIn(str(self.workspace), text)
        self.assertNotIn(self.workspace.name, text)


class DesktopDiagnosticsTests(unittest.TestCase):
    def test_report_from_the_api_reveals_no_path_or_question(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-diag-"))
        self.addCleanup(shutil.rmtree, workspace, ignore_errors=True)
        tree = write_installation(workspace / "Meus Jogos" / "instalacao")
        api = InstallationApi(workspace / "app" / "installation.json")
        self.addCleanup(lambda: api._library and api._library.close())
        api._source = {"root": str(tree.root), "executable": None}
        api._inventory = inventory_folder(tree.root)
        api.library_import_bundled()
        api.get_preview_positions()
        with patch("tmp2_br_toolkit.desktop.log") as log:
            api.report_client_error(f"TypeError em {tree.root}", "file:///C:/x/ui/fixes.js", 10)
        log.error.assert_called_once()

        text = api.get_diagnostics()["text"]
        self.assertIn("Posições: 4 reconhecidas, 0 bloqueadas", text)
        self.assertIn("Biblioteca: 5 rascunho(s)", text)
        for leaked in (str(workspace), "Meus Jogos", "instalacao", "Ceará"):
            self.assertNotIn(leaked, text)
        self.assertEqual(api.get_app_info(), {"version": __version__})


class AppEntryTests(unittest.TestCase):
    def test_missing_webview2_explains_and_exits(self):
        with patch.object(app, "webview2_version", return_value=None), patch.object(app, "show_error") as shown, \
                patch.object(app, "setup_logging", return_value=logging.getLogger("tmp2_br_toolkit.teste")), \
                patch.object(app, "install_exception_hooks"):
            self.assertEqual(app.main([]), 1)
        self.assertIn("WebView2", shown.call_args[0][1])

    def test_self_test_writes_its_result(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-selftest-"))
        self.addCleanup(shutil.rmtree, workspace, ignore_errors=True)
        checks = {"interface": {"ok": True, "detail": 1}, "ffmpeg": {"ok": False, "detail": "ausente"}}
        with patch.object(app, "self_test", return_value=checks):
            self.assertEqual(app.main(["--self-test", str(workspace / "r.json")]), 1)
        result = json.loads((workspace / "r.json").read_text(encoding="utf-8"))
        self.assertEqual((result["version"], result["checks"]), (__version__, checks))

    def test_self_test_passes_the_voice_model(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-selftest-"))
        self.addCleanup(shutil.rmtree, workspace, ignore_errors=True)
        with patch.object(app, "self_test", return_value={"voz": {"ok": True, "detail": "ok"}}) as run:
            self.assertEqual(app.main(["--self-test", str(workspace / "r.json"), "--voice", "modelo.onnx"]), 0)
        run.assert_called_once_with(Path("modelo.onnx"))
        self.assertTrue((workspace / "r.json").exists())
        self.assertEqual(app.main(["--self-test", "--voice"]), 2)
