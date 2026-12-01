"""아이템 규칙·rarity 매핑·0유닛 특성 검증 (분류 규칙 확정 전 확인용).

실행: python3 -m analysis.verify --db tft.db --set 18
결과: 터미널 + analysis/verify_report.md
"""
import argparse
import os
import re
import sqlite3
from collections import Counter, defaultdict

from collector import db
from analysis.explore import Out, pct, short

REPORT = os.path.join(os.path.dirname(__file__), "verify_report.md")

# 이름 패턴으로 '전투 완성템이 아닐 수도 있는 것' 후보 분류 — 제외 여부는 사용자가 결정
PATTERNS = [
    ("재료(Component)", re.compile(r"_Component_")),
    ("상징(Emblem)", re.compile(r"Emblem")),
    ("유물(Artifact)", re.compile(r"Artifact")),
    ("찬란한(Radiant)", re.compile(r"Radiant")),
    ("전략가 계열(Tactician)", re.compile(r"Tacticians")),
    ("포션류(Potion)", re.compile(r"Potion")),
]


def item_group(name):
    for label, pat in PATTERNS:
        if pat.search(name):
            return label
    return "일반 완성템(패턴 미해당)"


def items_section(conn, setf, out):
    out("## 1. 아이템 검증")
    rows = conn.execute(f"""
        SELECT ui.item, COUNT(*) FROM unit_items ui JOIN matches m USING(match_id)
        WHERE {setf} GROUP BY 1 ORDER BY 2 DESC""").fetchall()
    total = sum(c for _, c in rows)
    out(f"### 1-1. 아이템 빈도 상위 60 (전체 {len(rows)}종, {total}개)")
    out.table(["#", "item", "개수", "비율", "후보 분류"],
              [(i, it, c, pct(c, total), item_group(it)) for i, (it, c) in enumerate(rows[:60], 1)])

    out("### 1-2. 유닛 1명당 아이템 개수 분포")
    dist = conn.execute(f"""
        SELECT COALESCE(n, 0) k, COUNT(*) FROM units u JOIN matches m USING(match_id)
        LEFT JOIN (SELECT match_id, puuid, slot, COUNT(*) n FROM unit_items GROUP BY 1,2,3) c
          USING(match_id, puuid, slot)
        WHERE {setf} GROUP BY k ORDER BY k""").fetchall()
    nu = sum(c for _, c in dist)
    out.table(["아이템 수", "유닛", "비율"], [(k, c, pct(c, nu)) for k, c in dist])

    over = conn.execute(f"""
        SELECT c.match_id, c.puuid, c.slot, c.n FROM
          (SELECT match_id, puuid, slot, COUNT(*) n FROM unit_items GROUP BY 1,2,3) c
        JOIN matches m USING(match_id) WHERE {setf} AND c.n >= 4
        ORDER BY c.n DESC, c.match_id LIMIT 200""").fetchall()
    out(f"### 1-3. 아이템 4개 이상 유닛 예시 (해당 유닛 {len(over)}개{'+' if len(over) == 200 else ''})")
    if not over:
        out("(없음)\n")
    seen = set()
    for mid, puuid, slot, n in over:
        if (mid, puuid) in seen:
            continue
        seen.add((mid, puuid))
        raw = db.load_raw(conn, mid)
        p = next(x for x in raw["info"]["participants"] if x["puuid"] == puuid)
        out(f"**{mid}** · {p['placement']}등 · Lv{p['level']} — 아이템 {n}개 유닛: slot {slot}")
        out("```")
        for i, u in enumerate(p.get("units") or []):
            mark = "  <==" if i == slot else ""
            out(f"[{i}] {u.get('character_id')} ★{u.get('tier')} r{u.get('rarity')} "
                f"itemNames={u.get('itemNames')}{mark}")
        out("```")
        out()
        if len(seen) >= 3:
            break

    out("### 1-4. 전투 완성템이 아닐 수 있는 후보 (이름 패턴, 제외 여부 미정)")
    groups = defaultdict(list)
    for it, c in rows:
        groups[item_group(it)].append((it, c))
    summary = [(g, len(v), sum(c for _, c in v), pct(sum(c for _, c in v), total))
               for g, v in groups.items()]
    out.table(["후보 그룹", "종류", "개수", "전체 아이템 중"], sorted(summary, key=lambda r: -r[2]))
    for label, _ in PATTERNS:
        if label in groups:
            items = groups[label]
            out(f"- **{label}** ({len(items)}종): " +
                ", ".join(f"{short(i)}({c})" for i, c in items))
    out()
    out("참고: `DA_18_EmblemFloraFatalisAugment`는 이름상 증강으로 받은 상징으로 보임. "
        "Radiant는 완성템의 강화판이라 전투 아이템이지만 별도 표시함.")
    out()


def rarity_section(conn, setf, out):
    out("## 2. rarity → 코스트 대조용")
    rar = conn.execute(f"""
        SELECT u.rarity, COUNT(*), COUNT(DISTINCT u.character_id)
        FROM units u JOIN matches m USING(match_id) WHERE {setf} GROUP BY 1 ORDER BY 1""").fetchall()
    for r, n, k in rar:
        top = conn.execute(f"""
            SELECT u.character_id, COUNT(*) FROM units u JOIN matches m USING(match_id)
            WHERE {setf} AND u.rarity = ? GROUP BY 1 ORDER BY 2 DESC LIMIT 5""", (r,)).fetchall()
        out(f"- **rarity {r}** — 유닛 {n}개, 챔피언 {k}종: " +
            ", ".join(f"{cid}({c})" for cid, c in top))
    multi = conn.execute(f"""
        SELECT u.character_id, group_concat(DISTINCT u.rarity) FROM units u JOIN matches m USING(match_id)
        WHERE {setf} GROUP BY 1 HAVING COUNT(DISTINCT u.rarity) > 1""").fetchall()
    out()
    out("rarity 가 2개 이상으로 나온 챔피언: " +
        (", ".join(f"{c}({r})" for c, r in multi) if multi else "없음 (챔피언별 rarity 고정)"))
    out()


