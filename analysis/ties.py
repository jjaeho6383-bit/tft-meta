"""캐리 동률 분석 + 동률 규칙 3종 비교 + MetaTFT 구성 매칭(v2) + auto-data 아이템 목록.

실행: python3 -m analysis.ties --db tft.db --since "2026-11-28 18:00"
결과: 터미널 + analysis/ties_report.md
"""
import argparse
import datetime
import json
import os
from collections import Counter, defaultdict

from collector import db
from analysis import comp_match
from analysis.classify import UNKNOWN, classify_board, load_boards, offense_items
from analysis.explore import Out
from analysis.item_roles import KO, cross_metrics, load_cdragon, roles_file
from analysis.tierlist import KST, METATFT, MIN_GAMES, deck_table, mean, parse_metatft, spearman, tier_of

HERE = os.path.dirname(__file__)
REPORT = os.path.join(HERE, "ties_report.md")
FIVE_COST_CHECK = ("아이번", "케넨", "럭스", "애쉬")


def tied_units(board, roles):
    scored = [(len(offense_items(u, roles)), u) for u in board["units"]]
    top = max((n for n, _ in scored), default=0)
    return [u for n, u in scored if n == top] if top else []


def classify_c(board, roles, names):
    """(c) 동률이면 '{낮은코} + {높은코}' 복합 라벨. 동률 아니면 (a)와 같음."""
    r = classify_board(board, roles, names, tie="high")
    cands = tied_units(board, roles)
    if r["label"] == UNKNOWN or len(cands) < 2:
        return r
    lo = sorted(cands, key=lambda u: (u["cost"], -u["star"], u["slot"]))[0]
    hi = sorted(cands, key=lambda u: (-u["cost"], -u["star"], u["slot"]))[0]
    if lo is hi or lo["id"] == hi["id"]:
        others = [u for u in cands if u["id"] != hi["id"]]
        if not others:
            return r  # 같은 챔피언 두 장이 동률
        lo = sorted(others, key=lambda u: (u["cost"], -u["star"], u["slot"]))[0]
    ln, hn = names.get(lo["id"], lo["id"]), names.get(hi["id"], hi["id"])
    if lo["cost"] == hi["cost"]:
        ln, hn = sorted((ln, hn))  # 같은 코스트면 이름순으로 고정 (A + B 와 B + A 가 갈리지 않게)
    return dict(r, label=f"{ln} + {hn}")


def carry_corr(boards, mt_decks, cls_key):
    """v1: 대표 캐리 기준 (우리 30판+ 캐리만)."""
    mt = defaultdict(list)
    for d in mt_decks:
        mt[d["primary"]].append(d)
    by_carry = defaultdict(list)
    for b in boards:
        if b[cls_key]["carry"]:
            by_carry[b[cls_key]["carry"]].append(b["placement"])
    xs, ys = [], []
    for ds in mt.values():
        pl = [p for i in ds[0]["carry_ids"] for p in by_carry.get(i, [])]
        if len(pl) >= MIN_GAMES:
            w = sum(d["pick"] for d in ds)
            xs.append(sum(d["avg"] * d["pick"] for d in ds) / w)
            ys.append(mean(pl))
    return (spearman(xs, ys), len(xs)) if len(xs) >= 3 else (float("nan"), len(xs))


