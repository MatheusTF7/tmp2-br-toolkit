"""Write fictional installations shaped like the structure the local reader recognizes.

Every name, field and question here is invented. The tree only reproduces the generic shape:
a PT-BR catalog file next to a folder with one subfolder per position, where each subfolder
holds Ogg Vorbis tracks and a JSON index that ties each track to its spoken script.
"""

import json
from dataclasses import dataclass, field, replace
from pathlib import Path

DEFAULT_SAMPLE_RATE = 22050
DEFAULT_CHANNELS = 1


@dataclass(frozen=True)
class SyntheticSlot:
    id: str
    prompt: str
    options: tuple[str, ...]
    correct: int
    narration: str | None = None
    introduction: str | None = None

    @property
    def script(self) -> str:
        return self.narration or self.prompt


@dataclass(frozen=True)
class Layout:
    """Names used in the tree. Tests swap them to prove the reader ignores names."""

    locale_dir: tuple[str, ...] = ("conteudo", "pt-BR")
    other_locale_dir: tuple[str, ...] | None = ("conteudo", "en")
    catalog_name: str = "cartas.dados"
    rows_key: str = "cartas"
    id_key: str = "chave"
    prompt_key: str = "enunciado"
    script_key: str = "fala"
    intro_key: str = "abertura"
    options_key: str = "opcoes"
    option_text_key: str = "rotulo"
    option_flag_key: str = "certa"
    narration_audio: str = "voz.ogg"
    intro_audio: str = "abertura.ogg"
    links_name: str = "faixas.json"
    links_key: str = "faixas"
    link_track_key: str = "arquivo"
    link_script_key: str = "texto"


DEFAULT_SLOTS = (
    SyntheticSlot(
        "aurora",
        "Quantas patas tem uma aranha?",
        ("Seis", "Oito", "Dez", "Quatro"),
        1,
    ),
    SyntheticSlot(
        "brisa",
        "Qual planeta é conhecido como planeta vermelho?",
        ("Vênus", "Marte", "Mercúrio", "Netuno"),
        1,
        narration="Qual planeta do Sistema Solar ganhou o apelido de planeta vermelho?",
    ),
    SyntheticSlot(
        "cometa",
        "Em que continente fica o Egito?",
        ("Ásia", "Europa", "África", "Oceania"),
        2,
        narration="O Egito, terra das pirâmides, fica em qual continente?",
        introduction="Prepare o passaporte para uma viagem rápida.",
    ),
    SyntheticSlot(
        "duna",
        "Qual é o maior osso do corpo humano?",
        ("Úmero", "Tíbia", "Rádio", "Fêmur"),
        3,
        introduction="Agora, um pouco de anatomia.",
    ),
)


def vorbis_stub(sample_rate: int = DEFAULT_SAMPLE_RATE, channels: int = DEFAULT_CHANNELS) -> bytes:
    """Return a first Ogg page with a Vorbis identification header and no audio packets."""
    identification = (
        b"\x01vorbis"
        + (0).to_bytes(4, "little")
        + bytes([channels])
        + sample_rate.to_bytes(4, "little")
        + bytes(12)
        + b"\xb8\x01"
    )
    page = b"OggS\x00\x02" + bytes(8) + (1).to_bytes(4, "little") + bytes(8)
    return page + bytes([1, len(identification)]) + identification


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


@dataclass(frozen=True)
class SyntheticInstallation:
    root: Path
    layout: Layout
    slots: tuple[SyntheticSlot, ...]
    audio: bytes = field(repr=False)

    @property
    def catalog(self) -> Path:
        return self.root.joinpath(*self.layout.locale_dir, self.layout.catalog_name)

    def slot_dir(self, slot_id: str) -> Path:
        return self.catalog.with_suffix("") / slot_id

    def narration_audio(self, slot_id: str) -> Path:
        return self.slot_dir(slot_id) / self.layout.narration_audio

    def intro_audio(self, slot_id: str) -> Path:
        return self.slot_dir(slot_id) / self.layout.intro_audio

    def links(self, slot_id: str) -> Path:
        return self.slot_dir(slot_id) / self.layout.links_name

    def relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def read_catalog(self) -> dict:
        return json.loads(self.catalog.read_text(encoding="utf-8"))

    def write_catalog(self, data: dict) -> None:
        _write_json(self.catalog, data)

    def read_links(self, slot_id: str) -> list[dict]:
        return json.loads(self.links(slot_id).read_text(encoding="utf-8"))[self.layout.links_key]

    def write_links(self, slot_id: str, entries: list[dict]) -> None:
        _write_json(self.links(slot_id), {self.layout.links_key: entries})


def _row(slot: SyntheticSlot, layout: Layout) -> dict:
    return {
        layout.id_key: slot.id,
        layout.prompt_key: slot.prompt,
        layout.script_key: slot.script,
        layout.intro_key: slot.introduction or "",
        layout.options_key: [
            {layout.option_text_key: text, layout.option_flag_key: index == slot.correct}
            for index, text in enumerate(slot.options)
        ],
    }


def _write_locale(tree: SyntheticInstallation, locale_dir: tuple[str, ...]) -> None:
    layout = tree.layout
    located = replace(tree, layout=replace(layout, locale_dir=locale_dir))
    located.catalog.parent.mkdir(parents=True, exist_ok=True)
    located.write_catalog({"versao": 3, layout.rows_key: [_row(slot, layout) for slot in tree.slots]})

    for slot in tree.slots:
        located.slot_dir(slot.id).mkdir(parents=True)
        located.narration_audio(slot.id).write_bytes(tree.audio)
        entries = [{layout.link_track_key: Path(layout.narration_audio).stem, layout.link_script_key: slot.script}]
        if slot.introduction:
            located.intro_audio(slot.id).write_bytes(tree.audio)
            entries.append(
                {layout.link_track_key: Path(layout.intro_audio).stem, layout.link_script_key: slot.introduction}
            )
        located.write_links(slot.id, entries)

    # A JSON list in the same locale folder without a sibling folder must be ignored.
    _write_json(located.catalog.parent / "menus.json", {"itens": [{"rotulo": "Jogar"}, {"rotulo": "Sair"}]})


def write_installation(
    root: Path,
    slots: tuple[SyntheticSlot, ...] = DEFAULT_SLOTS,
    layout: Layout = Layout(),
    *,
    audio: bytes | None = None,
) -> SyntheticInstallation:
    """Create a new fictional installation in ``root``, which must not exist yet."""
    if len({slot.id for slot in slots}) != len(slots):
        raise ValueError("Cada posição fictícia precisa de um identificador único.")
    if Path(layout.narration_audio).stem.casefold() == Path(layout.intro_audio).stem.casefold():
        raise ValueError("Narração e introdução precisam de nomes de faixa distintos.")

    root.mkdir(parents=True)
    tree = SyntheticInstallation(root.resolve(), layout, tuple(slots), audio or vorbis_stub())
    _write_locale(tree, layout.locale_dir)
    if layout.other_locale_dir:
        _write_locale(tree, layout.other_locale_dir)
    (tree.root / "LEIA-ME.txt").write_text("Instalação fictícia para testes.\n", encoding="utf-8")
    return tree
