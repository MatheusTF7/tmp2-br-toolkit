import unittest

from tmp2_br_toolkit.batch import CORRECTION, ORIGINAL, QUESTION, Target, plan_batch


class PlanBatchTests(unittest.TestCase):
    def test_first_batch_only_touches_drawn_positions(self):
        plan = plan_batch({"a": "q1", "b": "q2"}, {}, {"q1", "q2"}, {}, with_corrections=True)
        self.assertEqual(plan, {"a": Target(QUESTION, "q1"), "b": Target(QUESTION, "q2")})

    def test_new_batch_replaces_the_previous_one(self):
        installed = {"a": "q1", "b": "q2"}
        plan = plan_batch({"b": "q2", "c": "q3"}, installed, {"q1", "q2", "q3"}, {}, with_corrections=True)
        self.assertEqual(plan, {"a": Target(ORIGINAL), "c": Target(QUESTION, "q3")})

    def test_released_position_goes_back_to_its_correction(self):
        plan = plan_batch({}, {"a": "q1"}, {"q1"}, {"a": "fix-a"}, with_corrections=False)
        self.assertEqual(plan, {"a": Target(ORIGINAL)})
        plan = plan_batch({}, {"a": "q1"}, {"q1"}, {"a": "fix-a"}, with_corrections=True)
        self.assertEqual(plan, {"a": Target(CORRECTION, "fix-a")})

    def test_approved_corrections_join_the_batch_when_chosen(self):
        corrections = {"x": "fix-x", "y": "fix-y"}
        plan = plan_batch({"a": "q1"}, {"y": "fix-y"}, {"q1"}, corrections, with_corrections=True)
        self.assertEqual(plan, {"a": Target(QUESTION, "q1"), "x": Target(CORRECTION, "fix-x")})
        plan = plan_batch({"a": "q1"}, {"y": "fix-y"}, {"q1"}, corrections, with_corrections=False)
        self.assertEqual(plan, {"a": Target(QUESTION, "q1")})

    def test_a_drawn_question_can_take_a_corrected_position(self):
        plan = plan_batch({"y": "q1"}, {"y": "fix-y"}, {"q1"}, {"y": "fix-y"}, with_corrections=True)
        self.assertEqual(plan, {"y": Target(QUESTION, "q1")})

    def test_nothing_to_change(self):
        self.assertEqual(plan_batch({"a": "q1"}, {"a": "q1"}, {"q1"}, {}, with_corrections=True), {})
