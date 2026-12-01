"""2단계 탐색 분석: 보드 구조 + 덱 분류 후보 3개 비교.

실행: python3 -m analysis.explore --db tft.db --set 18
결과: 터미널 출력 + analysis/explore_report.md
"""
import argparse
import os
from collections import Counter, defaultdict
from datetime import datetime

from collector import db

REPORT = os.path.join(os.path.dirname(__file__), "explore_report.md")
MIN_DECK_GAMES = 30


def short(name):
    """'DA_18_Alune' → 'Alune', 'DA_Lux18_Base' → 'Lux18_Base'"""
    for p in ("DA_18_", "TFT18_", "DA_"):
        if name and name.startswith(p):
            return name[len(p):]
    return name


# ---- 로딩 -----------------------------------------------------------------
def load_boards(conn, set_number):
    """[{key, match_id, placement, level, units:[...], traits:[...]}]"""
    boards = {}
    for mid, puuid, place, level in conn.execute(
            "SELECT p.match_id, p.puuid, p.placement, p.level FROM participants p "
            "JOIN matches m USING(match_id) WHERE m.set_number = ? AND m.queue_id = 1100",
            (set_number,)):
        boards[(mid, puuid)] = {"match_id": mid, "placement": place, "level": level,
                                "units": {}, "traits": []}
    for mid, puuid, slot, cid, star, cost in conn.execute(
            "SELECT match_id, puuid, slot, character_id, star, cost FROM units"):
        b = boards.get((mid, puuid))
        if b:
            b["units"][slot] = {"id": cid, "star": star or 0, "cost": cost or 0,
                                "items": 0, "emblems": 0, "slot": slot}
    # 캐리 판정용 아이템 수: 이름에 'Emblem' 이 든 상징은 제외 (상징은 따로 셈)
    for mid, puuid, slot, n_items, n_emb in conn.execute(
            "SELECT match_id, puuid, slot, SUM(item NOT LIKE '%Emblem%'), SUM(item LIKE '%Emblem%') "
            "FROM unit_items GROUP BY 1,2,3"):
        b = boards.get((mid, puuid))
        if b and slot in b["units"]:
            b["units"][slot]["items"] = n_items
            b["units"][slot]["emblems"] = n_emb
    for mid, puuid, name, nu, style, tc, tt in conn.execute(
            "SELECT match_id, puuid, name, num_units, style, tier_current, tier_total FROM traits"):
        b = boards.get((mid, puuid))
        if b:
            b["traits"].append({"name": name, "num_units": nu or 0, "style": style or 0,
                                "tier_current": tc or 0, "tier_total": tt or 0})
    for b in boards.values():
        b["units"] = list(b["units"].values())
    return list(boards.values())


# ---- 출력 헬퍼 ------------------------------------------------------------
class Out:
    def __init__(self):
        self.lines = []

    def __call__(self, s=""):
        print(s)
        self.lines.append(s)

    def table(self, headers, rows):
        self("| " + " | ".join(headers) + " |")
        self("|" + "|".join("---" for _ in headers) + "|")
        for r in rows:
            self("| " + " | ".join(str(c) for c in r) + " |")
        self()


def pct(a, b):
    return f"{100.0 * a / b:.1f}%" if b else "-"


def stats(places):
    n = len(places)
    if not n:
        return 0, "-", "-", "-"
    return (n, f"{sum(places) / n:.2f}", pct(sum(p <= 4 for p in places), n),
            pct(sum(p == 1 for p in places), n))


