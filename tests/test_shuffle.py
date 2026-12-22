import unittest
from datetime import UTC, datetime, timedelta

from tmp2_br_toolkit.shuffle import Candidate, Position, Settings, draw

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def days_ago(days: int) -> str:
    return (NOW - timedelta(days=days)).isoformat()


def candidate(name: str, **values) -> Candidate:
    return Candidate(name, values.pop("options", 4), values.pop("created_at", days_ago(100)), **values)


POSITIONS = [Position(f"p{index}", 4) for index in range(6)]


class ShuffleTests(unittest.TestCase):
    def ids(self, result):
        return [question for _, question in result.placements]

    def test_same_inputs_and_seed_give_the_same_batch(self):
        candidates = [candidate(f"q{index}") for index in range(10)]
        first = draw(candidates, POSITIONS, Settings(size=4, seed="abc"), now=NOW)
        self.assertEqual(first, draw(list(reversed(candidates)), list(reversed(POSITIONS)), Settings(size=4, seed="abc"), now=NOW))
        self.assertNotEqual(first.placements, draw(candidates, POSITIONS, Settings(size=4, seed="outra"), now=NOW).placements)
        self.assertEqual(first.seed, "abc")

    def test_a_seed_is_created_when_missing(self):
        result = draw([candidate("q")], POSITIONS, Settings(size=1), now=NOW)
        self.assertEqual(len(result.seed), 8)

    def test_priority_never_applied_newest_first_then_fewer_applications_then_longest_out(self):
        candidates = [
            candidate("velha-nunca", created_at=days_ago(50)),
            candidate("nova-nunca", created_at=days_ago(1)),
            candidate("duas-vezes", applications=2, last_removed_at=days_ago(200)),
            candidate("uma-recente", applications=1, last_removed_at=days_ago(40)),
            candidate("uma-antiga", applications=1, last_removed_at=days_ago(90)),
        ]
        result = draw(candidates, POSITIONS, Settings(size=5, seed="s"), now=NOW)
        self.assertEqual(self.ids(result), ["nova-nunca", "velha-nunca", "uma-antiga", "uma-recente", "duas-vezes"])

    def test_without_replacement_and_each_position_once(self):
        result = draw([candidate(f"q{index}") for index in range(20)], POSITIONS, Settings(size=10, seed="s"), now=NOW)
        self.assertEqual(len(result.placements), 6)
        self.assertEqual(len({slot for slot, _ in result.placements}), 6)
        self.assertEqual(len(set(self.ids(result))), 6)
        self.assertEqual(result.missing, 4)

    def test_only_positions_with_the_same_number_of_options(self):
        positions = [Position("tres", 3), Position("quatro", 4)]
        candidates = [candidate("q3", options=3), candidate("q5", options=5), candidate("q4", options=4)]
        result = draw(candidates, positions, Settings(size=3, seed="s"), now=NOW)
        self.assertEqual(sorted(result.placements), [("quatro", "q4"), ("tres", "q3")])
        self.assertEqual(result.excluded["incompatible"], 1)

    def test_filters_and_active_questions(self):
        candidates = [
            candidate("ciencia", topic="Ciência", difficulty="facil"),
            candidate("historia", topic="História"),
            candidate("no-jogo", topic="Ciência", difficulty="facil", active=True),
        ]
        result = draw(candidates, POSITIONS, Settings(size=3, seed="s", topic="Ciência"), now=NOW)
        self.assertEqual(self.ids(result), ["ciencia"])
        self.assertEqual(result.excluded, {"filters": 1, "active": 1, "incompatible": 0})
        with_active = draw(candidates, POSITIONS, Settings(size=3, seed="s", topic="Ciência", include_active=True), now=NOW)
        self.assertEqual(sorted(self.ids(with_active)), ["ciencia", "no-jogo"])
        by_difficulty = draw(candidates, POSITIONS, Settings(size=3, seed="s", difficulty="facil"), now=NOW)
        self.assertEqual(self.ids(by_difficulty), ["ciencia"])

    def test_recent_questions_are_held_back_until_the_interval_is_relaxed(self):
        candidates = [
            candidate("fresca"),
            candidate("saiu-ontem", applications=1, last_removed_at=days_ago(1)),
            candidate("saiu-ha-meses", applications=1, last_removed_at=days_ago(90)),
        ]
        result = draw(candidates, POSITIONS, Settings(size=3, seed="s", repeat_days=30), now=NOW)
        self.assertEqual(self.ids(result), ["fresca", "saiu-ha-meses"])
        self.assertEqual((result.missing, result.held_back), (1, 1))
        relaxed = draw(candidates, POSITIONS, Settings(size=3, seed="s", repeat_days=30, relax_repeat=True), now=NOW)
        self.assertEqual(self.ids(relaxed), ["fresca", "saiu-ha-meses", "saiu-ontem"])
        shorter = draw(candidates, POSITIONS, Settings(size=3, seed="s", repeat_days=0), now=NOW)
        self.assertEqual(shorter.missing, 0)

    def test_rejects_invalid_input(self):
        with self.assertRaisesRegex(ValueError, "pelo menos uma"):
            draw([], POSITIONS, Settings(size=0), now=NOW)
        with self.assertRaisesRegex(ValueError, "repetida"):
            draw([candidate("q"), candidate("q")], POSITIONS, Settings(size=1), now=NOW)

    def test_no_candidates_reports_the_whole_deficit(self):
        result = draw([], POSITIONS, Settings(size=3, seed="s"), now=NOW)
        self.assertEqual((result.placements, result.missing, result.eligible), ((), 3, 0))
