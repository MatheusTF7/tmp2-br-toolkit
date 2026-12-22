"""Draft questions written by a local language model. They always enter the library as drafts.

A ``DraftProvider`` turns chat messages plus a JSON Schema into JSON text. The first provider talks to a
local server with an OpenAI-compatible API (llama.cpp's ``llama-server`` with a GGUF model, Ollama or
LM Studio) and constrains the answer to the schema. Only addresses on this machine are accepted, so the
prompts and the library never leave the computer.

Every generated question goes through the same rules as an imported one, plus a duplicate check against
the library, the installed positions and the rest of the run. Nothing here approves a question.
"""

from __future__ import annotations

import json
import random
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from .installation_state import write_local_json
from .questions import DIFFICULTIES, find_similar, normalized_text, validate_content

SOURCE = "gerada"
MAX_COUNT = 500
CHUNK = 5  # questions per request: small models keep quality better in short answers
MAX_PARALLEL = 4
MAX_PROMPT = 160
MAX_OPTION = 60
AVOID_LIMIT = 40
# Usual addresses of local servers, tried in order when nothing is configured.
KNOWN_SERVERS = (
    ("Ollama", "http://127.0.0.1:11434"),
    ("llama.cpp (llama-server)", "http://127.0.0.1:8080"),
    ("LM Studio", "http://127.0.0.1:1234"),
)
DIFFICULTY_LABELS = {"facil": "fácil", "media": "média", "dificil": "difícil"}

SYSTEM_PROMPT = """Você escreve perguntas de múltipla escolha para um jogo de trivia jogado em festas, em português do Brasil.
Regras para cada pergunta:
- Exatamente uma alternativa correta. As erradas são plausíveis, do mesmo tipo da correta e claramente erradas para quem sabe a resposta.
- Alternativas curtas (até 60 caracteres), sem "todas as anteriores", "nenhuma das anteriores" nem alternativas repetidas.
- Fatos estáveis e verificáveis. Nada que mude com o tempo, como recordes, cargos atuais, preços ou "o mais recente".
- Nada ofensivo, nenhuma pessoa privada e nenhuma pergunta sobre o próprio jogo.
- O enunciado é uma pergunta completa, com até 160 caracteres, terminada em "?".
- topic é o tema em poucas palavras; difficulty é facil, media ou dificil.
Responda somente com o JSON pedido."""


class DraftError(RuntimeError):
    """A problem the person can act on: the server is closed, the model is missing, the answer is unusable."""


class DraftProvider(Protocol):
    label: str

    def complete(self, messages: list[dict], schema: dict) -> str:
        """Return the model's answer, JSON text that follows ``schema``."""


