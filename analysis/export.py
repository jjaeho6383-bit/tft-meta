"""tft.db → site/public/data/
    meta.json, comps.json, champions.json, traits.json, units.json, items.json,
    champion_builds/<apiName>.json

실행: python3 -m analysis.export --set 18            (최근 N일: config export_window_days, 최신 경기 기준)
      python3 -m analysis.export --set 19 --since "2026-12-02 00:00"
      --exclude-emblem : 챔피언 빌드 통계에서 상징 아이템 제외 (기본: 포함)

분류·티어는 analysis/config.json(확정 규칙)만 따른다. 결과 지표는 라벨에 영향 없음.
출력은 실행마다 같은 순서 (정렬 키 고정) — scripts/update.sh 의 변경 감지용.
"""
import argparse
import datetime
import json
import os
import re
import shutil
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
    items = sorted(counter.items(), key=lambda kv: (-kv[1], str(kv[0])))
    return items[:k] if k else items


def mode(values):
    c = Counter(values)
    return ranked(c, 1)[0][0] if c else None


def r2(x):
    return round(x, 2) if x is not None else None


# ---------------------------------------------------------------- 스킬 설명
TAG = re.compile(r"<[^>]+>")
ICON = re.compile(r"%i:[^%]+%")
VAR = re.compile(r"@([A-Za-z0-9_]+)(\*100)?@")


def fill_ability(desc, variables):
    """CDragon 스킬 설명의 @변수@ 를 1/2/3성 값으로 채운다. 값이 없으면 '?' (지어내지 않음).
    반환: (채운 설명, 채우지 못한 변수 이름 목록)."""
    if not desc:
        return "", []
    vals = {v["name"]: v.get("value") or [] for v in variables or []}
    missing = []

    def sub(m):
        name, pct = m.group(1), m.group(2)
        v = vals.get(name)
        if not v or len(v) < 4:
            missing.append(name)
            return "?"
        xs = [x * 100 if pct else x for x in v[1:4]]
        fmt = [f"{x:.0f}" if abs(x - round(x)) < 1e-6 else f"{x:.2f}".rstrip("0") for x in xs]
        return fmt[0] if len(set(fmt)) == 1 else "/".join(fmt)

    text = desc.replace("\r", "").replace("\\n", "\n").replace("<br>", "\n")
    text = ICON.sub("", text)
    text = VAR.sub(sub, text)
    text = TAG.sub("", text)
    return text.strip(), sorted(set(missing))


# ---------------------------------------------------------------- 덱
def comp_detail(bs, roles, names, item_names):
    n = len(bs)
    unit_cnt = Counter()
    for b in bs:
        unit_cnt.update({u["id"] for u in b["units"]})
    core = [{"id": cid, "name": names.get(cid, cid), "rate": round(c / n, 3)}
            for cid, c in ranked(unit_cnt) if c / n >= CFG["core_unit_min_rate"]]
    item_cnt = Counter()
    for b in bs:
        slot = b["cls"]["carry_slot"]
        for u in b["units"]:
            if u["slot"] == slot:
                item_cnt.update(u["items"])
    carry_items = [{"id": it, "name": item_names.get(it, it), "role": (roles.get(it) or {}).get("role", "unknown"),
                    "rate": round(c / n, 3)} for it, c in ranked(item_cnt, 6)]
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
                "avg": r2(mean([b["placement"] for b in funnel])) if funnel else None,
                "rest_avg": r2(mean([b["placement"] for b in rest])) if rest else None,
                "n": len(funnel),
                "top5": [names.get(k, k) for k, _ in ranked(Counter(
                    u["id"] for b in funnel for u in b["units"]
                    if u["cost"] == 5 and u["slot"] != b["cls"]["carry_slot"]), 3)],
            },
            "prismatic": {"rate": round(len(prism) / n, 3),
                          "avg": r2(mean([b["placement"] for b in prism])) if prism else None,
                          "n": len(prism)},
            "level_dist": {str(k): round(v / n, 3) for k, v in sorted(lv.items())},
            "level_dist_top4": {str(k): round(v / len(top4), 3) for k, v in sorted(lv_top4.items())} if top4 else {},
            "placement_dist": [round(sum(b["placement"] == p for b in bs) / n, 3) for p in range(1, 9)],
        },
    }


