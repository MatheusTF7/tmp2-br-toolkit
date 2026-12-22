import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.json_patch import BOM, JsonStyle, detect_style, patch_json
from tmp2_br_toolkit.local_question_reader import discover_installation
from tmp2_br_toolkit.synthetic_installation import write_installation

RECORD = {
    "versao": 2,
    "itens": [
        {"id": "a1", "texto": "Qual é a cor do céu?", "certa": False, "nota": None, "caminho": "a/b"},
        {"id": "b2", "texto": "Diga \"olá\" com \\ barra", "certa": True, "peso": 1.5},
    ],
    "vazio": {},
    "lista": [],
}


def encode(record=RECORD, **options) -> bytes:
    return json.dumps(record, **options).encode("utf-8")


class JsonPatchTests(unittest.TestCase):
    def assert_single_edit(self, original: bytes, patched: bytes, old: str, new: str):
        text = original.decode("utf-8")
        self.assertEqual(text.count(old), 1)
        self.assertEqual(patched.decode("utf-8"), text.replace(old, new))

    def test_unchanged_values_return_the_same_bytes(self):
        for data in (
            encode(),
            encode(indent="\t", ensure_ascii=False).replace(b"\n", b"\r\n"),
            BOM + encode(separators=(",", ":")),
        ):
            changes = {("itens", 0, "texto"): "Qual é a cor do céu?", ("itens", 1, "certa"): True, ("versao",): 2}
            self.assertIs(patch_json(data, changes), data)

    def test_replaces_only_the_bytes_of_the_value(self):
        original = BOM + encode(indent="\t", ensure_ascii=False).replace(b"\n", b"\r\n")
        patched = patch_json(original, {("itens", 0, "texto"): "Qual é a capital do Piauí?"})
        self.assertTrue(patched.startswith(BOM))
        self.assert_single_edit(original[3:], patched[3:], '"Qual é a cor do céu?"', '"Qual é a capital do Piauí?"')

    def test_keeps_compact_layout_and_flips_booleans_inside_lists(self):
        original = encode(separators=(",", ":"), ensure_ascii=False)
        patched = patch_json(original, {("itens", 0, "certa"): True, ("itens", 1, "certa"): False})
        self.assertEqual(
            patched.decode("utf-8"),
            original.decode("utf-8").replace('"certa":false', '"certa":X').replace('"certa":true', '"certa":false')
            .replace('"certa":X', '"certa":true'),
        )

    def test_writes_accents_in_the_style_of_the_file(self):
        escaped = encode()
        patched = patch_json(escaped, {("itens", 0, "texto"): "Pão"})
        self.assertIn(b'"P\\u00e3o"', patched)

        raw = encode(ensure_ascii=False)
        self.assertIn('"Pão"'.encode(), patch_json(raw, {("itens", 0, "texto"): "Pão"}))

        upper = escaped.replace(b"\\u00e9", b"\\u00E9")
        self.assertIn(b'"P\\u00E3o"', patch_json(upper, {("itens", 0, "texto"): "Pão"}))

    def test_keeps_escaped_slashes(self):
        original = encode().replace(b"a/b", b"a\\/b")
        self.assertTrue(detect_style(original).escape_slash)
        self.assertIn(b'"c\\/d"', patch_json(original, {("itens", 0, "caminho"): "c/d"}))

    def test_file_without_accents_follows_the_given_preference(self):
        original = encode({"texto": "Sem acento"})
        self.assertEqual(detect_style(original), JsonStyle(ensure_ascii=None))
        self.assertEqual(patch_json(original, {("texto",): "Céu"}), b'{"texto": "C\\u00e9u"}')
        self.assertEqual(patch_json(original, {("texto",): "Céu"}, prefer_ascii=False), '{"texto": "Céu"}'.encode())

    def test_values_with_escaped_quotes_and_keys_with_escapes(self):
        original = b'{"t\\u00edtulo": "a \\"b\\" \\\\", "x": [ "]", "}" , {"t\\u00edtulo": 1} ]}'
        patched = patch_json(original, {("título",): "novo", ("x", 2, "título"): 2})
        self.assertEqual(patched, b'{"t\\u00edtulo": "novo", "x": [ "]", "}" , {"t\\u00edtulo": 2} ]}')

    def test_applies_several_changes_in_one_file(self):
        original = encode(indent=2)
        changes = {
            ("itens", 1, "texto"): "Segunda",
            ("itens", 0, "texto"): "Primeira",
            ("itens", 0, "nota"): "agora com nota",
            ("itens", 1, "peso"): 2,
        }
        patched = json.loads(patch_json(original, changes))
        self.assertEqual([item["texto"] for item in patched["itens"]], ["Primeira", "Segunda"])
        self.assertEqual(patched["itens"][0]["nota"], "agora com nota")
        self.assertEqual(patched["itens"][1]["peso"], 2)

    def test_rejects_missing_paths_containers_and_non_scalar_values(self):
        original = encode()
        with self.assertRaises(KeyError):
            patch_json(original, {("itens", 5, "texto"): "x"})
        with self.assertRaises(KeyError):
            patch_json(original, {("itens", "0", "texto"): "x"})
        with self.assertRaises(TypeError):
            patch_json(original, {("itens", 0): "x"})
        with self.assertRaises(TypeError):
            patch_json(original, {("itens", 0, "texto"): ["x"]})

    def test_refuses_to_guess_between_repeated_keys(self):
        original = b'{"a": {"texto": "um", "texto": "dois"}, "b": 1}'
        with self.assertRaisesRegex(ValueError, "repetida"):
            patch_json(original, {("a", "texto"): "tres"})
        self.assertEqual(patch_json(original, {("b",): 3}), b'{"a": {"texto": "um", "texto": "dois"}, "b": 3}')