# ---- 1. 보드 구조 ---------------------------------------------------------
def board_structure(boards, out):
    N = len(boards)

    out("## 1a. 보드당 활성 특성 수 (style > 0)")
    by = defaultdict(list)
    for b in boards:
        by[sum(t["style"] > 0 for t in b["traits"])].append(b["placement"])
    out.table(["활성 특성 수", "보드", "비율", "평균 등수", "top4%"],
              [(k, len(v), pct(len(v), N), *stats(v)[1:3]) for k, v in sorted(by.items())])

    out("## 1b. num_units == 0 인데 활성인 특성")
    zero = defaultdict(list)
    zero_tc = Counter()
    for b in boards:
        for t in b["traits"]:
            if t["num_units"] == 0 and (t["style"] > 0 or t["tier_current"] > 0):
                zero[t["name"]].append(b["placement"])
                zero_tc[(t["name"], t["style"], t["tier_current"], t["tier_total"])] += 1
    if zero:
        out.table(["특성", "보드", "보드 비율", "평균 등수", "top4%"],
                  [(short(k), len(v), pct(len(v), N), *stats(v)[1:3])
                   for k, v in sorted(zero.items(), key=lambda kv: -len(kv[1]))])
        out("값 조합 (style / tier_current / tier_total):")
        out.table(["특성", "style", "tier_current", "tier_total", "보드"],
                  [(short(n), s, tc, tt, c) for (n, s, tc, tt), c in zero_tc.most_common(15)])
    else:
        out("(없음)\n")

    out("## 1c. 아이템 3개 든 유닛 수 (캐리 후보, 상징 제외하고 셈)")
    by = defaultdict(list)
    for b in boards:
        k = sum(u["items"] >= 3 for u in b["units"])
        by["3+" if k >= 3 else str(k)].append(b["placement"])
    out.table(["3아이템 유닛 수", "보드", "비율", "평균 등수", "top4%"],
              [(k, len(by[k]), pct(len(by[k]), N), *stats(by[k])[1:3])
               for k in ("0", "1", "2", "3+") if k in by])
    item_hist = Counter(min(u["items"], 3) for b in boards for u in b["units"])
    total_u = sum(item_hist.values())
    out("유닛 단위 아이템 수 분포: " + ", ".join(
        f"{'3+' if k == 3 else k}개 {pct(v, total_u)}" for k, v in sorted(item_hist.items())))
    out()

    out("## 1d. 레벨 분포 × 3성 보유")
    by = defaultdict(list)
    for b in boards:
        by[b["level"]].append(b)
    rows = []
    for lv in sorted(by):
        bs = by[lv]
        three = [b for b in bs if any(u["star"] >= 3 for u in b["units"])]
        rows.append((lv, len(bs), pct(len(bs), N), stats([b["placement"] for b in bs])[1],
                     pct(len(three), len(bs))))
    out.table(["레벨", "보드", "비율", "평균 등수", "3성 1개 이상 보유"], rows)

    by = defaultdict(list)
    for b in boards:
        by[board_kind(b)].append(b["placement"])
    out("리롤 vs 고레벨 (리롤형 = cost ≤ 3 유닛 3성 보유 + 레벨 ≤ 8):")
    out.table(["유형", "보드", "비율", "평균 등수", "top4%"],
              [(k, len(v), pct(len(v), N), *stats(v)[1:3]) for k, v in sorted(by.items())])
    emb = defaultdict(list)
    for b in boards:
        n = sum(u["emblems"] for u in b["units"])
        emb["2+" if n >= 2 else str(n)].append(b["placement"])
    out("상징 보유 수 (보드 특징, 캐리 판정에선 제외):")
    out.table(["상징 수", "보드", "비율", "평균 등수", "top4%"],
              [(k, len(emb[k]), pct(len(emb[k]), N), *stats(emb[k])[1:3])
               for k in ("0", "1", "2+") if k in emb])


def board_kind(b):
    """리롤형: cost ≤ 3 유닛 3성 보유 + 레벨 ≤ 8"""
    three_low = any(u["star"] >= 3 and 0 < u["cost"] <= 3 for u in b["units"])
    if three_low and b["level"] <= 8:
        return "리롤형 (Lv≤8 + 1~3코 3성)"
    if b["level"] >= 9:
        return "고레벨형 (Lv≥9)"
    return "기타 (Lv≤8, 1~3코 3성 없음)"


# ---- 2. 분류 후보 ---------------------------------------------------------
def ranked_traits(b):
    """활성 특성을 '높은 단계' 순으로. num_units==0 제외.
    정렬: tier_current ↓, num_units ↓, style ↓, 이름"""
    ts = [t for t in b["traits"] if t["style"] > 0 and t["num_units"] > 0]
    return sorted(ts, key=lambda t: (-t["tier_current"], -t["num_units"], -t["style"], t["name"]))