def comp_board(bs, carry_id):
    """대표 보드: 유닛(사용률 순, 보드 크기 최빈값만큼) + 최빈 성급 + 유닛별 최빈 아이템 3개 + 활성 특성."""
    n = len(bs)
    unit_cnt, stars, items = Counter(), defaultdict(Counter), defaultdict(Counter)
    for b in bs:
        seen = set()
        for u in b["units"]:
            items[u["id"]].update(u["items"])
            if u["id"] in seen:
                continue
            seen.add(u["id"])
            unit_cnt[u["id"]] += 1
            stars[u["id"]][u["star"]] += 1
    size = min(9, max(7, mode([len({u["id"] for u in b["units"]}) for b in bs]) or 8))
    top = [cid for cid, _ in ranked(unit_cnt)][:size]
    if carry_id and carry_id not in top:
        top = top[:-1] + [carry_id]
    units = [{"id": cid, "rate": round(unit_cnt[cid] / n, 3), "star": ranked(stars[cid], 1)[0][0],
              "items": [it for it, _ in ranked(items[cid], 3)], "carry": cid == carry_id} for cid in top]
    tr_cnt, tr_tier, tr_style = Counter(), defaultdict(Counter), defaultdict(Counter)
    for b in bs:
        for t in b["traits"]:
            if t["tier_current"] and t["num_units"]:  # 히든(유닛 0) 특성 제외
                tr_cnt[t["name"]] += 1
                tr_tier[t["name"]][t["num_units"]] += 1
                tr_style[t["name"]][t["style"]] += 1
    traits = [{"id": tid, "rate": round(c / n, 3), "units": ranked(tr_tier[tid], 1)[0][0],
               "style": ranked(tr_style[tid], 1)[0][0]}
              for tid, c in ranked(tr_cnt) if c / n >= CFG["board_trait_min_rate"]]
    traits.sort(key=lambda t: (-t["style"], -t["rate"], t["id"]))
    return {"units": units, "traits": traits}


# ---------------------------------------------------------------- 챔피언
def stat(acc, place):
    acc[0] += 1
    acc[1] += place
    acc[2] += place == 1
    acc[3] += place <= 4


def champion_stats(boards, n_matches, exclude_emblem):
    """반환: 챔피언 요약 {id: {...}}, 빌드 {id: {...}}.
    빌드 통계 원자료는 [판수, 등수합, 1등수, top4수] — 사이트에서 성급 필터·평균 계산."""
    summ = defaultdict(lambda: {"all": [0, 0, 0, 0], "star": defaultdict(lambda: [0, 0, 0, 0]),
                                "level": Counter()})
    builds = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: [0, 0, 0, 0])))
    singles = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: [0, 0, 0, 0])))
    for b in boards:
        p = b["placement"]
        seen = set()
        for u in b["units"]:
            cid = u["id"]
            its = [i for i in u["items"] if not (exclude_emblem and "Emblem" in i)]
            if len(its) == 3:
                key = "|".join(sorted(its))
                stat(builds[cid][key]["all"], p)
                stat(builds[cid][key][str(u["star"])], p)
            for it in sorted(set(its)):
                stat(singles[cid][it]["all"], p)
                stat(singles[cid][it][str(u["star"])], p)
            if cid in seen:  # 같은 보드의 같은 챔피언 2장은 보드 성적 1회
                continue
            seen.add(cid)
            s = summ[cid]
            stat(s["all"], p)
            stat(s["star"][u["star"]], p)
            s["level"][b["level"]] += 1
    return summ, builds, singles


