"""확정 규칙(config)·세트 승계·export 테스트 (API 키·네트워크 불필요)."""
import json
import os
import tempfile
import unittest

from analysis import classify, export, item_roles
from analysis.config import CFG
from collector import db
from tests.test_db import fake_match

ROLES = {"IE": {"role": "offense", "checked": True}}


def u(id_, items, cost, star=2, slot=0):
    return {"id": id_, "items": items, "cost": cost, "star": star, "slot": slot}


class TestConfig(unittest.TestCase):
    def test_confirmed_rules(self):
        self.assertEqual(CFG["tie_rule"], "low")
        self.assertEqual(CFG["min_games"], 30)
        self.assertEqual(CFG["tier_cuts"][0], ("S", 4.24))

    def test_default_tie_is_low_cost(self):
        b = {"level": 8, "units": [u("Hi", ["IE", "IE"], 5, slot=0), u("Lo", ["IE", "IE"], 2, slot=1)]}
        self.assertEqual(classify.classify_board(b, ROLES)["carry"], "Lo")

    def test_five_cost_funnel(self):
        b = {"level": 8, "units": [u("Hi", ["IE", "IE"], 5, slot=0), u("Lo", ["IE", "IE"], 2, slot=1)]}
        self.assertTrue(classify.is_five_cost_funnel(b, ROLES, classify.classify_board(b, ROLES)))
        b1 = {"level": 8, "units": [u("Hi", ["IE"], 5, slot=0), u("Lo", ["IE"], 2, slot=1)]}  # offense 1개
        self.assertFalse(classify.is_five_cost_funnel(b1, ROLES, classify.classify_board(b1, ROLES)))


class TestInherit(unittest.TestCase):
    def test_inherit_and_pending(self):
        prev = {"DA_InfinityEdge": {"role": "offense", "source": "fixed", "checked": True},
                "DA_VoidStaff": {"role": "offense", "source": "auto-data", "checked": True},
                "DA_Unchecked": {"role": "utility", "source": "auto-recipe", "checked": False}}
        ids = {"DA_19_InfinityEdge", "DA_Artifact_NewThing", "DA_19_EmblemFoo", "DA_Component_BFSword"}
        roles, new = item_roles.build_inherited(prev, 18, ids, {}, {}, n_matches=10, min_matches=300)
        self.assertEqual(roles["DA_InfinityEdge"]["inherited_from"], 18)
        self.assertNotIn("DA_Unchecked", roles)
        self.assertEqual(roles["DA_19_InfinityEdge"]["role"], "offense")  # 같은 아이템(접두사만 다름) 승계
        self.assertEqual(roles["DA_19_EmblemFoo"]["role"], "emblem")
        self.assertEqual(roles["DA_Component_BFSword"]["role"], "utility")
        self.assertEqual((roles["DA_Artifact_NewThing"]["role"], roles["DA_Artifact_NewThing"]["source"]),
                         ("unknown", "pending"))
        self.assertEqual(new, ["DA_Artifact_NewThing"])
        roles, _ = item_roles.build_inherited(prev, 18, ids, {}, {"DA_Artifact_NewThing": (100, 0.0, 0.6)},
                                              n_matches=300, min_matches=300)
        self.assertEqual((roles["DA_Artifact_NewThing"]["role"], roles["DA_Artifact_NewThing"]["source"]),
                         ("offense", "auto-data"))


class TestExport(unittest.TestCase):
    def test_export_smoke(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.db")
            conn = db.connect(path)
            for i in range(3):
                m = fake_match(f"KR_{i}")
                for p in m["info"]["participants"]:
                    p["units"][0] = {"character_id": "DA_18_Ahri", "tier": 2, "rarity": 4,
                                     "itemNames": ["DA_InfinityEdge", "DA_JeweledGauntlet", "DA_InfinityEdge"]}
                db.save_match(conn, m)
            conn.close()
            out = os.path.join(d, "out")
            self.assertEqual(export.main(["--db", path, "--set", "18", "--out", out, "--boot", "20"]), 0)
            comps = json.load(open(os.path.join(out, "comps.json"), encoding="utf-8"))
            meta = json.load(open(os.path.join(out, "meta.json"), encoding="utf-8"))
            self.assertEqual(meta["n_boards"], 24)
            self.assertEqual(meta["rules"]["tie_rule"], "low")
            c = comps[0]
            self.assertTrue(c["low_sample"])  # 24판 < 30
            self.assertIsNone(c["tier"])
            self.assertEqual(c["carry_items"][0]["id"], "DA_InfinityEdge")
            self.assertIn("level_dist", c["metrics"])
            self.assertEqual(export.main(["--db", path, "--set", "19", "--out", out]), 1)  # 0판이면 중단


if __name__ == "__main__":
    unittest.main()