def main_carry(b):
    """상징 제외 아이템 최다 → 비싼 유닛(cost) → 높은 성 → 앞 슬롯"""
    if not b["units"]:
        return None
    u = sorted(b["units"], key=lambda u: (-u["items"], -u["cost"], -u["star"], u["slot"]))[0]
    return u["id"]


def deck_A(b):
    ts = ranked_traits(b)[:2]
    return " + ".join(sorted(short(t["name"]) for t in ts)) or "(특성 없음)"


def deck_B(b):
    c = main_carry(b)
    return short(c) if c else "(유닛 없음)"


def deck_C(b):
    ts = ranked_traits(b)[:1]
    return f"{deck_B(b)} / {short(ts[0]['name']) if ts else '-'}"


CANDIDATES = (
    ("A", "최고 단계 활성 특성 상위 2개", deck_A),
    ("B", "메인 캐리 (아이템 최다, 동률 시 비싼 유닛)", deck_B),
    ("C", "메인 캐리 + 최고 단계 특성 1개", deck_C),
)


def compare(boards, out):
    N = len(boards)
    summary = []
    for code, desc, fn in CANDIDATES:
        decks = defaultdict(list)
        per_match = defaultdict(Counter)
        for b in boards:
            d = fn(b)
            b[code] = d
            decks[d].append(b["placement"])
            per_match[b["match_id"]][d] += 1
        big = {d: v for d, v in decks.items() if len(v) >= MIN_DECK_GAMES}
        covered = sum(len(v) for v in big.values())
        contested = sum(c for cnt in per_match.values() for c in cnt.values() if c >= 2)
        match_any = sum(1 for cnt in per_match.values() if any(c >= 2 for c in cnt.values()))
        summary.append((code, desc, len(decks), len(big), pct(covered, N),
                        pct(contested, N), pct(match_any, len(per_match))))

        out(f"## 2{code}. {desc}")
        out(f"덱 {len(decks)}개 · {MIN_DECK_GAMES}판 이상 {len(big)}개 (보드 {pct(covered, N)} 커버) · "
            f"같은 경기 같은 덱 겹침: 보드 {pct(contested, N)}, 경기 {pct(match_any, len(per_match))}")
        out()
        top = sorted(decks.items(), key=lambda kv: -len(kv[1]))[:10]
        out.table(["#", "덱", "판수", "점유율", "평균 등수", "top4%", "1st%"],
                  [(i, d, *[stats(v)[0], pct(len(v), N)], *stats(v)[1:])
                   for i, (d, v) in enumerate(top, 1)])

    out("## 2. 후보 요약")
    out.table(["후보", "규칙", "덱 수", f"{MIN_DECK_GAMES}판+ 덱", f"{MIN_DECK_GAMES}판+ 커버율",
               "겹침(보드)", "겹침(경기)"], summary)
    out("- 겹침(보드): 같은 경기에서 같은 덱으로 분류된 다른 플레이어가 있는 보드 비율")
    out("- 겹침(경기): 그런 쌍이 하나라도 있는 경기 비율")
    out()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tft.db")
    ap.add_argument("--set", type=int, default=18)
    ap.add_argument("--report", default=REPORT)
    args = ap.parse_args(argv)

    conn = db.connect(args.db)  # 새 컬럼(cost, emblems 등) 마이그레이션
    if conn.execute("SELECT 1 FROM units WHERE cost IS NULL LIMIT 1").fetchone():
        print(f"분석층 재생성(cost/emblems 채우기): {db.rebuild_analysis(conn)}경기")
    boards = load_boards(conn, args.set)
    n_matches = len({b["match_id"] for b in boards})
    out = Out()
    out(f"# 덱 분류 탐색 리포트 (set {args.set})")
    out()
    out(f"- 생성: {datetime.now():%Y-%m-%d %H:%M} · DB: `{args.db}`")
    out(f"- 경기 {n_matches}개 · 보드 {len(boards)}개")
    out()
    board_structure(boards, out)
    compare(boards, out)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write("\n".join(out.lines) + "\n")
    print(f"→ {args.report}")


if __name__ == "__main__":
    main()
