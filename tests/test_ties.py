"""동률 규칙 (c)·구성 매칭 테스트."""
import unittest

from analysis import comp_match, ties

ROLES = {"IE": {"role": "offense", "checked": True}, "W": {"role": "defense", "checked": True}}


def u(id_, items, cost, star=2, slot=0):
    return {"id": id_, "items": items, "cost": cost, "star": star, "slot": slot}


class TestRuleC(unittest.TestCase):
    def test_composite_label(self):
        b = {"level": 8, "units": [u("Hi", ["IE", "IE"], 5, slot=0), u("Lo", ["IE", "IE"], 2, slot=1)]}
        self.assertEqual(ties.classify_c(b, ROLES, {})["label"], "Lo + Hi")

    def test_same_cost_canonical(self):
        b1 = {"level": 8, "units": [u("B", ["IE"], 4, star=3, slot=0), u("A", ["IE"], 4, slot=1)]}
        b2 = {"level": 8, "units": [u("A", ["IE"], 4, star=3, slot=0), u("B", ["IE"], 4, slot=1)]}
        self.assertEqual(ties.classify_c(b1, ROLES, {})["label"], "A + B")
        self.assertEqual(ties.classify_c(b2, ROLES, {})["label"], "A + B")

    def test_no_tie_same_as_a(self):
        b = {"level": 8, "units": [u("X", ["IE", "IE"], 2), u("Y", ["IE"], 5, slot=1)]}
        self.assertEqual(ties.classify_c(b, ROLES, {})["label"], "X 리롤")


class TestCompMatch(unittest.TestCase):
    def test_weighted_jaccard(self):
        w = {"a": 1, "b": 1, "c": 2}.get
        self.assertAlmostEqual(comp_match.weighted_jaccard({"a", "b"}, {"b", "c"}, w), 1 / 4)
        self.assertEqual(comp_match.weighted_jaccard(set(), set(), w), 0.0)

    def test_assign_threshold(self):
        decks = {"D1": {"a", "b", "c", "d"}, "D2": {"x", "y", "z", "d"}}
        cost = {k: 1 for k in "abcdxyz"}
        board = {"units": [{"id": i} for i in "abcd"]}
        self.assertEqual(comp_match.assign(board, decks, cost)[0], "D1")
        board = {"units": [{"id": i} for i in "ax"]}
        self.assertEqual(comp_match.assign(board, decks, cost)[0], comp_match.UNASSIGNED)

    def test_deck_unit_sets_prefers_set_ids(self):
        sets, fails = comp_match.deck_unit_sets(
            [{"deck": "D", "units_ko": ["돌거북", "없는유닛"]}], {"돌거북": ["TFT_Krug", "DA_Krug18"]})
        self.assertEqual(sets["D"], {"DA_Krug18"})
        self.assertEqual(fails, ["없는유닛"])


if __name__ == "__main__":
    unittest.main()


class TestAssignTieBreak(unittest.TestCase):
    def test_same_units_split_by_trait_then_carry(self):
        decks = {"속사포": {"a", "b"}, "소환사": {"a", "b"}}
        meta = {"속사포": ("Rapid", {"a"}), "소환사": ("Summ", {"a"})}
        board = {"units": [{"id": "a"}, {"id": "b"}],
                 "traits": [{"name": "Summ", "tier_current": 1, "num_units": 2}], "carry": "a"}
        self.assertEqual(comp_match.assign(board, decks, {}, deck_meta=meta)[0], "소환사")
        decks = {"선봉대 모르가나": {"m", "e"}, "선봉대 엘리스": {"m", "e"}}
        meta = {"선봉대 모르가나": ("Van", {"m"}), "선봉대 엘리스": ("Van", {"e"})}
        board = {"units": [{"id": "m"}, {"id": "e"}],
                 "traits": [{"name": "Van", "tier_current": 1, "num_units": 2}], "carry": "e"}
        self.assertEqual(comp_match.assign(board, decks, {}, deck_meta=meta)[0], "선봉대 엘리스")
