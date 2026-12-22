# PyInstaller spec: one folder ("onedir") build of the desktop app.
# Build with packaging/build.ps1, which also collects licenses, runs the self-test and zips it.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata

ROOT = Path(SPECPATH).parent
NAME = "TMP2 BR Toolkit"

PACKAGE = ROOT / "tmp2_br_toolkit"
datas = [(str(PACKAGE / "ui"), "tmp2_br_toolkit/ui"),
         (str(PACKAGE / "catalogo-inicial.json"), "tmp2_br_toolkit")]
datas += collect_data_files("piper_tts", excludes=["train/**", "templates/**", "img/**"])  # espeak-ng data
datas += collect_data_files("imageio_ffmpeg", includes=["binaries/*"])  # ffmpeg used to encode Ogg Vorbis
for distribution in ("pywebview", "piper-tts", "onnxruntime", "imageio-ffmpeg", "numpy"):
    datas += copy_metadata(distribution)  # versions shown in the diagnostic report

analysis = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=collect_dynamic_libs("onnxruntime"),
    datas=datas,
    hiddenimports=["piper_tts.phonemize_espeak", "piper_tts.espeakbridge"],
    excludes=["tkinter", "matplotlib", "torch", "lightning", "piper_tts.train", "pytest", "IPython"],
    noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    console=False,
    upx=False,
)
COLLECT(exe, analysis.binaries, analysis.datas, name=NAME, upx=False)
