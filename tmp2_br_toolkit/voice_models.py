"""Download and manage the local voice used for narration."""

import hashlib
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from threading import Lock, Thread
from urllib.request import urlopen
from uuid import uuid4

CHUNK_SIZE = 256 * 1024


@dataclass(frozen=True)
class ModelFile:
    name: str
    size: int
    sha256: str


@dataclass(frozen=True)
class VoiceModel:
    key: str
    label: str
    url: str
    files: tuple[ModelFile, ...]
    credits: str = ""  # origin and licenses, shown next to the voice

    @property
    def identity(self) -> str:
        """Name plus weights hash: changes whenever the voice would sound different."""
        weights = next(file for file in self.files if file.name.endswith(".onnx"))
        return f"{self.key}:{weights.sha256[:16]}"


FABER = VoiceModel(
    key="pt_BR-faber-medium",
    label="Faber · Português do Brasil",
    credits=(
        "Dados de treino em CC0 (OHF-Voice/voice-datasets). Ajustada a partir do modelo base hifi_tts_92, "
        "com a voz de Cori Samuel (leitora 92 do Hi-Fi TTS, CC BY 4.0, a partir de audiolivros do LibriVox)."
    ),
    url=(
        "https://huggingface.co/rhasspy/piper-voices/resolve/"
        "0ca208afc2a2ee102b1e961e72e0a7e4907be3d0/pt/pt_BR/faber/medium"
    ),
    files=(
        ModelFile(
            "pt_BR-faber-medium.onnx", 63221984,
            "75e913eb463db0b6ac7ddf68d3e4c9ac19ace36dc3b710a81039b448352b8ffc",
        ),
        ModelFile(
            "pt_BR-faber-medium.onnx.json", 6257,
            "6b6801319e5a70aa4d75c63343515f55d1cd671ecd1ac511586bc16216812261",
        ),
        ModelFile(
            "MODEL_CARD", 456,
            "a99caaa7e04fea58294ba4dea46a7ba07fa1f7902c6dff65b6ea2be0e98c5132",
        ),
    ),
)

CADU = VoiceModel(
    key="pt_BR-cadu-medium",
    label="Cadu · Português do Brasil",
    credits="Dados de treino em CC0 (OHF-Voice/voice-datasets).",
    url=(
        "https://huggingface.co/rhasspy/piper-voices/resolve/"
        "0ca208afc2a2ee102b1e961e72e0a7e4907be3d0/pt/pt_BR/cadu/medium"
    ),
    files=(
        ModelFile(
            "pt_BR-cadu-medium.onnx", 63221984,
            "d5a662e3f606d5a49dd29ba9ce90c304ae45dd9543f8b0c773bcb0de282499de",
        ),
        ModelFile(
            "pt_BR-cadu-medium.onnx.json", 6256,
            "28c27ae86debf5e304176c5be533bbb3a483e456f42272eeb7dbfede48dae741",
        ),
        ModelFile(
            "MODEL_CARD", 420,
            "ccd97b4369f50e6fba3a4fb730643ef2675f87b43c5d22298404c58f8204a375",
        ),
    ),
)


