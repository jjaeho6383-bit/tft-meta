"""D″ 분류 규칙·아이템 역할·티어리스트 헬퍼 테스트 (API 키·네트워크 불필요)."""
import unittest

from analysis import classify, item_roles, tierlist
from analysis.classify import UNKNOWN, classify_board
from collector import db
from tests.test_db import fake_match

ROLES = {
    "IE": {"role": "offense", "source": "fixed", "checked": True},
    "JG": {"role": "offense", "source": "fixed", "checked": True},
    "AUTO_OFF": {"role": "offense", "source": "auto", "checked": False},
    "WARMOG": {"role": "defense", "source": "fixed", "checked": True},
    "EMB": {"role": "emblem", "source": "fixed", "checked": True},
}


def u(id_, items, cost=1, star=1, slot=0):
    return {"id": id_, "items": items, "cost": cost, "star": star, "slot": slot}


class TestClassify(unittest.TestCase):
    def test_carry_is_most_offense_items(self):
        b = {"level": 9, "units": [u("Tank", ["WARMOG", "WARMOG", "WARMOG"], cost=5, slot=0),
                                   u("Ahri", ["IE", "JG"], cost=4, slot=1),
                                   u("Sub", ["IE", "EMB"], cost=2, slot=2)]}
        r = classify_board(b, ROLES)
        self.assertEqual((r["label"], r["carry"], r["sub_carry"]), ("Ahri", "Ahri", "Sub"))
        self.assertEqual(r["confidence"], "low")  # offense 2개

    def test_reroll_label_and_names(self):
        b = {"level": 8, "units": [u("X", ["IE", "JG", "IE"], cost=3, star=2)]}
        r = classify_board(b, ROLES, names={"X": "엑스"})
        self.assertEqual(r["label"], "엑스 리롤")  # 성급 무관
        self.assertEqual(r["confidence"], "high")
        self.assertFalse(r["is_reroll_estimated"])  # 2성이라 추정 리롤은 아님

    def test_tie_rules(self):
        b = {"level": 8, "units": [u("Low", ["IE", "JG", "IE"], cost=2, slot=0),
                                   u("High", ["IE", "JG", "IE"], cost=4, slot=1)]}
        a = classify_board(b, ROLES, tie="high")
        lo = classify_board(b, ROLES, tie="low")
        self.assertEqual((a["carry"], lo["carry"]), ("High", "Low"))
        self.assertTrue(a["tied"])
        self.assertEqual(a["confidence"], "low")  # 동률이면 low

    def test_unknown_only_without_offense(self):
        b = {"level": 8, "units": [u("T", ["WARMOG", "EMB"], cost=5)]}
        self.assertEqual(classify_board(b, ROLES)["label"], UNKNOWN)
        b = {"level": 8, "units": [u("T", ["AUTO_OFF"], cost=5)]}
        r = classify_board(b, ROLES)
        self.assertEqual(r["label"], "T")
        self.assertTrue(r["unchecked_used"])

    def test_load_boards_item_lists(self):
        conn = db.connect(":memory:")
        db.save_match(conn, fake_match())
        bs = {b["placement"]: b for b in classify.load_boards(conn, "m.queue_id = 1100")}
        self.assertEqual(bs[1]["units"][0]["items"], ["TFT_Item_JeweledGauntlet"] * 2)
        self.assertEqual(bs[1]["units"][0]["cost"], 5)
        self.assertEqual(len(bs), 8)