def label_to_deck_corr(boards, cls_key, mt_avg):
    """v2 규칙별: 30판+ 라벨 → 가장 많이 배정된 MetaTFT 덱, 라벨 평균 vs 그 덱 MetaTFT 평균."""
    by = defaultdict(list)
    for b in boards:
        by[b[cls_key]["label"]].append(b)
    xs, ys = [], []
    for lab, bs in by.items():
        if lab == UNKNOWN or len(bs) < MIN_GAMES:
            continue
        deck, _ = Counter(b["mt_deck"] for b in bs).most_common(1)[0]
        if deck == comp_match.UNASSIGNED:
            continue
        xs.append(mt_avg[deck])
        ys.append(mean([b["placement"] for b in bs]))
    return (spearman(xs, ys), len(xs)) if len(xs) >= 3 else (float("nan"), len(xs))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tft.db")
    ap.add_argument("--set", type=int, default=18)
    ap.add_argument("--since", default="2026-11-28 18:00", help="KST")
    args = ap.parse_args(argv)
    conn = db.connect(args.db)
    since_ms = int(datetime.datetime.strptime(args.since, "%Y-%m-%d %H:%M").replace(tzinfo=KST).timestamp() * 1000)
    where = f"m.set_number = {int(args.set)} AND m.queue_id = 1100 AND m.game_datetime >= {since_ms}"
    with open(roles_file(args.set), encoding="utf-8") as f:
        roles = json.load(f)
    cd = load_cdragon()
    champs = cd["sets"][str(args.set)]["champions"]
    names = {c["apiName"]: c["name"] for c in champs}
    ko2ids = defaultdict(list)
    for c in champs:
        ko2ids[c["name"]].append(c["apiName"])
    trait_ko2id = {t["name"]: t["apiName"] for t in cd["sets"][str(args.set)]["traits"]}

    boards = load_boards(conn, where)
    n_matches = len({b["match_id"] for b in boards})
    cost_of = {}
    for b in boards:
        for u in b["units"]:
            cost_of[u["id"]] = u["cost"]
        b["a"] = classify_board(b, roles, names, tie="high")
        b["b"] = classify_board(b, roles, names, tie="low")
        b["c"] = classify_c(b, roles, names)
        b["tied_units"] = tied_units(b, roles)

    out = Out()
    out(f"# 동률 분석 · 동률 규칙 비교 · MetaTFT 구성 매칭 (경기 {n_matches}, 보드 {len(boards)})")
    out()

    # ---- 3-1 동률 조합
    tied = [b for b in boards if b["a"]["tied"]]
    out(f"## 3-1. 동률 보드 {len(tied)}/{len(boards)} ({len(tied) / len(boards):.1%}) — 동률 유닛 조합 상위 15")
    out("조합은 코스트 높은 순. 괄호는 코스트. offense 수 = 동률 유닛 각각의 offense 아이템 수.")
    out()
    combos = defaultdict(list)
    for b in tied:
        us = sorted({(u["cost"], names.get(u["id"], u["id"])) for u in b["tied_units"]}, reverse=True)
        key = " = ".join(f"{n}({c})" for c, n in us)
        combos[(key, len(offense_items(b["tied_units"][0], roles)))].append(b["placement"])
    rows = sorted(combos.items(), key=lambda kv: -len(kv[1]))[:15]
    out.table(["동률 조합", "offense 수", "판수", "평균 등수", "top4"],
              [(k, n, len(pl), f"{mean(pl):.2f}", f"{sum(p <= 4 for p in pl) / len(pl):.1%}")
               for (k, n), pl in rows])
    by_n = Counter(len(offense_items(b["tied_units"][0], roles)) for b in tied)
    out("동률 보드의 offense 수 분포: " + ", ".join(f"{k}개 {v}" for k, v in sorted(by_n.items())))
    out()

    # ---- 3-2 5코 라벨 검증
    out("## 3-2. 5코 라벨 검증: 단독 캐리 vs 동률에서 5코로 선택")
    r32 = []
    for nm in FIVE_COST_CHECK:
        bs = [b for b in boards if b["a"]["label"] == nm]
        solo = [b["placement"] for b in bs if not b["a"]["tied"]]
        tie = [b["placement"] for b in bs if b["a"]["tied"]]
        partners = Counter(names.get(u["id"], u["id"]) for b in bs if b["a"]["tied"]
                           for u in b["tied_units"] if u["id"] != b["a"]["carry"])
        r32.append((nm, len(bs), f"{mean([b['placement'] for b in bs]):.2f}",
                    len(solo), f"{mean(solo):.2f}" if solo else "-",
                    len(tie), f"{mean(tie):.2f}" if tie else "-",
                    ", ".join(f"{p}({c})" for p, c in partners.most_common(3))))
    out.table(["라벨", "전체 판수", "전체 평균", "단독 판수", "단독 평균", "동률 판수", "동률 평균",
               "동률 상대 상위 3"], r32)

    # ---- MetaTFT 데이터
    mt_decks = parse_metatft(METATFT, ko2ids, trait_ko2id)
    has_units = all(d["units_ko"] for d in mt_decks)
    mt_avg = {d["deck"]: d["avg"] for d in mt_decks}

    # ---- 3-3 규칙 비교
    out("## 3-3. 동률 규칙 3종 비교")
    out("(a) 코스트 높은 쪽 · (b) 코스트 낮은 쪽 · (c) 동률이면 '{낮은코} + {높은코}' 복합 라벨")
    out()
    if has_units:
        deck_sets, _ = comp_match.deck_unit_sets(mt_decks, ko2ids, comp_match.ALIASES)
        deck_sets_raw, _ = comp_match.deck_unit_sets(mt_decks, ko2ids)
        deck_meta = {d["deck"]: (d["trait_id"], set(d["carry_ids"])) for d in mt_decks}
        for b in boards:
            b["carry"] = b["a"]["carry"]
            b["mt_deck"], b["mt_j"] = comp_match.assign(b, deck_sets, cost_of, deck_meta=deck_meta)
            b["mt_deck_raw"], _ = comp_match.assign(b, deck_sets_raw, cost_of, deck_meta=deck_meta)
    summary = []
    tiers = {}
    for key in ("a", "b", "c"):
        rows_k = deck_table([dict(b, cls=b[key]) for b in boards], n_matches)
        tiers[key] = rows_k
        n30 = [r for r in rows_k if r["label"] != UNKNOWN and r["games"] >= MIN_GAMES]
        s_list = [f"{r['label']}({r['avg']:.2f}, {r['games']})" for r in n30 if r["tier"] == "S"]
        rho1, n1 = carry_corr(boards, mt_decks, key) if key != "c" else (float("nan"), 0)
        v1 = f"{rho1:.3f} (n={n1})" if key != "c" else "해당 없음(복합 라벨)"
        if has_units:
            rho2, n2 = label_to_deck_corr(boards, key, mt_avg)
            v2 = f"{rho2:.3f} (n={n2})"
        else:
            v2 = "대기(MetaTFT 구성 필요)"
        cov = sum(r["games"] for r in n30) / len(boards)
        summary.append((key, len([r for r in rows_k if r["label"] != UNKNOWN]), len(n30), f"{cov:.1%}",
                        len(s_list), v1, v2))
        out(f"**({key}) S티어 ({len(s_list)}개):** " + (", ".join(s_list) or "없음"))
        out()
    out.table(["규칙", "덱 수(전체)", "30판+ 덱", "30판+ 커버율", "S티어 수", "MetaTFT ρ v1(캐리)",
               "MetaTFT ρ v2(구성)"], summary)
    comp_rows = [r for r in tiers["c"] if " + " in r["label"] and r["games"] >= MIN_GAMES]
    out(f"(c) 복합 라벨 중 30판+ ({len(comp_rows)}개)")
    out.table(["티어", "복합 라벨", "판수", "평균 등수", "top4", "1등"],
              [(r["tier"], r["label"], r["games"], f"{r['avg']:.2f}", f"{r['top4']:.1%}", f"{r['win']:.1%}")
               for r in comp_rows])

    # ---- 2. 구성 매칭
    out("## 2. MetaTFT 비교 v2 — 유닛 구성 매칭")
    if not has_units:
        missing = [d["deck"] for d in mt_decks if not d["units_ko"]]
        out(f"**대기:** metatft_18_7_master.csv 에 units 열(덱별 유닛 8~9개, '|' 구분)이 필요함. "
            f"구성 없는 덱 {len(missing)}/{len(mt_decks)}개.")
        out()
    else:
        _, fails = comp_match.deck_unit_sets(mt_decks, ko2ids)
        out(f"- 유닛명 매핑 실패: {', '.join(fails) or '없음'}")
        out(f"- 가정: {', '.join(f'{k} → {v}' for k, v in comp_match.ALIASES.items())} "
            "(CDragon 이름 '파수꾼'). 아래 표는 이 가정 적용. 미적용 결과는 표 아래 한 줄.")
        un = sum(b["mt_deck"] == comp_match.UNASSIGNED for b in boards)
        out(f"- 가중 Jaccard(가중치=코스트) {comp_match.MIN_JACCARD:.0%} 미만 미배정: "
            f"{un}/{len(boards)} ({un / len(boards):.1%})")
        same = defaultdict(list)
        for d, ds in deck_sets.items():
            same[frozenset(ds)].append(d)
        groups = [g for g in same.values() if len(g) > 1]
        out("- 유닛 목록이 완전히 같은 덱: " + ("; ".join(" = ".join(g) for g in groups) or "없음") +
            " → J 동률은 덱 특성 활성 단계, 다음으로 보드 캐리(규칙 a)가 덱 대표 캐리인지로 배정")
        js = sorted(b["mt_j"] for b in boards)
        out(f"- 최고 J 분포: 25% {js[len(js) // 4]:.2f} / 중앙 {js[len(js) // 2]:.2f} / 75% {js[3 * len(js) // 4]:.2f}")
        out()

        def deck_rows(key):
            by = comp_match.per_deck(boards, key)
            xs, ys, rows2 = [], [], []
            for d in sorted(mt_decks, key=lambda d: d["avg"]):
                pl = by.get(d["deck"], [])
                o = mean(pl) if pl else None
                rows2.append((d["tier"], d["deck"], f"{d['avg']:.2f}", d["pick"], len(pl),
                              f"{len(pl) / n_matches:.2f}", f"{o:.2f}" if pl else "-",
                              tier_of(o, len(pl)) if pl else "-", f"{o - d['avg']:+.2f}" if pl else "-"))
                if len(pl) >= MIN_GAMES:
                    xs.append(d["avg"])
                    ys.append(o)
            return rows2, xs, ys

        rows2, xs, ys = deck_rows("mt_deck")
        out.table(["Meta 티어", "MetaTFT 덱", "Meta 평균", "Meta 선택률", "우리 판수", "우리 픽률", "우리 평균",
                   "우리 티어", "차이"], rows2)
        if len(xs) >= 3:
            out(f"**스피어만 ρ = {spearman(xs, ys):.3f}** (우리 30판+ MetaTFT 덱 n = {len(xs)})")
        _, xr, yr = deck_rows("mt_deck_raw")
        unr = sum(b["mt_deck_raw"] == comp_match.UNASSIGNED for b in boards)
        out(f"- 감시자 가정 미적용 시: ρ = {spearman(xr, yr):.3f} (n = {len(xr)}), 미배정 {unr / len(boards):.1%}"
            if len(xr) >= 3 else "- 감시자 가정 미적용 시: 매칭 부족")
        out()
        lab_n_all = {}
        for key in ("a", "b"):
            out(f"**D″ 라벨 상위 20 → MetaTFT 덱 교차표 (규칙 {key})**")
            lab_n = Counter(b[key]["label"] for b in boards if b[key]["label"] != UNKNOWN)
            cross = []
            for lab, n in lab_n.most_common(20):
                c = Counter(b["mt_deck"] for b in boards if b[key]["label"] == lab)
                cross.append((lab, n, "; ".join(f"{dk} {k / n:.0%}" for dk, k in c.most_common(3))))
            out.table(["D″ 라벨", "판수", "MetaTFT 덱 상위 3 (비율)"], cross)

    # ---- 5코 몰아주기 변형 (규칙 b)
    out("## 추가. (b) 규칙: 5코가 동률로 졌지만 offense 2개 이상 든 보드 비율 (덱별, 30판+)")
    out("= 동률 후보에 5코가 있고, 캐리로는 더 낮은 코스트가 뽑혔으며, 동률 offense 수 ≥ 2인 보드.")
    out()
    by_b = defaultdict(list)
    for b in boards:
        by_b[b["b"]["label"]].append(b)
    fc_rows = []
    for lab, bs in by_b.items():
        if lab == UNKNOWN or len(bs) < MIN_GAMES:
            continue
        hit, partners = [], Counter()
        for b in bs:
            cands = b["tied_units"]
            n_off = len(offense_items(cands[0], roles)) if cands else 0
            fives = [u for u in cands if u["cost"] == 5]
            if b["b"]["tied"] and n_off >= 2 and fives and b["b"]["carry_cost"] < 5:
                hit.append(b)
                partners.update(names.get(u["id"], u["id"]) for u in fives)
        if not hit:
            fc_rows.append((lab, len(bs), "0.0%", "-", f"{mean([b['placement'] for b in bs]):.2f}", "-"))
            continue
        rest = [b["placement"] for b in bs if b not in hit]
        fc_rows.append((lab, len(bs), f"{len(hit) / len(bs):.1%}", f"{mean([b['placement'] for b in hit]):.2f}",
                        f"{mean(rest):.2f}" if rest else "-",
                        ", ".join(f"{p}({c})" for p, c in partners.most_common(3))))
    fc_rows.sort(key=lambda r: -float(r[2].rstrip("%")))
    out.table(["(b) 라벨", "판수", "5코 몰아주기 비율", "해당 보드 평균", "나머지 평균", "5코 상위"], fc_rows)

    # ---- 4. auto-data 아이템
    out("## 4. auto-data 아이템 (보유 유닛 수 순)")
    setf = f"m.set_number = {int(args.set)} AND m.queue_id = 1100"
    metrics = cross_metrics(conn, setf)
    used = Counter()
    for b in boards:
        if b["a"]["carry_slot"] is None:
            continue
        carry = next(u for u in b["units"] if u["slot"] == b["a"]["carry_slot"])
        for it in set(offense_items(carry, roles)):
            used[it] += 1
    cd_items = {i["apiName"]: i for i in cd["items"]}
    ad = [(it, r) for it, r in roles.items() if r["source"] == "auto-data"]
    ad.sort(key=lambda x: -metrics.get(x[0], (0,))[0])
    out(f"총 {len(ad)}개. 탱커/딜러 지표는 set 18 랭크 전체 기준, '캐리 판정 보드'는 최근 3일 규칙 (a)에서 캐리의 offense로 집계된 보드 수.")
    out()
    out.table(["#", "이름", "아이템 ID", "역할", "보유 유닛", "탱커지표", "딜러지표", "캐리 판정 보드"],
              [(i, (cd_items.get(it) or {}).get("name", ""), it, KO[r["role"]], metrics.get(it, (0, 0, 0))[0],
                f"{metrics.get(it, (0, 0, 0))[1]:.0%}", f"{metrics.get(it, (0, 0, 0))[2]:.0%}", used.get(it, 0))
               for i, (it, r) in enumerate(ad, 1)])

    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(out.lines) + "\n")
    print(f"→ {REPORT}")


if __name__ == "__main__":
    main()
