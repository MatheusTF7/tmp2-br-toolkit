"""Gather the licenses of everything the packaged app ships, next to the executable.

Usage: python tools/third_party.py <destination folder>

The distributions come from requirements-desktop.txt and their runtime dependencies, so a new
dependency is picked up without editing this file. A distribution with no license file stops the build.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parent.parent
REQUIREMENTS = ROOT / "requirements-desktop.txt"
LICENSE_WORDS = ("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS")
# Distributions whose wheel carries no license file; the text cites the license their metadata declares.
DECLARED_ONLY = {"proxy-tools": "MIT (declarado nos metadados do pacote; o pacote não traz o texto)"}


def runtime_roots(requirements: Path = REQUIREMENTS) -> list[Requirement]:
    lines = (line.split("#", 1)[0].strip() for line in requirements.read_text(encoding="utf-8").splitlines())
    return [Requirement(line) for line in lines if line]


def runtime_distributions(roots: list[Requirement]) -> list[metadata.Distribution]:
    """The roots and every dependency they need at run time on this machine (extras and markers applied)."""
    found: dict[str, metadata.Distribution] = {}
    pending = [(requirement, "") for requirement in roots]
    while pending:
        requirement, extra = pending.pop()
        if requirement.marker and not requirement.marker.evaluate({"extra": extra}):
            continue
        name = canonicalize_name(requirement.name)
        if name in found:
            continue
        distribution = metadata.distribution(requirement.name)
        found[name] = distribution
        for text in distribution.requires or []:
            child = Requirement(text)
            for wanted in requirement.extras or {""}:
                pending.append((child, wanted))
    return sorted(found.values(), key=lambda item: canonicalize_name(item.metadata["Name"]))


def license_files(distribution: metadata.Distribution) -> list[tuple[str, Path]]:
    """(name to save as, file) for each license file; nested ones keep their folder in the name."""
    files = []
    for entry in distribution.files or []:
        if entry.parts[0] == ".." or not any(word in entry.name.upper() for word in LICENSE_WORDS):
            continue
        if entry.suffix.lower() in {".py", ".pyc", ".pyi"}:
            continue
        located = Path(distribution.locate_file(entry))
        if located.is_file():
            parts = [part for part in entry.parts if not part.endswith(".dist-info") and part != "licenses"]
            files.append(("_".join(parts) or entry.name, located))
    return files


def declared_license(distribution: metadata.Distribution) -> str:
    data = distribution.metadata
    text = data.get("License-Expression") or data.get("License") or ""
    if text and "\n" not in text and len(text) <= 60:
        return text
    classifiers = [item.rsplit("::", 1)[-1].strip() for item in data.get_all("Classifier") or [] if item.startswith("License ::")]
    if classifiers:
        return ", ".join(classifiers)
    return text.splitlines()[0] if text else "ver o texto da licença na pasta"


def ffmpeg_notice() -> tuple[str, str]:
    from imageio_ffmpeg import get_ffmpeg_exe

    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

    def run(argument: str) -> str:
        result = subprocess.run([get_ffmpeg_exe(), argument], capture_output=True, check=True, timeout=30, creationflags=flags)
        return result.stdout.decode("utf-8", "replace")

    return run("-version"), run("-L")


def collect(destination: Path, roots: list[Requirement] | None = None, *, with_ffmpeg: bool = True) -> list[str]:
    """Write one folder per distribution plus an index. Returns the index lines."""
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    index = ["Licenças de terceiros incluídas no TMP2 BR Toolkit", ""]
    missing = []
    for distribution in runtime_distributions(roots if roots is not None else runtime_roots()):
        name = canonicalize_name(distribution.metadata["Name"])
        folder = destination / f"{name}-{distribution.version}"
        folder.mkdir()
        files = license_files(distribution)
        for saved_as, source in files:
            shutil.copyfile(source, folder / saved_as)
        if not files:
            if name not in DECLARED_ONLY:
                missing.append(name)
                continue
            (folder / "LICENSE.txt").write_text(DECLARED_ONLY[name] + "\n", encoding="utf-8")
        index.append(f"{distribution.metadata['Name']} {distribution.version}: {declared_license(distribution)}")
    if missing:
        raise SystemExit("Pacotes sem arquivo de licença: " + ", ".join(missing))

    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.is_file():
        (destination / "python").mkdir()
        shutil.copyfile(python_license, destination / "python" / "LICENSE.txt")
        index.append(f"Python {sys.version.split()[0]}: PSF-2.0")
    if with_ffmpeg:
        version, text = ffmpeg_notice()
        (destination / "ffmpeg").mkdir()
        (destination / "ffmpeg" / "LICENSE.txt").write_text(text, encoding="utf-8")
        (destination / "ffmpeg" / "VERSION.txt").write_text(version, encoding="utf-8")
        index.append(f"FFmpeg ({version.splitlines()[0]}): GPL-3.0-or-later nesta compilação; código-fonte em https://ffmpeg.org/download.html")
    index += [
        "",
        "Piper (piper-tts) e os dados do eSpeak NG que ele carrega estão sob a GPL-3.0-or-later.",
        "As vozes não acompanham o aplicativo: são baixadas pelo usuário, cada uma com a própria ficha.",
    ]
    (destination / "LEIA-ME.txt").write_text("\n".join(index) + "\n", encoding="utf-8")
    return index


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print("\n".join(collect(Path(sys.argv[1]))))
