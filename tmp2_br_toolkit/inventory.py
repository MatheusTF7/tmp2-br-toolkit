"""Build a read-only inventory from a user-selected folder or executable."""

from __future__ import annotations

import argparse
import json
import os
import stat
from pathlib import Path, PurePosixPath


def is_link(metadata: os.stat_result) -> bool:
    return bool(
        stat.S_ISLNK(metadata.st_mode)
        or getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def resolve_executable(executable: Path) -> Path:
    if executable.suffix.casefold() != ".exe":
        raise ValueError("Selecione um arquivo .exe.")

    executable = executable.parent.resolve(strict=True) / executable.name
    metadata = executable.lstat()
    if is_link(metadata) or not stat.S_ISREG(metadata.st_mode):
        raise ValueError("Selecione um executável que seja um arquivo regular.")

    return executable


def resolve_folder(folder: Path) -> Path:
    folder = folder.resolve(strict=True)
    if not folder.is_dir():
        raise ValueError("Selecione uma pasta do jogo.")
    return folder


def listed_file(root: Path, files: set[str], name: str) -> Path:
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts or "\\" in name or ":" in name:
        raise ValueError("Referência fora da pasta selecionada.")
    if name not in files:
        raise FileNotFoundError("Arquivo ausente no inventário. Atualize o inventário.")
    path = root.joinpath(*relative.parts)
    if path.resolve(strict=True) != path or is_link(path.lstat()) or not path.is_file():
        raise ValueError("A referência precisa apontar para um arquivo regular da instalação.")
    return path


def inventory_installation(executable: Path) -> dict:
    executable = resolve_executable(executable)
    return {**inventory_folder(executable.parent), "executable": executable.name}


def inventory_folder(folder: Path) -> dict:
    """List regular files and directories without reading their contents."""
    root = resolve_folder(folder)
    directories = []
    files = []
    skipped = []
    pending = [root]

    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                path = directory / entry.name
                relative = path.relative_to(root).as_posix()
                metadata = entry.stat(follow_symlinks=False)
                if is_link(metadata):
                    skipped.append(relative)
                elif stat.S_ISDIR(metadata.st_mode):
                    directories.append(relative)
                    pending.append(path)
                elif stat.S_ISREG(metadata.st_mode):
                    files.append(relative)
                else:
                    skipped.append(relative)

    return {
        "root": str(root),
        "executable": None,
        "directories": sorted(directories),
        "files": sorted(files),
        "skipped": sorted(skipped),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Inventário local da instalação.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("executable", nargs="?", type=Path, help="Caminho do executável")
    source.add_argument("--folder", type=Path, help="Pasta do jogo")
    args = parser.parse_args()

    try:
        if args.folder is not None:
            inventory = inventory_folder(args.folder)
        else:
            inventory = inventory_installation(args.executable)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")

    print(json.dumps(inventory, indent=2))


if __name__ == "__main__":
    main()
