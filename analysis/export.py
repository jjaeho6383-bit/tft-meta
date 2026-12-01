"""tft.db → site/public/data/{meta,comps,units,items}.json

실행: python3 -m analysis.export --set 18            (최근 N일: config export_window_days, 최신 경기 기준)
      python3 -m analysis.export --set 19 --since "2026-12-02 00:00"

분류·티어는 analysis/config.json(확정 규칙)만 따른다. 결과 지표는 라벨에 영향 없음.
"""
import argparse
import datetime
import json
import os
import re
from collections import Counter, defaultdict

from collector import db
from analysis.classify import UNKNOWN, classify_board, is_five_cost_funnel, load_boards
from analysis.config import CFG
from analysis.item_roles import load_cdragon, load_roles
from analysis.tierlist import KST, bootstrap_ci, deck_table, mean

HERE = os.path.dirname(__file__)
OUT_DIR = os.path.join(HERE, "..", "site", "public", "data")


def slug(label):
    s = re.sub(r"\s+", "-", label.strip())
    return re.sub(r"[^\w\-가-힣]", "", s).lower()


def ranked(counter, k=None):
    """Counter 를 (빈도 내림차순, 키 오름차순)으로 — 실행마다 같은 순서 보장 (해시 무작위화 무관)."""
    items = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    return items[:k] if k else items