class VoiceModelManager:
    def __init__(self, root: Path, model: VoiceModel = FABER):
        self.root = root
        self.model = model
        self._lock = Lock()
        self._downloading = False
        self._received = 0
        self._error = ""

    @property
    def folder(self) -> Path:
        return self.root / self.model.key

    def _installed(self) -> bool:
        for file in self.model.files:
            path = self.folder / file.name
            if not path.is_file() or path.stat().st_size != file.size:
                return False
        return True

    def status(self) -> dict:
        with self._lock:
            return self._status()

    def installed_model_path(self) -> Path:
        with self._lock:
            if self._downloading or not self._installed():
                raise ValueError("Baixe esta voz na aba Modelos antes de usá-la.")
            return self.folder / f"{self.model.key}.onnx"

    def _status(self) -> dict:
        if self._downloading:
            state = "downloading"
        else:
            try:
                state = "installed" if self._installed() else "available"
            except OSError:
                state = "available"
        return {
            "key": self.model.key,
            "label": self.model.label,
            "credits": self.model.credits,
            "total": sum(file.size for file in self.model.files),
            "received": self._received,
            "state": state,
            "error": self._error,
        }

    def start_download(self) -> dict:
        with self._lock:
            status = self._status()
            if status["state"] != "available":
                return status
            self._error = ""
            self._received = 0
            self._downloading = True
            try:
                Thread(target=self._install, daemon=True).start()
            except RuntimeError:
                self._downloading = False
                self._error = "Não foi possível iniciar o download. Tente novamente."
            return self._status()

    def _install(self) -> None:
        error = ""
        try:
            staging = self.root / f".piper-{uuid4().hex}"
            staging.mkdir(parents=True)
            try:
                for file in self.model.files:
                    self._download_file(file, staging / file.name)
                self.folder.mkdir(exist_ok=True)
                if self.folder.resolve() != self.root.resolve() / self.model.key:
                    raise OSError("Pasta do modelo redirecionada.")
                for file in self.model.files:
                    (staging / file.name).replace(self.folder / file.name)
            finally:
                for file in self.model.files:
                    (staging / file.name).unlink(missing_ok=True)
                staging.rmdir()
        except (OSError, ValueError, HTTPException) as failure:
            error = f"Não foi possível instalar o modelo. {failure}"
        finally:
            with self._lock:
                self._downloading = False
                self._error = error

    def _download_file(self, file: ModelFile, destination: Path) -> None:
        digest = hashlib.sha256()
        received = 0
        url = f"{self.model.url}/{file.name}?download=true"
        with urlopen(url, timeout=30) as response, destination.open("wb") as output:
            while chunk := response.read(CHUNK_SIZE):
                received += len(chunk)
                if received > file.size:
                    raise ValueError(f"Tamanho inesperado para {file.name}.")
                digest.update(chunk)
                output.write(chunk)
                with self._lock:
                    self._received += len(chunk)
        if received != file.size or digest.hexdigest() != file.sha256:
            raise ValueError(f"A verificação de integridade falhou para {file.name}.")

    def remove(self) -> dict:
        with self._lock:
            if self._downloading:
                return self._status()
            self._error = ""
            try:
                if self.folder.resolve() != self.root.resolve() / self.model.key:
                    raise OSError("Pasta do modelo redirecionada.")
                for file in self.model.files:
                    (self.folder / file.name).unlink(missing_ok=True)
            except OSError as failure:
                self._error = f"Não foi possível remover o modelo. {failure}"
            return self._status()


class VoiceLibrary:
    def __init__(self, root: Path, models: tuple[VoiceModel, ...] = (FABER, CADU)):
        self._managers = {model.key: VoiceModelManager(root, model) for model in models}
        self._preference = root / "active-voice.txt"

    def model(self, key: str) -> VoiceModelManager:
        if not isinstance(key, str) or key not in self._managers:
            raise ValueError("Modelo de voz desconhecido.")
        return self._managers[key]

    def _preferred(self) -> str:
        try:
            return self._preference.read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            return ""

    def status(self) -> dict:
        models = [manager.status() for manager in self._managers.values()]
        installed = [model["key"] for model in models if model["state"] == "installed"]
        preferred = self._preferred()
        active = preferred if preferred in installed else next(iter(installed), None)
        return {"models": models, "active": active}

    def select(self, key: str) -> None:
        self.model(key).installed_model_path()
        pending = self._preference.with_name(f".active-voice-{uuid4().hex}")
        try:
            pending.write_text(key + "\n", encoding="utf-8")
            pending.replace(self._preference)
        finally:
            pending.unlink(missing_ok=True)

    def remove(self, key: str) -> None:
        status = self.model(key).remove()
        if status["state"] == "available" and not status["error"] and self._preferred() == key:
            self._preference.unlink(missing_ok=True)

    def active_model(self) -> VoiceModelManager:
        active = self.status()["active"]
        if active is None:
            raise ValueError("Baixe uma voz na aba Modelos antes de gerar a narração.")
        return self.model(active)
