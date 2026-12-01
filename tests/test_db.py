"""가짜 경기 JSON 으로 저장 로직 테스트 (API 키 불필요).

실행: python3 -m unittest discover -s tests -v
"""
import os
import sqlite3
import tempfile
import unittest

from collector import db, sanity
from collector.crawl import classify, kst_date_to_epoch
from collector.riot import BudgetExhausted, RateLimiter


def fake_match(match_id="KR_1", set_number=18, queue_id=1100,
               version="Version 18.3.712.1234 (Nov 20 2026/10:00:00) [PUBLIC] <Releases/18.3>"):
    parts = []
    for place in range(1, 9):
        p = {
            "puuid": f"p{place}",
            "placement": place,
            "level": 10 - place // 2,
            "last_round": 40 - place,
            "gold_left": place,
            "total_damage_to_players": 200 - place * 10,
            "traits": [
                {"name": "TFT18_Bruiser", "num_units": 4, "style": 2, "tier_current": 2, "tier_total": 3},
                {"name": "TFT18_Mage", "num_units": 1, "style": 0, "tier_current": 0, "tier_total": 3},
            ],
            "units": [
                {"character_id": "TFT18_Ahri", "tier": 2, "rarity": 4,
                 "itemNames": ["TFT_Item_JeweledGauntlet", "TFT_Item_JeweledGauntlet"]},
                {"character_id": "TFT18_Garen", "tier": 1, "rarity": 0, "itemNames": []},
            ],
        }
        if place == 2:  # 구형 items(정수) 필드
            p["units"][0] = {"character_id": "TFT18_Ahri", "tier": 3, "rarity": 4, "items": [44, 16]}
        if place <= 4:  # 일부만 augments 필드 존재
            p["augments"] = ["TFT_Augment_A", "TFT_Augment_B", "TFT_Augment_C"]
        parts.append(p)
    return {
        "metadata": {"match_id": match_id, "participants": [p["puuid"] for p in parts]},
        "info": {
            "game_datetime": 1764547200000,
            "game_length": 2100.5,
            "game_version": version,
            "queue_id": queue_id,
            "tft_set_number": set_number,
            "participants": parts,
        },
    }


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


