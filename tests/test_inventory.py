import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from tmp2_br_toolkit.inventory import inventory_folder, inventory_installation


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(tempfile.gettempdir()) / f"toolkit-test-{uuid4().hex}"
        self.workspace.mkdir()
        self.addCleanup(shutil.rmtree, self.workspace)
        self.root = self.workspace / "Instalação fictícia"
        self.root.mkdir()
        self.executable = self.root / "Exemplo.EXE"
        self.executable.write_bytes(b"synthetic executable")

    def snapshot(self):
        return {
            path.relative_to(self.root): path.read_bytes() if path.is_file() else None
            for path in self.root.rglob("*")
        }

    def test_cli_inventories_relative_paths_without_modifying_installation(self):
        assets = self.root / "material inventado"
        assets.mkdir()
        (assets / "vazio").mkdir()
        (assets / "questões.txt").write_text("exemplo", encoding="utf-8")
        (self.workspace / "fora.txt").touch()
        original = self.snapshot()

        result = subprocess.run(
            [sys.executable, "-m", "tmp2_br_toolkit.inventory", str(self.executable)],
            check=True,
            capture_output=True,
            text=True,
        )

        self.assertEqual(
            json.loads(result.stdout),
            {
                "root": str(self.root.resolve()),
                "executable": "Exemplo.EXE",
                "directories": ["material inventado", "material inventado/vazio"],
                "files": ["Exemplo.EXE", "material inventado/questões.txt"],
                "skipped": [],
            },
        )
        self.assertEqual(self.snapshot(), original)

    def test_rejects_invalid_executable_selection(self):
        with self.assertRaises(ValueError):
            inventory_installation(self.root / "arquivo.txt")
        with self.assertRaises(FileNotFoundError):
            inventory_installation(self.root / "ausente.exe")
        directory = self.root / "pasta.exe"
        directory.mkdir()
        with self.assertRaises(ValueError):
            inventory_installation(directory)

    def test_cli_accepts_game_folder_inside_pack_without_an_executable(self):
        game = self.root / "Jogo fictício"
        game.mkdir()
        (game / "pergunta.txt").touch()
        other_game = self.root / "Outro jogo"
        other_game.mkdir()
        (other_game / "outro.txt").touch()

        result = subprocess.run(
            [sys.executable, "-m", "tmp2_br_toolkit.inventory", "--folder", str(game)],
            check=True,
            capture_output=True,
            text=True,
        )

        self.assertEqual(
            json.loads(result.stdout),
            {
                "root": str(game.resolve()),
                "executable": None,
                "directories": [],
                "files": ["pergunta.txt"],
                "skipped": [],
            },
        )

    def test_folder_inventory_rejects_file_selection(self):
        with self.assertRaises(ValueError):
            inventory_folder(self.executable)

    def test_skips_directory_links(self):
        external = self.workspace / "externo"
        external.mkdir()
        (external / "fora.txt").touch()
        link = self.root / "atalho"

        if sys.platform == "win32":
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(external)],
                check=True,
                capture_output=True,
            )
        else:
            link.symlink_to(external, target_is_directory=True)

        inventory = inventory_installation(self.executable)

        self.assertEqual(inventory["directories"], [])
        self.assertEqual(inventory["files"], ["Exemplo.EXE"])
        self.assertEqual(inventory["skipped"], ["atalho"])