class TestItemRoles(unittest.TestCase):
    CD = {
        "DA_InfinityEdge": {"name": "무한의 대검"},
        "DA_StrikersFlail": {"name": "철퇴", "composition": ["DA_Component_GiantsBelt", "DA_Component_SparringGloves"]},
        "DA_VoidStaff": {"name": "공허", "composition": ["DA_Component_RecurveBow", "DA_Component_TearOfTheGoddess"]},
        "DA_IonicSpark": {"name": "이온", "composition": ["DA_Component_NeedlesslyLargeRod", "DA_Component_NegatronCloak"]},
        "DA_SpiritVisage": {"name": "정령", "composition": ["DA_Component_GiantsBelt", "DA_Component_TearOfTheGoddess"]},
        "DA_Artifact_Mittens": {"name": "방한 장갑"},
    }

    def test_build(self):
        ids = ["DA_InfinityEdge", "DA_InfinityEdgeRadiant", "DA_18_EmblemLunar", "DA_StrikersFlail",
               "DA_VoidStaff", "DA_IonicSpark", "DA_SpiritVisage", "DA_Artifact_Mittens",
               "DA_Component_BFSword", "DA_GargoyleStoneplate_Radiant", "DA_GargoyleStoneplate",
               "DA_Artifact_NavoriFlickerblade", "DA_Artifact_RapidFireCannon", "DA_Item_Artifact_TalismanOfAscension",
               "DA_Artifact_Unlisted"]
        metrics = {"DA_StrikersFlail": (100, 0.05, 0.40),   # 지표 딜러 → auto-data offense
                   "DA_IonicSpark": (100, 0.50, 0.10),      # 지표 탱커 → auto-data defense
                   "DA_VoidStaff": (100, 0.20, 0.20),       # 애매 → 조합(곡궁+눈물) offense
                   "DA_SpiritVisage": (100, 0.10, 0.12)}    # 애매 → 조합(허리띠+눈물) defense
        roles, missing, art_unmatched, art_missing = item_roles.build_roles(ids, self.CD, metrics=metrics)
        r = {k: v["role"] for k, v in roles.items()}
        src = {k: v["source"] for k, v in roles.items()}
        self.assertEqual((r["DA_InfinityEdge"], src["DA_InfinityEdge"]), ("offense", "fixed"))
        self.assertEqual((r["DA_InfinityEdgeRadiant"], src["DA_InfinityEdgeRadiant"]), ("offense", "auto-recipe"))
        self.assertEqual(r["DA_GargoyleStoneplate_Radiant"], "defense")
        self.assertEqual(r["DA_18_EmblemLunar"], "emblem")
        self.assertEqual((r["DA_StrikersFlail"], src["DA_StrikersFlail"]), ("offense", "auto-data"))
        self.assertEqual((r["DA_IonicSpark"], src["DA_IonicSpark"]), ("defense", "auto-data"))
        self.assertEqual((r["DA_VoidStaff"], src["DA_VoidStaff"]), ("offense", "auto-recipe"))
        self.assertEqual(r["DA_SpiritVisage"], "defense")
        self.assertEqual((r["DA_Component_BFSword"], src["DA_Component_BFSword"]), ("utility", "user"))
        # 유물: researched, checked=false, 이름 접두어·대소문자 차이 매칭
        self.assertEqual((r["DA_Artifact_Mittens"], src["DA_Artifact_Mittens"]), ("offense", "researched"))
        self.assertEqual(r["DA_Artifact_NavoriFlickerblade"], "offense")
        self.assertEqual(r["DA_Artifact_RapidFireCannon"], "offense")
        self.assertEqual(r["DA_Item_Artifact_TalismanOfAscension"], "offense")
        self.assertFalse(roles["DA_Artifact_Mittens"]["checked"])
        self.assertEqual(r["DA_Artifact_Unlisted"], "unknown")
        self.assertEqual(art_missing, ["DA_Artifact_Unlisted"])
        self.assertIn("LesserMirroredPersona", art_unmatched)
        self.assertIn("Redemption", missing)
        self.assertNotIn("InfinityEdge", missing)

    def test_checked_auto_preserved(self):
        prev = {"DA_IonicSpark": {"role": "offense", "source": "auto-data", "checked": True, "reason": "사용자"}}
        roles, *_ = item_roles.build_roles(["DA_IonicSpark"], self.CD, prev,
                                           metrics={"DA_IonicSpark": (100, 0.5, 0.1)})
        self.assertEqual(roles["DA_IonicSpark"]["role"], "offense")

    def test_metric_role_and_flag(self):
        self.assertEqual(item_roles.metric_role(0.05, 0.40), "offense")
        self.assertEqual(item_roles.metric_role(0.50, 0.10), "defense")
        self.assertEqual(item_roles.metric_role(0.20, 0.20), "utility")
        self.assertEqual(item_roles.flag("offense", "defense"), "conflict")
        self.assertEqual(item_roles.flag("unknown", "offense"), "unknown")
        self.assertEqual(item_roles.flag("emblem", "defense"), "")


class TestTierHelpers(unittest.TestCase):
    def test_tier_cuts(self):
        self.assertEqual(tierlist.tier_of(4.24), "S")
        self.assertEqual(tierlist.tier_of(4.25), "A")
        self.assertEqual(tierlist.tier_of(4.95), "C")
        self.assertEqual(tierlist.tier_of(5.0), "D")
        self.assertEqual(tierlist.tier_of(3.0, games=29), "관찰 중")

    def test_spearman(self):
        self.assertAlmostEqual(tierlist.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(tierlist.spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)

    def test_bootstrap_ci_contains_mean(self):
        boards = [{"match_id": f"M{m}", "placement": p, "g": "x" if p <= 4 else "y"}
                  for m in range(40) for p in range(1, 9)]
        ci = tierlist.bootstrap_ci(boards, lambda b: b["g"], n_iter=200)
        self.assertLessEqual(ci["x"][0], 2.5)
        self.assertGreaterEqual(ci["x"][1], 2.5)  # 모든 경기가 같아 CI 폭 0

    def test_parse_metatft_trait(self):
        import os
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
            f.write("tier,deck,carry,plan,avg_place,pick_rate,win_rate\n"
                    "A,나무정령 이즈리얼 드레이븐,드레이븐+이즈리얼,빠른9,4.34,0.44,20.3\n"
                    "D,악의 여단 모르가나,모르가나,표준,5.95,0.17,8.2\n")
        try:
            d = tierlist.parse_metatft(f.name, {"드레이븐": ["DA_Draven18"]},
                                       {"나무정령": "DA_18_Elderwood", "악의 여단": "DA_18_Coven"})
        finally:
            os.unlink(f.name)
        self.assertEqual((d[0]["primary"], d[0]["trait_ko"], d[0]["trait_id"]),
                         ("드레이븐", "나무정령", "DA_18_Elderwood"))
        self.assertEqual(d[1]["trait_ko"], "악의 여단")


if __name__ == "__main__":
    unittest.main()