class SlotMapPatchTests(unittest.TestCase):
    def setUp(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-patch-"))
        self.addCleanup(shutil.rmtree, workspace)
        self.tree = write_installation(workspace / "instalacao")

    def test_slot_map_paths_rewrite_one_position_in_place(self):
        tree = self.tree
        before = discover_installation(inventory_folder(tree.root))
        slot = before.slot_maps["brisa"]
        others = {path: (tree.root / path).read_bytes() for path in inventory_folder(tree.root)["files"]}

        options = ["Saturno", "Urano", "Júpiter", "Marte"]
        catalog_changes = {
            (*slot.row, slot.prompt_key): "Qual planeta tem os anéis mais visíveis?",
            (*slot.row, slot.script_key): "Que planeta é famoso pelos seus anéis?",
        }
        for index, text in enumerate(options):
            catalog_changes[(*slot.row, slot.options_key, index, slot.option_text_key)] = text
            catalog_changes[(*slot.row, slot.options_key, index, slot.option_flag_key)] = index == 0
        index_changes = {(*slot.narration.entry, slot.narration.script_key): "Que planeta é famoso pelos seus anéis?"}

        for path, changes in ((slot.catalog.path, catalog_changes), (slot.narration.index.path, index_changes)):
            target = tree.root / path
            target.write_bytes(patch_json(target.read_bytes(), changes, prefer_ascii=False))
            del others[path]

        after = discover_installation(inventory_folder(tree.root))
        changed = next(position for position in after.positions if position["id"] == "brisa")
        self.assertEqual(changed["prompt"], "Qual planeta tem os anéis mais visíveis?")
        self.assertEqual(changed["narrationScript"], "Que planeta é famoso pelos seus anéis?")
        self.assertEqual(changed["options"], options)
        self.assertEqual(changed["correctIndex"], 0)
        self.assertEqual(after.slot_maps["brisa"].row, slot.row)
        self.assertEqual(
            [position for position in after.positions if position["id"] != "brisa"],
            [position for position in before.positions if position["id"] != "brisa"],
        )
        self.assertEqual({path: (tree.root / path).read_bytes() for path in others}, others)


if __name__ == "__main__":
    unittest.main()
