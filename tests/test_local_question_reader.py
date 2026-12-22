import shutil
import tempfile
import unittest
from pathlib import Path

from tmp2_br_toolkit.inventory import inventory_folder
from tmp2_br_toolkit.local_question_reader import discover_local_position
from tmp2_br_toolkit.synthetic_installation import (
    Layout,
    SyntheticSlot,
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

    def test_resolves_every_role_of_each_position(self):
        discovery = self.discover()
        self.assertEqual(discovery["blocked"], [])
        self.assert_matches_slots(self.tree, discovery)

    def test_lists_divergent_scripts_and_introductions_first(self):
        self.assertEqual(self.ids(self.discover()), ["cometa", "brisa", "duna", "aurora"])

    def test_does_not_depend_on_file_or_field_names(self):
        tree = write_installation(self.workspace / "outra", layout=UNRELATED_NAMES)
        self.assert_matches_slots(tree, self.discover(tree))

    def test_reads_only_the_pt_br_locale(self):
        shutil.rmtree(self.tree.catalog.with_suffix(""))
        self.tree.catalog.unlink()
        self.assertEqual(self.discover()["positions"], [])

    def test_blocks_ambiguous_audio_link(self):
        entries = self.tree.read_links("brisa")
        self.tree.write_links("brisa", entries + entries)
        self.assertEqual(self.ids(self.discover()), ["cometa", "duna", "aurora"])

    def test_blocks_missing_audio_even_with_cached_inventory(self):
        inventory = inventory_folder(self.tree.root)
        self.tree.narration_audio("brisa").unlink()
        self.assertNotIn("brisa", self.ids(discover_local_position(inventory)))

    def test_blocks_position_whose_required_introduction_audio_is_missing(self):
        self.tree.intro_audio("cometa").unlink()
        self.assertEqual(self.ids(self.discover()), ["brisa", "duna", "aurora"])

    def test_skips_visually_identical_options_even_with_a_single_correct_one(self):
        data = self.tree.read_catalog()
        layout = self.tree.layout
        data[layout.rows_key][0][layout.options_key][0][layout.option_text_key] = "  oito "
        self.tree.write_catalog(data)
        self.assertNotIn("aurora", self.ids(self.discover()))

    def test_blocks_rows_that_share_a_position_id(self):
        data = self.tree.read_catalog()
        rows = data[self.tree.layout.rows_key]
        rows.append({**rows[1], self.tree.layout.prompt_key: "Outra pergunta qualquer?"})
        self.tree.write_catalog(data)
        self.assertNotIn("brisa", self.ids(self.discover()))

    def test_blocks_two_catalogs_of_the_same_size(self):
        family = self.tree.catalog.with_suffix("")
        shutil.copytree(family, family.with_name("copia"))
        shutil.copyfile(self.tree.catalog, family.with_name("copia.dados"))
        discovery = self.discover()
        self.assertEqual(discovery["positions"], [])
        self.assertIn("ambíguo", discovery["blocked"][0]["reason"])

    def test_accepts_a_single_position_with_two_options(self):
        slot = SyntheticSlot("unica", "O Sol é uma estrela?", ("Sim", "Não"), 0)
        tree = write_installation(self.workspace / "unica", (slot,))
        self.assert_matches_slots(tree, self.discover(tree))


if __name__ == "__main__":
    unittest.main()