def pack(acc):
    g, total, wins, top4 = acc
    return {"games": g, "avg": r2(total / g) if g else None, "win": round(wins / g, 3) if g else None,
            "top4": round(top4 / g, 3) if g else None}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tft.db")
    ap.add_argument("--set", type=int, required=True)
    ap.add_argument("--since", default=None, help="KST 'YYYY-MM-DD HH:MM'. 생략 시 최신 경기 - export_window_days")
    ap.add_argument("--out", default=OUT_DIR)
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--exclude-emblem", action="store_true", help="챔피언 빌드 통계에서 상징 제외")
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
    patch = conn.execute(f"SELECT patch, COUNT(*) c FROM matches m WHERE {where} AND patch IS NOT NULL "
                         f"GROUP BY 1 ORDER BY c DESC, patch LIMIT 1").fetchone()

    roles = load_roles(args.set)
    cd = load_cdragon()
    sd = cd["sets"].get(str(args.set))
    if not sd:
        raise SystemExit(f"Community Dragon 데이터에 set {args.set} 없음 — data/cdragon/ko_kr.json 갱신 필요")
    names = {c["apiName"]: c["name"] for c in sd["champions"]}
    item_names = {i["apiName"]: i["name"] for i in cd["items"]}
    trait_ko2id = {t["name"]: t["apiName"] for t in sd["traits"]}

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

    # ---- 덱
    comps = []
    for r in rows:
        if r["label"] == UNKNOWN:
            continue
        bs = by[r["label"]]
        carry = r["carry"]
        cost = bs[0]["cls"]["carry_cost"]
        comps.append({
            "id": slug(r["label"]), "label": r["label"],
            "carry": {"id": carry, "name": names.get(carry, carry), "cost": cost},
            "tier": r["tier"] if r["games"] >= CFG["min_games"] else None,
            "low_sample": r["games"] < CFG["min_games"],
            "games": r["games"], "avg": round(r["avg"], 2),
            "ci": [round(r["ci"][0], 2), round(r["ci"][1], 2)] if r["ci"] else None,
            "top4": round(r["top4"], 3), "win": round(r["win"], 3), "pick": round(r["pick"], 3),
            "contest": round(r["contest"], 3), "contest_warn": r["contest"] >= CFG["contest_warn"],
            "high_rate": round(r["high"], 3),
            "tags": {"style": "리롤" if cost <= 3 else "고밸류", "level": mode([b["level"] for b in bs])},
            "board": comp_board(bs, carry),
            **comp_detail(bs, roles, names, item_names),
        })

    # ---- 챔피언
    summ, builds, singles = champion_stats(boards, n_matches, args.exclude_emblem)
    unit_cost = {}
    for b in boards:
        for u in b["units"]:
            unit_cost[u["id"]] = u["cost"]
    champions, gaps = {}, []
    for c in sd["champions"]:
        cid = c["apiName"]
        if cid not in summ:
            continue
        ab = c.get("ability") or {}
        desc, miss = fill_ability(ab.get("desc"), ab.get("variables"))
        if not ab.get("desc"):
            gaps.append((cid, "설명 없음"))
        elif miss:
            gaps.append((cid, f"수치 없음 {len(miss)}개"))
        st = c.get("stats") or {}
        s = summ[cid]
        champions[cid] = {
            "name": c["name"], "cost": unit_cost.get(cid, c.get("cost")),
            "traits": [trait_ko2id.get(t, t) for t in c.get("traits") or []],
            "ability": {"name": ab.get("name") or "", "desc": desc, "values_missing": bool(miss),
                        "mana": st.get("mana"), "initial_mana": st.get("initialMana")},
            **pack(s["all"]),
            "pick": round(s["all"][0] / n_matches, 3),
            "by_star": {str(k): pack(v) for k, v in sorted(s["star"].items())},
            "level_dist": {str(k): round(v / s["all"][0], 3) for k, v in sorted(s["level"].items())},
        }

    def build_rows(d):
        out = []
        for key, accs in sorted(d.items()):
            out.append({"items": key.split("|"), "s": {k: v for k, v in sorted(accs.items())}})
        out.sort(key=lambda x: (-x["s"]["all"][0], x["items"]))
        return out

    # ---- 쓰기
    os.makedirs(args.out, exist_ok=True)
    bdir = os.path.join(args.out, "champion_builds")
    if os.path.isdir(bdir):
        shutil.rmtree(bdir)
    os.makedirs(bdir)
    for cid in champions:
        with open(os.path.join(bdir, f"{cid}.json"), "w", encoding="utf-8") as f:
            json.dump({"id": cid, "exclude_emblem": args.exclude_emblem,
                       "builds": build_rows(builds[cid]), "items": build_rows(singles[cid])},
                      f, ensure_ascii=False, separators=(",", ":"))

    used_traits = {t["name"] for b in boards for t in b["traits"]}
    traits = {t["apiName"]: {"name": t["name"],
                             "breakpoints": [e.get("minUnits") for e in t.get("effects") or []]}
              for t in sd["traits"] if t["apiName"] in used_traits}
    units = {cid: {"name": c["name"], "cost": c["cost"], "traits": c["traits"]} for cid, c in champions.items()}
    items = {it: {"name": item_names.get(it, it), "role": r["role"]} for it, r in sorted(roles.items())}
    meta = {
        "set": args.set,
        "patch": patch[0] if patch else None,
        "generated_at": datetime.datetime.now(KST).isoformat(timespec="minutes"),
        "window": {
            "since": datetime.datetime.fromtimestamp(since_ms / 1000, KST).isoformat(timespec="minutes"),
            "until": datetime.datetime.fromtimestamp(latest / 1000, KST).isoformat(timespec="minutes"),
            "days": CFG["export_window_days"] if not args.since else None,
        },
        "queue": "랭크", "tiers_sampled": "마스터+",
        "n_matches": n_matches, "n_boards": len(boards), "n_unknown": len(by.get(UNKNOWN, [])),
        "rules": {k: CFG[k] for k in ("classifier", "tie_rule", "tie_rule_desc", "tier_cuts", "tier_rest",
                                       "min_games", "contest_warn", "core_unit_min_rate", "prismatic_style",
                                       "build_tier_cuts", "build_min_games")},
    }
    for name, obj in (("meta", meta), ("comps", comps), ("champions", champions), ("traits", traits),
                      ("units", units), ("items", items)):
        with open(os.path.join(args.out, f"{name}.json"), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    n_tiered = sum(c["tier"] is not None for c in comps)
    print(f"set {args.set}: 경기 {n_matches}, 보드 {len(boards)}, 덱 {len(comps)} (티어 {n_tiered}), "
          f"챔피언 {len(champions)} → {args.out}")
    if gaps:
        print(f"  스킬 설명 빈칸/수치 없음 {len(gaps)}개 (지어내지 않고 '?' 표시): " +
              ", ".join(f"{names.get(c, c)}({why})" for c, why in gaps))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
