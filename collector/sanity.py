"""수집 데이터 검산.

예) python3 -m collector.sanity --db tft.db --min-games 20
"""
import argparse
import sqlite3


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="수집 데이터 검산")
    p.add_argument("--db", default="tft.db")
    p.add_argument("--min-games", type=int, default=30, help="최소 표본 수")
    p.add_argument("--set", type=int, help="set_number 필터")
    p.add_argument("--patch", help="patch 필터 (예: 19.1)")
    p.add_argument("--top", type=int, default=15)
    return p.parse_args(argv)


def _filter(args):
    where, params = ["1=1"], []
    if args.set is not None:
        where.append("m.set_number = ?")
        params.append(args.set)
    if args.patch:
        where.append("m.patch = ?")
        params.append(args.patch)
    return " AND ".join(where), params


def _table(title, rows, label_w=34):
    print(f"\n== {title} ==")
    print(f"{'':{label_w}s} {'games':>6s} {'avg':>6s} {'top4%':>6s} {'1st%':>6s}")
    for label, n, avg, top4, first in rows:
        print(f"{label:{label_w}s} {n:6d} {avg:6.2f} {top4:6.1f} {first:6.1f}")
    if not rows:
        print("  (표본 부족 — --min-games 를 낮춰보세요)")


def main(argv=None):
    args = parse_args(argv)
    conn = sqlite3.connect(args.db)
    w, prm = _filter(args)

    n_matches = conn.execute(f"SELECT COUNT(*) FROM matches m WHERE {w}", prm).fetchone()[0]
    n_skipped = conn.execute("SELECT COUNT(*) FROM skipped").fetchone()[0]
    print(f"경기 {n_matches}개 (skipped {n_skipped}개)")
    if not n_matches:
        return 0

    for patch, sets, cnt, lo, hi in conn.execute(
        f"SELECT patch, group_concat(DISTINCT set_number), COUNT(*), "
        f"datetime(MIN(game_datetime)/1000,'unixepoch','+9 hours'), "
        f"datetime(MAX(game_datetime)/1000,'unixepoch','+9 hours') "
        f"FROM matches m WHERE {w} GROUP BY patch ORDER BY patch", prm):
        print(f"  patch {patch} (set {sets}): {cnt}경기, {lo} ~ {hi} KST")

    # 1) 전체 평균 등수 — 반드시 4.5
    avg, n_part = conn.execute(
        f"SELECT AVG(p.placement), COUNT(*) FROM participants p JOIN matches m USING(match_id) WHERE {w}",
        prm).fetchone()
    ok = abs(avg - 4.5) < 1e-9
    print(f"\n전체 평균 등수: {avg:.4f} (참가자 {n_part}명) → {'OK' if ok else '!! 4.5 아님: 버그 의심'}")

    bad = conn.execute(
        f"SELECT COUNT(*) FROM (SELECT p.match_id FROM participants p JOIN matches m USING(match_id) "
        f"WHERE {w} GROUP BY p.match_id "
        f"HAVING COUNT(*) != 8 OR SUM(p.placement) != 36 OR COUNT(DISTINCT p.placement) != 8)",
        prm).fetchone()[0]
    print(f"참가자 8명·등수 1~8 아닌 경기: {bad}개 → {'OK' if bad == 0 else '!! 확인 필요'}")

    # 2) 유닛별 (한 보드에 같은 유닛 여러 개면 1번으로)
    units = conn.execute(f"""
        WITH b AS (SELECT DISTINCT u.match_id, u.puuid, u.character_id
                   FROM units u JOIN matches m USING(match_id) WHERE {w})
        SELECT b.character_id, COUNT(*) n, AVG(p.placement),
               100.0*AVG(p.placement <= 4), 100.0*AVG(p.placement = 1)
        FROM b JOIN participants p USING(match_id, puuid)
        GROUP BY b.character_id HAVING n >= ?
        ORDER BY 3 LIMIT ?""", prm + [args.min_games, args.top]).fetchall()
    _table(f"유닛별 평균 등수 상위 {args.top} (min {args.min_games})", units)

    # 3) 활성 특성 (유닛 수별)
    traits = conn.execute(f"""
        SELECT t.name || ' (' || t.num_units || ')', COUNT(*) n, AVG(p.placement),
               100.0*AVG(p.placement <= 4), 100.0*AVG(p.placement = 1)
        FROM traits t JOIN participants p USING(match_id, puuid) JOIN matches m USING(match_id)
        WHERE t.tier_current > 0 AND {w}
        GROUP BY t.name, t.num_units HAVING n >= ?
        ORDER BY 3 LIMIT ?""", prm + [args.min_games, args.top]).fetchall()
    _table(f"활성 특성(유닛 수별) 평균 등수 상위 {args.top} (min {args.min_games})", traits)

    conn.close()
    return 0 if ok and bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