def eclipse_section(conn, setf, out):
    out("## 3. num_units=0 활성 특성 보드의 공통점")
    flagged = conn.execute(f"""
        SELECT p.zero_unit_traits, COUNT(*), AVG(p.placement) FROM participants p
        JOIN matches m USING(match_id) WHERE {setf} AND p.zero_unit_traits IS NOT NULL
        GROUP BY 1 ORDER BY 2 DESC""").fetchall()
    n_all = conn.execute(f"SELECT COUNT(*) FROM participants p JOIN matches m USING(match_id) "
                         f"WHERE {setf}").fetchone()[0]
    if not flagged:
        out("(해당 보드 없음)\n")
        return
    out.table(["zero_unit_traits", "보드", "보드 비율", "평균 등수"],
              [(f, c, pct(c, n_all), f"{a:.2f}") for f, c, a in flagged])

    for (flag, n_flag, _) in flagged[:3]:
        cond = "p.zero_unit_traits = ?"
        out(f"### {flag} ({n_flag}보드) — 같이 나온 유닛/아이템 상위 5")
        out("'기준'은 전체 보드에서의 보유율. 배수가 클수록 이 보드에 특이하게 많은 것.")
        for kind, table, col in (("유닛", "units", "character_id"), ("아이템", "unit_items", "item")):
            base = dict(conn.execute(f"""
                SELECT x.{col}, COUNT(DISTINCT x.match_id || x.puuid) FROM {table} x
                JOIN matches m USING(match_id) WHERE {setf} GROUP BY 1"""))
            top = conn.execute(f"""
                SELECT x.{col}, COUNT(DISTINCT x.match_id || x.puuid) c FROM {table} x
                JOIN participants p USING(match_id, puuid) JOIN matches m USING(match_id)
                WHERE {setf} AND {cond} GROUP BY 1 ORDER BY c DESC LIMIT 5""", (flag,)).fetchall()
            out(f"**{kind}**")
            out.table([kind, "보유 보드", "보유율", "기준(전체)", "배수"],
                      [(v, c, pct(c, n_flag), pct(base.get(v, 0), n_all),
                        f"x{(c / n_flag) / (base.get(v, 0) / n_all):.1f}" if base.get(v) else "-")
                       for v, c in top])
        # 상위 5는 흔한 아이템에 묻히므로, 배수 기준 상위도 같이 표시 (보유 5보드 이상)
        lift = []
        for kind, table, col in (("유닛", "units", "character_id"), ("아이템", "unit_items", "item")):
            base = dict(conn.execute(f"""
                SELECT x.{col}, COUNT(DISTINCT x.match_id || x.puuid) FROM {table} x
                JOIN matches m USING(match_id) WHERE {setf} GROUP BY 1"""))
            for v, c in conn.execute(f"""
                SELECT x.{col}, COUNT(DISTINCT x.match_id || x.puuid) FROM {table} x
                JOIN participants p USING(match_id, puuid) JOIN matches m USING(match_id)
                WHERE {setf} AND {cond} GROUP BY 1 HAVING COUNT(DISTINCT x.match_id || x.puuid) >= 5""",
                    (flag,)):
                lift.append((kind, v, c, pct(c, n_flag), pct(base[v], n_all),
                             (c / n_flag) / (base[v] / n_all)))
        lift.sort(key=lambda r: -r[5])
        out("**배수(특이도) 상위 8** — 보유 5보드 이상")
        out.table(["종류", "이름", "보유 보드", "보유율", "기준(전체)", "배수"],
                  [(*r[:5], f"x{r[5]:.1f}") for r in lift[:8]])
    out("※ 이 특성은 덱 분류에 넣지 않고 `participants.zero_unit_traits` 플래그로만 기록함.")
    out()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tft.db")
    ap.add_argument("--set", type=int, default=18)
    ap.add_argument("--report", default=REPORT)
    args = ap.parse_args(argv)
    conn = db.connect(args.db)  # 마이그레이션(zero_unit_traits 컬럼) 포함
    if conn.execute("SELECT COUNT(*) FROM participants WHERE zero_unit_traits IS NOT NULL").fetchone()[0] == 0:
        print(f"분석층 재생성(플래그 채우기): {db.rebuild_analysis(conn)}경기")
    setf = f"m.set_number = {int(args.set)} AND m.queue_id = 1100"
    out = Out()
    n = conn.execute(f"SELECT COUNT(*) FROM matches m WHERE {setf}").fetchone()[0]
    out(f"# 검증 리포트 (set {args.set}, 경기 {n}개)")
    out()
    items_section(conn, setf, out)
    rarity_section(conn, setf, out)
    eclipse_section(conn, setf, out)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write("\n".join(out.lines) + "\n")
    print(f"→ {args.report}")


if __name__ == "__main__":
    main()