def is_local_url(url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return False
    if parts.hostname == "localhost":
        return True
    try:
        return ip_address(parts.hostname).is_loopback
    except ValueError:
        return False


def _local_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    url = url.removesuffix("/v1")
    if not is_local_url(url):
        raise DraftError("Use um servidor nesta máquina, por exemplo http://127.0.0.1:11434. Endereços externos não são aceitos.")
    return url


class LocalChatProvider:
    """A local server with the OpenAI-compatible ``/v1/chat/completions`` and ``/v1/models`` routes."""

    def __init__(self, url: str, model: str, *, timeout: float = 600, temperature: float = 0.8):
        self.url = _local_url(url)
        if not model or not model.strip():
            raise DraftError("Escolha o modelo do servidor.")
        self.model = model.strip()
        self.timeout = timeout
        self.temperature = temperature
        self.label = self.model

    def _request(self, path: str, payload: dict | None = None, timeout: float | None = None) -> dict:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(self.url + path, data=data, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:300]
            raise DraftError(f"O servidor do modelo recusou o pedido ({error.code}). {detail}".strip()) from error
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            raise DraftError(f"Não foi possível falar com o servidor do modelo em {self.url}. Confira se ele está aberto.") from error
        except json.JSONDecodeError as error:
            raise DraftError("O servidor do modelo respondeu algo que não é JSON.") from error

    def complete(self, messages: list[dict], schema: dict) -> str:
        answer = self._request("/v1/chat/completions", {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "stream": False,
            "response_format": {"type": "json_schema", "json_schema": {"name": "perguntas", "strict": True, "schema": schema}},
        })
        try:
            return answer["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise DraftError("A resposta do servidor não trouxe o texto do modelo.") from error


def list_models(url: str, timeout: float = 3) -> list[str]:
    """Model names a local server offers. Raises DraftError when it does not answer."""
    provider_url = _local_url(url)
    request = urllib.request.Request(provider_url + "/v1/models")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as error:
        raise DraftError(f"Nenhum servidor de modelo respondeu em {provider_url}.") from error
    return sorted(item["id"] for item in data.get("data", []) if isinstance(item, dict) and item.get("id"))


def detect_server(timeout: float = 1) -> dict | None:
    for name, url in KNOWN_SERVERS:
        try:
            return {"name": name, "url": url, "models": list_models(url, timeout)}
        except DraftError:
            continue
    return None


# Settings --------------------------------------------------------------------------------------


def load_settings(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict) or not is_local_url(str(data.get("url", ""))):
        return {}
    return {"url": data["url"], "model": str(data.get("model") or "")}


def save_settings(path: Path, url: str, model: str) -> dict:
    settings = {"url": _local_url(url), "model": (model or "").strip()}
    if not settings["model"]:
        raise DraftError("Escolha o modelo do servidor.")
    write_local_json(path, settings)
    return settings


# Generation ------------------------------------------------------------------------------------


TOPIC_PRESETS = {
    "geral": ("Conhecimentos gerais",
              "de conhecimentos gerais (história, geografia, ciências, artes, esportes e língua portuguesa), com temas variados"),
    "todos": ("Todos os temas",
              "de temas variados, misturando conhecimentos gerais, cultura pop e cultura nerd/geek"),
    "pop": ("Cultura pop",
            "de cultura pop: música, cinema, séries e TV, celebridades, internet e memes, com espaço para o Brasil"),
    "geek": ("Cultura nerd/geek",
             ("de cultura nerd e geek: videogames, animes e mangás, quadrinhos e super-heróis, ficção científica, "
              "fantasia, RPG e tecnologia")),
}
POP_GUIDANCE = ("Use obras, personagens e fatos conhecidos do grande público, com respostas que não mudam com o tempo "
                "(ano de lançamento, autor, personagem, franquia), e evite detalhes obscuros.")


@dataclass(frozen=True)
class DraftRequest:
    count: int = 5
    topic: str | None = None
    difficulty: str | None = None
    options: int = 4
    preset: str | None = None  # a key of TOPIC_PRESETS; a free ``topic`` takes its place
    parallel: int = 1  # requests sent to the server at the same time

    def checked(self) -> DraftRequest:
        if type(self.count) is not int or not 1 <= self.count <= MAX_COUNT:
            raise DraftError(f"Peça de 1 a {MAX_COUNT} perguntas por vez.")
        if self.options not in (3, 4):
            raise DraftError("As perguntas têm 3 ou 4 alternativas.")
        if self.difficulty is not None and self.difficulty not in DIFFICULTIES:
            raise DraftError("Dificuldade inválida.")
        if type(self.parallel) is not int or not 1 <= self.parallel <= MAX_PARALLEL:
            raise DraftError(f"Use de 1 a {MAX_PARALLEL} pedidos simultâneos.")
        topic = (self.topic or "").strip() or None
        if topic is not None and len(topic) > 80:
            raise DraftError("Tema longo demais.")
        preset = None if topic else (self.preset or "geral")
        if preset is not None and preset not in TOPIC_PRESETS:
            raise DraftError("Tema pré-definido desconhecido.")
        return DraftRequest(self.count, topic, self.difficulty, self.options, preset, self.parallel)

    @property
    def subject(self) -> str:
        return f'sobre o tema "{self.topic}"' if self.topic else TOPIC_PRESETS[self.preset or "geral"][1]


def draft_schema(count: int, options: int) -> dict:
    question = {
        "type": "object",
        "additionalProperties": False,
        "required": ["topic", "difficulty", "prompt", "options", "correctIndex"],
        "properties": {
            "topic": {"type": "string", "maxLength": 80},
            "difficulty": {"type": "string", "enum": list(DIFFICULTIES)},
            "prompt": {"type": "string", "minLength": 10, "maxLength": MAX_PROMPT},
            "options": {"type": "array", "minItems": options, "maxItems": options,
                        "items": {"type": "string", "minLength": 1, "maxLength": MAX_OPTION}},
            "correctIndex": {"type": "integer", "minimum": 0, "maximum": options - 1},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["questions"],
        "properties": {"questions": {"type": "array", "minItems": 1, "maxItems": count, "items": question}},
    }


def draft_messages(request: DraftRequest, count: int, avoid: list[str]) -> list[dict]:
    level = f", de dificuldade {DIFFICULTY_LABELS[request.difficulty]}" if request.difficulty else ""
    lines = [f"Escreva {count} pergunta(s) {request.subject}{level}, cada uma com {request.options} alternativas."]
    if request.preset in ("pop", "geek", "todos"):
        lines.append(POP_GUIDANCE)
    if avoid:
        lines.append("Não repita nem reescreva estas perguntas, que já existem:")
        lines += [f"- {text}" for text in avoid[-AVOID_LIMIT:]]
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


def _content(item: dict, request: DraftRequest, rng: random.Random) -> dict:
    """Clean one generated question. Raises ValueError with the reason it is unusable."""
    if not isinstance(item, dict):
        raise ValueError("item fora do formato")  # noqa: TRY004 - reported as a rejection reason, never raised further
    content = validate_content({
        "topic": request.topic or item.get("topic") or None,
        "difficulty": request.difficulty or item.get("difficulty") or None,
        "prompt": item.get("prompt"),
        "options": item.get("options"),
        "correctIndex": item.get("correctIndex"),
        # The narration repeats the prompt, as in almost every original position: a model's paraphrase
        # can change the meaning. The editor can still give it a spoken version before approval.
        "narrationScript": item.get("prompt"),
    })
    if len(content["options"]) != request.options:
        raise ValueError(f"tem {len(content['options'])} alternativas em vez de {request.options}")
    if len(content["prompt"]) > MAX_PROMPT:
        raise ValueError("texto longo demais")
    if any(len(option) > MAX_OPTION for option in content["options"]):
        raise ValueError("alternativa longa demais")
    if any(normalized_text(option) in ("todas as anteriores", "nenhuma das anteriores") for option in content["options"]):
        raise ValueError("usa todas ou nenhuma das anteriores")
    # Models tend to put the answer first: shuffle so the correct position carries no hint.
    correct = content["options"][content["correctIndex"]]
    options = content["options"][:]
    rng.shuffle(options)
    content["options"], content["correctIndex"] = options, options.index(correct)
    return content


def _questions(text: str) -> list | None:
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None
    items = data.get("questions") if isinstance(data, dict) else None
    return items if isinstance(items, list) else None


def request_budget(count: int) -> int:
    """Requests allowed for ``count`` questions: one per chunk plus room for rejected answers."""
    chunks = -(-count // CHUNK)
    return chunks + max(2, chunks // 2)


@dataclass
class DraftRun:
    """Progress of one generation; the job threads fill it, the interface polls it."""

    request: DraftRequest
    state: str = "running"
    requests: int = 0
    created: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    error: str | None = None
    cancel: bool = False
    approved: int = 0
    # Narration made alongside, by the caller's audio queue.
    audio_enabled: bool = False
    audio_active: bool = False
    audio_total: int = 0
    audio_done: int = 0
    audio_failed: int = 0
    audio_error: str | None = None

    def snapshot(self) -> dict:
        state = "running" if self.state == "running" or self.audio_active else self.state
        return {
            "state": state, "generation": self.state, "requests": self.requests,
            "budget": request_budget(self.request.count), "requested": self.request.count,
            "created": list(self.created), "rejected": list(self.rejected), "error": self.error, "approved": self.approved,
            "audio": {"enabled": self.audio_enabled, "total": self.audio_total, "done": self.audio_done,
                      "failed": self.audio_failed, "error": self.audio_error},
        }


def generate_drafts(provider: DraftProvider, request: DraftRequest, store, *, installed: list[dict] | None = None,
                    run: DraftRun | None = None, rng: random.Random | None = None,
                    on_created: Callable[[dict], None] | None = None, approve: bool = False) -> DraftRun:
    """Ask for ``request.count`` questions, ``CHUNK`` per request and ``request.parallel`` requests at a time,
    and save the usable ones as drafts. ``on_created`` receives each saved question as soon as it exists.

    With ``approve``, each one is approved right away as a bulk approval without individual review,
    which the library marks as such: only the person's explicit choice turns this on.
    """
    request = request.checked()
    run = run or DraftRun(request)
    rng = rng or random.Random()
    positions = [(item["id"], item["prompt"]) for item in installed or []]
    known = [(item["id"], item["prompt"]) for item in store.list_questions()]
    topic_prompts = [prompt for _, prompt in known] if not request.topic else [
        item["prompt"] for item in store.list_questions(topic=request.topic)]
    avoid = topic_prompts[-AVOID_LIMIT:]
    lock = threading.Lock()
    note = f"Rascunho gerado localmente pelo modelo {provider.label}. Confira os fatos antes de aprovar."
    budget = request_budget(request.count)

    def ask(count: int, snapshot: list[str]) -> str:
        return provider.complete(draft_messages(request, count, snapshot), draft_schema(count, request.options))

    def keep(items: list, wanted: int) -> None:
        for item in items[:wanted]:
            if len(run.created) >= request.count:
                return
            prompt = item.get("prompt", "") if isinstance(item, dict) else ""
            try:
                content = _content(item, request, rng)
            except ValueError as error:
                run.rejected.append({"prompt": prompt, "reason": f"Descartada: {error}."})
                continue
            if find_similar(content["prompt"], known) or (positions and find_similar(content["prompt"], positions)):
                run.rejected.append({"prompt": content["prompt"], "reason": "Descartada: parecida com uma pergunta que já existe."})
                avoid.append(content["prompt"])
                continue
            content["notes"] = note
            created = store.create(content, source=SOURCE)
            if approve:
                store.bulk([created["id"]], "approve_waived")
                run.approved += 1
            known.append((created["id"], content["prompt"]))
            avoid.append(content["prompt"])
            summary = {"id": created["id"], "prompt": content["prompt"], "topic": content["topic"], "approved": approve}
            run.created.append(summary)
            if on_created:
                on_created(created)

    pending: dict = {}
    try:
        with ThreadPoolExecutor(max_workers=request.parallel, thread_name_prefix="toolkit-draft") as pool:
            while True:
                with lock:
                    promised = sum(pending.values())
                    while (not run.cancel and run.requests < budget and len(pending) < request.parallel
                           and len(run.created) + promised < request.count):
                        count = min(CHUNK, request.count - len(run.created) - promised)
                        run.requests += 1
                        pending[pool.submit(ask, count, list(avoid))] = count
                        promised += count
                if not pending:
                    break
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    wanted = pending.pop(future)
                    text = future.result()  # a DraftError stops the whole run
                    if run.cancel:
                        continue
                    items = _questions(text)
                    with lock:
                        if items is None:
                            run.rejected.append({"prompt": "", "reason": "A resposta do modelo veio fora do formato pedido."})
                        else:
                            keep(items, wanted)
        run.state = "cancelled" if run.cancel else "done"
    except DraftError as error:
        run.cancel = True  # requests still queued give up
        run.state, run.error = "error", str(error)
    return run
