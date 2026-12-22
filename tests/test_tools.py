import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from packaging.requirements import Requirement

TOOLS = Path(__file__).resolve().parent.parent / "tools"


def load(name):
    spec = importlib.util.spec_from_file_location(f"tools_{name}", TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


audit_repo = load("audit_repo")
third_party = load("third_party")


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.repository = Path(tempfile.mkdtemp(prefix="toolkit-audit-"))
        self.addCleanup(shutil.rmtree, self.repository, ignore_errors=True)
        subprocess.run(["git", "init", "-q", str(self.repository)], check=True)
        (self.repository / ".gitignore").write_text("/ignorado/\n", encoding="utf-8")

    def write(self, name, content):
        path = self.repository / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def problems(self, words=("pessoa.real",)):
        return {(finding.path, finding.problem.split(" (")[0].split(" na linha")[0]) for finding in audit_repo.audit(self.repository, set(words))}

    def test_clean_repository_has_no_findings(self):
        self.write("codigo.py", "CAMINHO = 'C:/Users/Alguem/AppData/Local/x.json'\n")
        self.write("docs/guia.md", "Abra `%LOCALAPPDATA%\\TMP2 BR Toolkit`.\n")
        self.assertEqual(self.problems(), set())

    def test_game_media_models_and_builds_are_found(self):
        self.write("faixa.ogg", b"OggS")
        self.write("vozes/voz.onnx", b"\0modelo")
        self.write("data/qualquer.json", "{}")
        self.write("dist/app.txt", "x")
        self.write("ignorado/faixa.ogg", b"OggS")
        self.assertEqual(self.problems(), {
            ("faixa.ogg", "tipo de arquivo proibido"),
            ("vozes/voz.onnx", "tipo de arquivo proibido"),
            ("data/qualquer.json", "pasta que não pode ir para o repositório"),
            ("dist/app.txt", "pasta que não pode ir para o repositório"),
        })

    def test_personal_paths_identity_and_large_files_are_found(self):
        self.write("a.md", "Instalado em D:" + "\\Users\\Maria Silva\\jogos\n")  # split so this file passes the audit
        self.write("b.md", "E:" + "\\Jogos\\Steam\\steamapps\\common\\Jogo\n")
        self.write("c.txt", "contato: Pessoa.Real\n")
        self.write("d.json", "x" * (audit_repo.MAX_BYTES + 1))
        self.assertEqual(self.problems(), {
            ("a.md", "caminho pessoal"),
            ("b.md", "caminho de instalação"),
            ("c.txt", "dado pessoal"),
            ("d.json", "arquivo grande"),
        })

    def test_tracked_files_are_checked_even_if_later_ignored(self):
        self.write("antigo.db", b"SQLite")
        subprocess.run(["git", "-C", str(self.repository), "add", "antigo.db"], check=True)
        self.write(".gitignore", "*.db\n")
        self.assertIn(("antigo.db", "tipo de arquivo proibido"), self.problems())


class ThirdPartyTests(unittest.TestCase):
    def test_runtime_dependencies_follow_requirements(self):
        names = {distribution.metadata["Name"].lower().replace("_", "-") for distribution in third_party.runtime_distributions([Requirement("pywebview")])}
        self.assertIn("pywebview", names)
        self.assertIn("bottle", names)
        self.assertNotIn("pyinstaller", names)

    def test_desktop_requirements_resolve(self):
        roots = {requirement.name for requirement in third_party.runtime_roots()}
        self.assertTrue({"pywebview", "piper-tts", "imageio-ffmpeg"} <= roots)

    def test_collect_writes_each_license_and_an_index(self):
        destination = Path(tempfile.mkdtemp(prefix="toolkit-licencas-")) / "licencas"
        self.addCleanup(shutil.rmtree, destination.parent, ignore_errors=True)
        index = third_party.collect(destination, [Requirement("piper-tts"), Requirement("pywebview")], with_ffmpeg=False)
        piper = next(destination.glob("piper-tts-*"))
        self.assertIn("GNU GENERAL PUBLIC LICENSE", (piper / "COPYING").read_text(encoding="utf-8"))
        self.assertTrue(any(line.startswith("piper-tts ") and "GPL-3.0" in line for line in index))
        self.assertTrue((next(destination.glob("proxy-tools-*")) / "LICENSE.txt").exists())
        self.assertIn("GPL-3.0-or-later", (destination / "LEIA-ME.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
