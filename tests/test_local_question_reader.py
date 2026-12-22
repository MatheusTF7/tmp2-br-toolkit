import hashlib
import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from tmp2_br_toolkit.audio_format import read_audio_format
from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.local_question_reader import (
    discover_installation,
    discover_local_position,
)
from tmp2_br_toolkit.synthetic_installation import (
    DEFAULT_SLOTS,
    Layout,
    SyntheticSlot,
    vorbis_stub,
    write_installation,
)

UNRELATED_NAMES = Layout(
    locale_dir=("Recursos", "PT-br", "pacote"),
    other_locale_dir=("Recursos", "es", "pacote"),
    catalog_name="lista.bundle",
    rows_key="r",
    id_key="k",
    prompt_key="t1",
    script_key="t2",
    intro_key="t3",
    options_key="o",
    option_text_key="v",
    option_flag_key="ok",
    narration_audio="principal.bin",
    intro_audio="extra.snd",
    links_name="indice.txt",
    links_key="linhas",
    link_track_key="nome",
    link_script_key="roteiro",
)


def follow(data, path):
    for step in path:
        data = data[step]
    return data


class LocalQuestionReaderTests(unittest.TestCase):
    def setUp(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-local-"))
        self.addCleanup(shutil.rmtree, workspace)
        self.workspace = workspace
        self.tree = write_installation(workspace / "instalacao")

    def discover(self, tree=None):
        return discover_local_position(inventory_folder((tree or self.tree).root))

    def ids(self, discovery):
        return [position["id"] for position in discovery["positions"]]

    def reason(self, discovery, position_id):
        return next(item["reason"] for item in discovery["blocked"] if item["position"] == position_id)

    def assert_matches_slots(self, tree, discovery):
        positions = {position["id"]: position for position in discovery["positions"]}
        self.assertEqual(set(positions), {slot.id for slot in tree.slots})
        for slot in tree.slots:
            position = positions[slot.id]
            self.assertEqual(position["prompt"], slot.prompt)
            self.assertEqual(position["narrationScript"], slot.script)
            self.assertEqual(position["options"], list(slot.options))
            self.assertEqual(position["correctIndex"], slot.correct)
            self.assertEqual(position["audio"], tree.relative(tree.narration_audio(slot.id)))
            self.assertEqual(position["audioType"], "audio/ogg")
            if slot.introduction:
                self.assertEqual(
                    position["introduction"],
                    {"script": slot.introduction, "audio": tree.relative(tree.intro_audio(slot.id))},
                )
            else:
                self.assertNotIn("introduction", position)

    def assert_track(self, tree, track, audio_path, script):
        self.assertEqual(track.audio.path, tree.relative(audio_path))
        self.assertEqual(track.audio.sha256, hashlib.sha256(audio_path.read_bytes()).hexdigest())
        self.assertEqual(track.format, read_audio_format(tree.audio))
        index_path = tree.root / track.index.path
        self.assertEqual(track.index.sha256, hashlib.sha256(index_path.read_bytes()).hexdigest())
        entry = follow(json.loads(index_path.read_text(encoding="utf-8")), track.entry)
        self.assertEqual(entry[track.name_key], audio_path.stem)
        self.assertEqual(entry[track.script_key], script)

    def assert_slot_maps_locate_every_value(self, tree):
        discovery = discover_installation(inventory_folder(tree.root))
        self.assertEqual(set(discovery.slot_maps), {slot.id for slot in tree.slots})
        catalog_bytes = tree.catalog.read_bytes()
        catalog = json.loads(catalog_bytes)
        for slot in tree.slots:
            slot_map = discovery.slot_maps[slot.id]
            self.assertEqual(slot_map.catalog.path, tree.relative(tree.catalog))
            self.assertEqual(slot_map.catalog.sha256, hashlib.sha256(catalog_bytes).hexdigest())
            row = follow(catalog, slot_map.row)
            self.assertEqual(row[slot_map.prompt_key], slot.prompt)
            self.assertEqual(row[slot_map.script_key], slot.script)
            options = row[slot_map.options_key]
            self.assertEqual([option[slot_map.option_text_key] for option in options], list(slot.options))
            self.assertEqual([option[slot_map.option_flag_key] for option in options].index(True), slot.correct)
            self.assert_track(tree, slot_map.narration, tree.narration_audio(slot.id), slot.script)
            if slot.introduction:
                self.assertEqual(row[slot_map.intro_key], slot.introduction)
                self.assert_track(tree, slot_map.introduction, tree.intro_audio(slot.id), slot.introduction)
            else:
                self.assertIsNone(slot_map.intro_key)
                self.assertIsNone(slot_map.introduction)

    def test_resolves_every_role_of_each_position(self):
        discovery = self.discover()
        self.assertEqual(discovery["blocked"], [])
        self.assert_matches_slots(self.tree, discovery)

    def test_lists_divergent_scripts_and_introductions_first(self):
        self.assertEqual(self.ids(self.discover()), ["cometa", "brisa", "duna", "aurora"])

    def test_does_not_depend_on_file_or_field_names(self):
        tree = write_installation(self.workspace / "outra", layout=UNRELATED_NAMES)
        self.assert_matches_slots(tree, self.discover(tree))

    def test_slot_maps_locate_every_value_and_hash_every_file(self):
        self.assert_slot_maps_locate_every_value(self.tree)

    def test_slot_maps_do_not_depend_on_file_or_field_names(self):
        self.assert_slot_maps_locate_every_value(write_installation(self.workspace / "outra", layout=UNRELATED_NAMES))

    def test_slot_map_lists_each_affected_file_once(self):
        slot_maps = discover_installation(inventory_folder(self.tree.root)).slot_maps
        self.assertEqual(
            [ref.path for ref in slot_maps["cometa"].files],
            [self.tree.relative(path) for path in (
                self.tree.catalog, self.tree.links("cometa"),
                self.tree.narration_audio("cometa"), self.tree.intro_audio("cometa"),
            )],
        )
        self.assertEqual(len(slot_maps["aurora"].files), 3)

    def test_interface_payload_is_json_without_slot_maps(self):
        payload = self.discover()
        self.assertEqual(set(payload), {"positions", "blocked"})
        json.dumps(payload)

    def test_reads_only_the_pt_br_locale(self):
        shutil.rmtree(self.tree.catalog.with_suffix(""))
        self.tree.catalog.unlink()
        discovery = self.discover()
        self.assertEqual(discovery["positions"], [])
        self.assertIn("Nenhum catálogo", self.reason(discovery, "PT-BR"))

    def same_script_everywhere(self):
        """What the toolkit leaves after putting prompt-equals-script questions in every position."""
        data = self.tree.read_catalog()
        layout = self.tree.layout
        for row in data[layout.rows_key]:
            row[layout.script_key] = row[layout.prompt_key]
        self.tree.write_catalog(data)
        for slot in DEFAULT_SLOTS:
            links = self.tree.read_links(slot.id)
            for entry in links:
                if entry[layout.link_script_key] == slot.script:
                    entry[layout.link_script_key] = slot.prompt
            self.tree.write_links(slot.id, links)

    def test_remembered_roles_resolve_positions_that_no_longer_tell_the_fields_apart(self):
        roles = discover_installation(inventory_folder(self.tree.root)).roles
        self.assertEqual(set(roles), {"primary", "script", "prompt", "intro"})
        self.same_script_everywhere()
        inventory = inventory_folder(self.tree.root)

        self.assertEqual(discover_installation(inventory).slot_maps, {})
        remembered = discover_installation(inventory, hints=roles)
        self.assertEqual(sorted(remembered.slot_maps), sorted(slot.id for slot in DEFAULT_SLOTS))
        self.assertEqual(remembered.roles, roles)
        slot = remembered.slot_maps["brisa"]
        self.assertEqual((slot.prompt_key, slot.script_key), (roles["prompt"], roles["script"]))

    def test_hints_that_do_not_fit_the_files_are_ignored(self):
        self.same_script_everywhere()
        wrong = {"primary": "voz", "script": "inexistente", "prompt": "outro", "intro": None}
        self.assertEqual(discover_installation(inventory_folder(self.tree.root), hints=wrong).slot_maps, {})

    def test_blocks_ambiguous_audio_link_with_a_reason(self):
        entries = self.tree.read_links("brisa")
        self.tree.write_links("brisa", entries + entries)
        discovery = self.discover()
        self.assertEqual(self.ids(discovery), ["cometa", "duna", "aurora"])
        self.assertIn("ambíguo", self.reason(discovery, "brisa"))

    def test_a_blocked_anchor_does_not_hide_the_other_positions(self):
        entries = self.tree.read_links("aurora")
        self.tree.write_links("aurora", entries + entries)
        self.assertEqual(self.ids(self.discover()), ["cometa", "brisa", "duna"])

    def test_blocks_missing_audio_even_with_cached_inventory(self):
        inventory = inventory_folder(self.tree.root)
        self.tree.narration_audio("brisa").unlink()
        discovery = discover_local_position(inventory)
        self.assertNotIn("brisa", self.ids(discovery))
        self.assertIn("Atualize o inventário", self.reason(discovery, "brisa"))

    def test_blocks_position_whose_required_introduction_audio_is_missing(self):
        self.tree.intro_audio("cometa").unlink()
        discovery = self.discover()
        self.assertEqual(self.ids(discovery), ["brisa", "duna", "aurora"])
        self.assertIn("introdução", self.reason(discovery, "cometa"))

    def position(self, discovery, position_id):
        return next(item for item in discovery["positions"] if item["id"] == position_id)

    def codes(self, position):
        return {item["code"]: item for item in position["issues"]}

    def test_reports_visually_identical_options_instead_of_blocking(self):
        data = self.tree.read_catalog()
        layout = self.tree.layout
        options = data[layout.rows_key][0][layout.options_key]
        options[0][layout.option_text_key] = "  " + options[1][layout.option_text_key].upper() + " "
        self.tree.write_catalog(data)
        discovery = self.discover()
        issue = self.codes(self.position(discovery, "aurora"))["duplicate_options"]
        self.assertEqual((issue["severity"], issue["options"]), ("error", [0, 1]))
        self.assertNotIn("aurora", {item["position"] for item in discovery["blocked"]})

    def test_reports_wrong_answer_key_and_blank_option(self):
        data = self.tree.read_catalog()
        layout = self.tree.layout
        data[layout.rows_key][1][layout.options_key][0][layout.option_flag_key] = True
        for option in data[layout.rows_key][3][layout.options_key]:
            option[layout.option_flag_key] = False
        data[layout.rows_key][3][layout.options_key][2][layout.option_text_key] = ""
        self.tree.write_catalog(data)
        discovery = self.discover()

        brisa = self.position(discovery, "brisa")
        self.assertIsNone(brisa["correctIndex"])
        self.assertEqual(sum(brisa["correctFlags"]), 2)
        self.assertIn("multiple_correct", self.codes(brisa))
        duna = self.codes(self.position(discovery, "duna"))
        self.assertEqual(duna["empty_option"]["options"], [2])
        self.assertIn("no_correct", duna)

    def test_divergent_script_is_only_information(self):
        discovery = self.discover()
        self.assertEqual(self.codes(self.position(discovery, "brisa"))["script_differs"]["severity"], "info")
        self.assertEqual(self.position(discovery, "aurora")["issues"], [])

    def test_reports_audio_in_a_different_format(self):
        self.tree.narration_audio("duna").write_bytes(vorbis_stub(sample_rate=44100))
        discovery = self.discover()
        self.assertIn("audio_format", self.codes(self.position(discovery, "duna")))
        self.assertNotIn("audio_format", self.codes(self.position(discovery, "aurora")))

    def test_catalog_needs_at_least_one_sound_question(self):
        data = self.tree.read_catalog()
        layout = self.tree.layout
        for row in data[layout.rows_key]:
            row[layout.options_key][0][layout.option_flag_key] = not row[layout.options_key][0][layout.option_flag_key]
            for option in row[layout.options_key]:
                option[layout.option_flag_key] = True
        self.tree.write_catalog(data)
        self.assertEqual(self.discover()["positions"], [])

    def test_blocks_options_with_inconsistent_fields(self):
        data = self.tree.read_catalog()
        layout = self.tree.layout
        option = data[layout.rows_key][1][layout.options_key][2]
        option["outro"] = option.pop(layout.option_text_key)
        self.tree.write_catalog(data)
        self.assertIn("campos diferentes", self.reason(self.discover(), "brisa"))

    def test_blocks_rows_that_share_a_position_id(self):
        data = self.tree.read_catalog()
        rows = data[self.tree.layout.rows_key]
        rows.append({**rows[1], self.tree.layout.prompt_key: "Outra pergunta qualquer?"})
        self.tree.write_catalog(data)
        discovery = self.discover()
        self.assertNotIn("brisa", self.ids(discovery))
        self.assertIn("identificador", self.reason(discovery, "brisa"))

    def test_blocks_two_catalogs_of_the_same_size(self):
        family = self.tree.catalog.with_suffix("")
        shutil.copytree(family, family.with_name("copia"))
        shutil.copyfile(self.tree.catalog, family.with_name("copia.dados"))
        discovery = self.discover()
        self.assertEqual(discovery["positions"], [])
        self.assertIn("ambíguo", self.reason(discovery, "PT-BR"))

    def test_blocks_when_prompt_and_script_fields_cannot_be_told_apart(self):
        # If the script always repeats the prompt, writing a new narration would be a guess.
        slots = tuple(replace(slot, narration=None) for slot in DEFAULT_SLOTS)
        discovery = self.discover(write_installation(self.workspace / "iguais", slots))
        self.assertEqual(discovery["positions"], [])
        self.assertEqual(len(discovery["blocked"]), len(slots))

    def test_accepts_positions_with_two_options(self):
        slots = (
            SyntheticSlot("sol", "O Sol é uma estrela?", ("Sim", "Não"), 0),
            SyntheticSlot("lua", "A Lua tem luz própria?", ("Sim", "Não"), 1, narration="A Lua brilha sozinha?"),
        )
        tree = write_installation(self.workspace / "binarias", slots)
        self.assert_matches_slots(tree, self.discover(tree))


if __name__ == "__main__":
    unittest.main()
