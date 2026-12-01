"""분류 규칙 단위 테스트 (가짜 보드, API 키 불필요)."""
import unittest

from analysis import explore
from collector import db
from tests.test_db import fake_match


def unit(id_, items=0, cost=1, star=1, slot=0, emblems=0):
    return {"id": id_, "items": items, "cost": cost, "star": star, "slot": slot, "emblems": emblems}


def trait(name, nu, tc, style=1):
    return {"name": name, "num_units": nu, "style": style, "tier_current": tc, "tier_total": 3}


class TestRules(unittest.TestCase):
    def test_carry_ignores_emblems_and_breaks_ties_by_cost(self):
        b = {"units": [unit("A", items=2, cost=1, slot=0, emblems=1),  # 상징 포함 3개였지만 2개로 셈
                       unit("B", items=2, cost=4, slot=1),
                       unit("C", items=1, cost=5, slot=2)]}
        self.assertEqual(explore.main_carry(b), "B")

    def test_board_kind(self):
        reroll = {"level": 8, "units": [unit("A", cost=3, star=3)]}
        not_reroll = {"level": 8, "units": [unit("A", cost=4, star=3)]}
        high = {"level": 9, "units": [unit("A", cost=2, star=3)]}
        self.assertTrue(explore.board_kind(reroll).startswith("리롤형"))
        self.assertTrue(explore.board_kind(not_reroll).startswith("기타"))
        self.assertTrue(explore.board_kind(high).startswith("고레벨형"))

    def test_zero_unit_traits_excluded_from_deck(self):
        b = {"traits": [trait("DA_18_Eclipse", 0, 1, style=6), trait("DA_18_Brawler", 4, 2),
                        trait("DA_18_Lunar", 3, 1), trait("DA_18_Mage", 1, 0, style=0)]}
        self.assertEqual(explore.deck_A(b), "Brawler + Lunar")


class TestDBColumns(unittest.TestCase):
    def test_cost_and_emblems(self):
        conn = db.connect(":memory:")
        m = fake_match()
        m["info"]["participants"][0]["units"][1]["itemNames"] = ["DA_18_EmblemLunar"]
        db.save_match(conn, m)
        costs = dict(((r, c) for r, c in conn.execute("SELECT rarity, cost FROM units")))
        self.assertEqual(costs, {4: 5, 0: 1})
        em = dict(conn.execute("SELECT puuid, emblems FROM participants"))
        self.assertEqual(em["p1"], "DA_18_EmblemLunar")
        self.assertIsNone(em["p3"])

    def test_load_boards_counts(self):
        conn = db.connect(":memory:")
        m = fake_match()
        m["info"]["participants"][0]["units"][0]["itemNames"] = ["X", "Y", "DA_18_EmblemLunar"]
        db.save_match(conn, m)
        boards = {b["placement"]: b for b in explore.load_boards(conn, 18)}
        u = boards[1]["units"][0]
        self.assertEqual((u["items"], u["emblems"], u["cost"]), (2, 1, 5))


if __name__ == "__main__":
    unittest.main()