def comp_detail(bs, roles, names, item_names):
    n = len(bs)
    # 핵심 유닛: 덱 보드 중 사용률 ≥ core_unit_min_rate (같은 보드 중복은 1회)
    unit_cnt = Counter()
    for b in bs:
        unit_cnt.update({u["id"] for u in b["units"]})
    core = [{"id": cid, "name": names.get(cid, cid), "rate": round(c / n, 3)}
            for cid, c in ranked(unit_cnt) if c / n >= CFG["core_unit_min_rate"]]
    # 캐리 아이템 상위 (캐리 유닛 슬롯 기준)
    item_cnt = Counter()
    for b in bs:
        slot = b["cls"]["carry_slot"]
        for u in b["units"]:
            if u["slot"] == slot:
                item_cnt.update(u["items"])
    carry_items = [{"id": it, "name": item_names.get(it, it), "role": (roles.get(it) or {}).get("role", "unknown"),
                    "rate": round(c / n, 3)} for it, c in ranked(item_cnt, 6)]
    # 결과 지표 (라벨에 영향 없음)
    funnel = [b for b in bs if b["funnel"]]
    rest = [b for b in bs if not b["funnel"]]
    prism = [b for b in bs if any(t.get("style") == CFG["prismatic_style"] for t in b["traits"])]
    lv = Counter(b["level"] for b in bs)
    top4 = [b for b in bs if b["placement"] <= 4]
    lv_top4 = Counter(b["level"] for b in top4)
    return {
        "core_units": core,
        "carry_items": carry_items,
        "metrics": {
            "five_cost_funnel": {
                "rate": round(len(funnel) / n, 3),
                "avg": round(mean([b["placement"] for b in funnel]), 2) if funnel else None,
                "rest_avg": round(mean([b["placement"] for b in rest]), 2) if rest else None,
                "n": len(funnel),
                "top5": [names.get(k, k) for k, _ in ranked(Counter(
                    u["id"] for b in funnel for u in b["units"]
                    if u["cost"] == 5 and u["slot"] != b["cls"]["carry_slot"]), 3)],
            },
            "prismatic": {"rate": round(len(prism) / n, 3),
                          "avg": round(mean([b["placement"] for b in prism]), 2) if prism else None,
                          "n": len(prism)},
            "level_dist": {str(k): round(v / n, 3) for k, v in sorted(lv.items())},
            "level_dist_top4": {str(k): round(v / len(top4), 3) for k, v in sorted(lv_top4.items())} if top4 else {},
            "placement_dist": [round(sum(b["placement"] == p for b in bs) / n, 3) for p in range(1, 9)],
        },
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tft.db")
    ap.add_argument("--set", type=int, required=True)
    ap.add_argument("--since", default=None, help="KST 'YYYY-MM-DD HH:MM'. 생략 시 최신 경기 - export_window_days")
    ap.add_argument("--out", default=OUT_DIR)
    ap.add_argument("--boot", type=int, default=1000)
    args = ap.parse_args(argv)

    conn = db.connect(args.db)
    base = f"m.set_number = {int(args.set)} AND m.queue_id = 1100"
    latest = conn.execute(f"SELECT MAX(game_datetime) FROM matches m WHERE {base}").fetchone()[0]
    if not latest:
        print(f"set {args.set} 랭크 경기 0판 — export 하지 않음")
        return 1
    if args.since:
        since = datetime.datetime.strptime(args.since, "%Y-%m-%d %H:%M").replace(tzinfo=KST)
        since_ms = int(since.timestamp() * 1000)
    else:
        since_ms = latest - CFG["export_window_days"] * 86400 * 1000
    where = f"{base} AND m.game_datetime >= {since_ms}"

    roles = load_roles(args.set)
    cd = load_cdragon()
    sd = cd["sets"].get(str(args.set))
    if not sd:
        raise SystemExit(f"Community Dragon 데이터에 set {args.set} 없음 — data/cdragon/ko_kr.json 갱신 필요")
    names = {c["apiName"]: c["name"] for c in sd["champions"]}
    item_names = {i["apiName"]: i["name"] for i in cd["items"]}

    boards = load_boards(conn, where)
    n_matches = len({b["match_id"] for b in boards})
    for b in boards:
        b["cls"] = classify_board(b, roles, names)
        b["funnel"] = is_five_cost_funnel(b, roles, b["cls"])
    ci = bootstrap_ci(boards, lambda b: b["cls"]["label"], n_iter=args.boot)
    rows = deck_table(boards, n_matches, ci)
    rows.sort(key=lambda r: (r["label"] == UNKNOWN, r["tier"] == "관찰 중", round(r["avg"], 6), r["label"]))
    by = defaultdict(list)
    for b in boards:
        by[b["cls"]["label"]].append(b)

    used_units = set()
    comps = []
    for r in rows:
        if r["label"] == UNKNOWN:
            continue
        bs = by[r["label"]]
        carry = r["carry"]
        d = comp_detail(bs, roles, names, item_names)
        used_units.update(u["id"] for u in d["core_units"])
        used_units.add(carry)
        comps.append({
            "id": slug(r["label"]), "label": r["label"],
            "carry": {"id": carry, "name": names.get(carry, carry), "cost": bs[0]["cls"]["carry_cost"]},
            "tier": r["tier"] if r["games"] >= CFG["min_games"] else None,
            "low_sample": r["games"] < CFG["min_games"],
            "games": r["games"], "avg": round(r["avg"], 2),
            "ci": [round(r["ci"][0], 2), round(r["ci"][1], 2)] if r["ci"] else None,
            "top4": round(r["top4"], 3), "win": round(r["win"], 3), "pick": round(r["pick"], 3),
            "contest": round(r["contest"], 3), "contest_warn": r["contest"] >= CFG["contest_warn"],
            "high_rate": round(r["high"], 3),
            **d,
        })
    unk = by.get(UNKNOWN, [])
    unit_cost = {}
    for b in boards:
        for u in b["units"]:
            unit_cost[u["id"]] = u["cost"]
    units = {c["apiName"]: {"name": c["name"], "cost": unit_cost.get(c["apiName"], c.get("cost")),
                            "traits": c.get("traits", [])}
             for c in sd["champions"] if c["apiName"] in unit_cost}
    items = {it: {"name": item_names.get(it, it), "role": r["role"]} for it, r in roles.items()}
    meta = {
        "set": args.set,
        "generated_at": datetime.datetime.now(KST).isoformat(timespec="minutes"),
        "window": {
            "since": datetime.datetime.fromtimestamp(since_ms / 1000, KST).isoformat(timespec="minutes"),
            "until": datetime.datetime.fromtimestamp(latest / 1000, KST).isoformat(timespec="minutes"),
        },
        "queue": "랭크", "tiers_sampled": "마스터 이상",
        "n_matches": n_matches, "n_boards": len(boards), "n_unknown": len(unk),
        "rules": {k: CFG[k] for k in ("classifier", "tie_rule", "tie_rule_desc", "tier_cuts", "tier_rest",
                                       "min_games", "contest_warn", "core_unit_min_rate")},
    }
    os.makedirs(args.out, exist_ok=True)
    for name, obj in (("meta", meta), ("comps", comps), ("units", units), ("items", items)):
        with open(os.path.join(args.out, f"{name}.json"), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    n_tiered = sum(c["tier"] is not None for c in comps)
    print(f"set {args.set}: 경기 {n_matches}, 보드 {len(boards)}, 덱 {len(comps)} (티어 {n_tiered}) → {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