class TestDB(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")

    def test_save_and_counts(self):
        self.assertTrue(db.save_match(self.conn, fake_match()))
        self.assertEqual(count(self.conn, "matches"), 1)
        self.assertEqual(count(self.conn, "participants"), 8)
        self.assertEqual(count(self.conn, "units"), 16)
        self.assertEqual(count(self.conn, "unit_items"), 7 * 2 + 2)
        self.assertEqual(count(self.conn, "traits"), 16)
        self.assertEqual(count(self.conn, "augments"), 4 * 3)
        row = self.conn.execute(
            "SELECT patch, set_number, queue_id, game_length FROM matches").fetchone()
        self.assertEqual(row, ("18.3", 18, 1100, 2100.5))

    def test_zero_unit_trait_flag(self):
        m = fake_match()
        m["info"]["participants"][0]["traits"].append(
            {"name": "DA_18_Eclipse", "num_units": 0, "style": 6, "tier_current": 1, "tier_total": 1})
        db.save_match(self.conn, m)
        rows = dict(self.conn.execute("SELECT puuid, zero_unit_traits FROM participants"))
        self.assertEqual(rows["p1"], "DA_18_Eclipse")
        self.assertIsNone(rows["p2"])  # Mage(num_units=1, 비활성)는 해당 없음

    def test_migrate_old_db(self):
        old = sqlite3.connect(":memory:")
        old.execute("CREATE TABLE participants (match_id TEXT, puuid TEXT, placement INTEGER, level INTEGER, "
                    "last_round INTEGER, gold_left INTEGER, total_damage INTEGER, PRIMARY KEY(match_id, puuid))")
        db._migrate(old)
        cols = [r[1] for r in old.execute("PRAGMA table_info(participants)")]
        self.assertIn("zero_unit_traits", cols)

    def test_idempotent(self):
        m = fake_match()
        self.assertTrue(db.save_match(self.conn, m))
        before = {t: count(self.conn, t) for t in db.ANALYSIS_TABLES}
        self.assertFalse(db.save_match(self.conn, m))
        self.assertEqual(before, {t: count(self.conn, t) for t in db.ANALYSIS_TABLES})

    def test_item_fields(self):
        db.save_match(self.conn, fake_match())
        items = [r[0] for r in self.conn.execute(
            "SELECT item FROM unit_items WHERE puuid='p2' AND slot=0 ORDER BY rowid")]
        self.assertEqual(items, ["44", "16"])
        items = [r[0] for r in self.conn.execute(
            "SELECT item FROM unit_items WHERE puuid='p1' AND slot=0")]
        self.assertEqual(items, ["TFT_Item_JeweledGauntlet"] * 2)
        star = self.conn.execute(
            "SELECT star FROM units WHERE puuid='p2' AND slot=0").fetchone()[0]
        self.assertEqual(star, 3)

    def test_missing_augments_skipped(self):
        db.save_match(self.conn, fake_match())
        self.assertEqual(count(self.conn, "augments"), 12)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM augments WHERE puuid='p8'").fetchone()[0], 0)
        order = [r[0] for r in self.conn.execute(
            "SELECT augment FROM augments WHERE puuid='p1' ORDER BY pick_order")]
        self.assertEqual(order, ["TFT_Augment_A", "TFT_Augment_B", "TFT_Augment_C"])

    def test_raw_roundtrip_and_rebuild(self):
        m = fake_match()
        db.save_match(self.conn, m)
        self.assertEqual(db.load_raw(self.conn, "KR_1"), m)
        self.conn.execute("DELETE FROM units")
        self.assertEqual(db.rebuild_analysis(self.conn), 1)
        self.assertEqual(count(self.conn, "units"), 16)
        self.assertEqual(count(self.conn, "participants"), 8)

    def test_skipped_and_known(self):
        self.assertFalse(db.is_known(self.conn, "KR_9"))
        db.add_skipped(self.conn, "KR_9", "queue_1090")
        self.assertTrue(db.is_known(self.conn, "KR_9"))
        db.save_match(self.conn, fake_match("KR_1"))
        self.assertTrue(db.is_known(self.conn, "KR_1"))

    def test_players_rotation(self):
        db.upsert_players(self.conn, [("a", "CHALLENGER", 1500), ("b", "MASTER", 100), ("c", "MASTER", 50)])
        db.mark_crawled(self.conn, "a", ts=1000)
        order = [r[0] for r in db.pick_players(self.conn, ["a", "b", "c"])]
        self.assertEqual(order, ["b", "c", "a"])  # 미수집 먼저(LP순), 수집한 사람은 뒤로
        db.upsert_players(self.conn, [("b", "GRANDMASTER", 600)])
        self.assertEqual(self.conn.execute(
            "SELECT tier, league_points FROM players WHERE puuid='b'").fetchone(), ("GRANDMASTER", 600))
        self.assertEqual(len(db.pick_players(self.conn, ["a", "b", "c"], limit=2)), 2)
        self.assertEqual([r[0] for r in db.pick_players(self.conn, ["a"])], ["a"])


class TestHelpers(unittest.TestCase):
    def test_extract_patch(self):
        self.assertEqual(db.extract_patch("Version 19.1.700.1 (Dec 01 2026) [PUBLIC] <Releases/19.1>"), "19.1")
        self.assertEqual(db.extract_patch("Version 16.24.700.1 (x) [PUBLIC]"), "16.24")
        self.assertEqual(db.extract_patch("Linux Version 14.05.123"), "14.5")
        self.assertIsNone(db.extract_patch(None))
        self.assertIsNone(db.extract_patch("garbage"))

    def test_resolve_patch_real_format(self):
        # 실제 API(2026-12): game_version 에 버전 정보가 없음
        sched = [(18, 0, "18.1"), (19, 1796112000000, "19.1"), (19, 1797321600000, "19.2")]
        info = {"game_version": "TFT Unreal Version ?.?.?.?", "tft_set_number": 19,
                "game_datetime": 1796200000000}
        self.assertIsNone(db.extract_patch(info["game_version"]))
        self.assertEqual(db.resolve_patch(info, sched), "19.1")
        self.assertEqual(db.resolve_patch(dict(info, game_datetime=1797400000000), sched), "19.2")
        self.assertIsNone(db.resolve_patch(dict(info, game_datetime=1000), sched))  # 19.1 이전
        self.assertEqual(db.resolve_patch(dict(info, tft_set_number=18), sched), "18.1")
        self.assertIsNone(db.resolve_patch(dict(info, tft_set_number=17), sched))
        # 버전 문자열에 패치가 있으면 그게 우선
        self.assertEqual(db.resolve_patch(dict(info, game_version="Version 19.3.1 [PUBLIC]"), sched), "19.3")

    def test_patch_schedule_file(self):
        sched = db.load_patch_schedule()
        self.assertIn((19, 1796112000000, "19.1"), sched)  # 2026-12-01 00:00 PT

    def test_classify(self):
        self.assertIsNone(classify(fake_match(), 18))
        self.assertEqual(classify(fake_match(set_number=17), 18), "set_17")
        self.assertEqual(classify(fake_match(queue_id=1090), 18), "queue_1090")

    def test_kst(self):
        # 2026-12-01 00:00 KST == 2026-11-30 15:00 UTC
        self.assertEqual(kst_date_to_epoch("2026-12-01"), 1796050800)

    def test_rate_limiter(self):
        t = [0.0]
        sleeps = []

        def sleep(s):
            sleeps.append(s)
            t[0] += s

        rl = RateLimiter(limits=((3, 1.0), (5, 10.0)), clock=lambda: t[0], sleep=sleep)
        stamps = []
        for _ in range(7):
            rl.acquire()
            stamps.append(t[0])
        for i in range(len(stamps)):  # 어떤 1초 구간에도 3회 이하, 10초 구간에도 5회 이하
            self.assertLessEqual(sum(1 for s in stamps if stamps[i] <= s < stamps[i] + 1.0), 3)
            self.assertLessEqual(sum(1 for s in stamps if stamps[i] <= s < stamps[i] + 10.0), 5)
        self.assertGreaterEqual(stamps[5], 10.0)

    def test_rate_limiter_deadline(self):
        t = [0.0]
        rl = RateLimiter(limits=((2, 10.0),), clock=lambda: t[0], sleep=lambda s: None)
        rl.acquire(deadline=5.0)
        rl.acquire(deadline=5.0)
        with self.assertRaises(BudgetExhausted):  # 다음 슬롯은 t=10 → 예산(5) 초과
            rl.acquire(deadline=5.0)


class TestSanity(unittest.TestCase):
    def test_sanity_runs_and_passes(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.db")
            conn = db.connect(path)
            for i in range(3):
                db.save_match(conn, fake_match(f"KR_{i}"))
            conn.close()
            self.assertEqual(sanity.main(["--db", path, "--min-games", "1"]), 0)
            conn = sqlite3.connect(path)
            conn.execute("DELETE FROM participants WHERE puuid='p8'")
            conn.commit()
            conn.close()
            self.assertEqual(sanity.main(["--db", path, "--min-games", "1"]), 1)


if __name__ == "__main__":
    unittest.main()
