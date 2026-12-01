"""D″ 티어리스트 + MetaTFT 비교.

실행: python3 -m analysis.tierlist --db tft.db --since "2026-11-28 18:00"
결과: 터미널 + analysis/tierlist_report.md
"""
import argparse
import csv
import datetime
import json
import os
import random
from collections import defaultdict

from collector import db
from analysis.classify import UNKNOWN, classify_board, load_boards
from analysis.explore import Out
from analysis.config import CFG
from analysis.item_roles import load_cdragon, roles_file

HERE = os.path.dirname(__file__)
REPORT = os.path.join(HERE, "tierlist_report.md")
METATFT = os.path.join(HERE, "metatft_18_7_master.csv")
MIN_GAMES = CFG["min_games"]
CUTS = tuple(CFG["tier_cuts"])
KST = datetime.timezone(datetime.timedelta(hours=9))


def tier_of(avg, games=None):
    if games is not None and games < MIN_GAMES:
        return "관찰 중"
    for t, cut in CUTS:
        if avg <= cut:
            return t
    return CFG["tier_rest"]


def mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def bootstrap_ci(boards, key, n_iter=1000, seed=0):
    """match_id 클러스터 부트스트랩. key(board) → 그룹. {group: (lo, hi)}."""
    per_match = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for b in boards:
        g = key(b)
        if g is None:
            continue
        s = per_match[b["match_id"]][g]
        s[0] += b["placement"]
        s[1] += 1
    mids = list(per_match)
    rng = random.Random(seed)
    samples = defaultdict(list)
    for _ in range(n_iter):
        tot = defaultdict(lambda: [0, 0])
        for _ in range(len(mids)):
            for g, (s, c) in per_match[mids[rng.randrange(len(mids))]].items():
                t = tot[g]
                t[0] += s
                t[1] += c
        for g, (s, c) in tot.items():
            samples[g].append(s / c)
    ci = {}
    for g, xs in samples.items():
        xs.sort()
        ci[g] = (xs[int(0.025 * len(xs))], xs[min(len(xs) - 1, int(0.975 * len(xs)))])
    return ci


def spearman(xs, ys):
    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return r
    rx, ry = ranks(xs), ranks(ys)
    mx, my = mean(rx), mean(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx) ** 0.5
    vy = sum((b - my) ** 2 for b in ry) ** 0.5
    return cov / (vx * vy) if vx and vy else float("nan")


def deck_table(boards, n_matches, ci=None):
    by = defaultdict(list)
    for b in boards:
        by[b["cls"]["label"]].append(b)
    label_in_match = defaultdict(lambda: defaultdict(int))
    for b in boards:
        label_in_match[b["match_id"]][b["cls"]["label"]] += 1
    rows = []
    for lab, bs in by.items():
        pl = [b["placement"] for b in bs]
        avg = mean(pl)
        rows.append({
            "label": lab, "games": len(bs), "avg": avg, "ci": (ci or {}).get(lab),
            "top4": sum(p <= 4 for p in pl) / len(pl), "win": sum(p == 1 for p in pl) / len(pl),
            "pick": len(bs) / n_matches,
            "contest": sum(label_in_match[b["match_id"]][lab] > 1 for b in bs) / len(bs),
            "high": sum(b["cls"]["confidence"] == "high" for b in bs) / len(bs),
            "carry": bs[0]["cls"]["carry"],
            "tier": "-" if lab == UNKNOWN else tier_of(avg, len(bs)),
        })
    rows.sort(key=lambda r: (r["label"] == UNKNOWN, r["tier"] == "관찰 중", r["avg"]))
    return rows


def parse_metatft(path, ko2ids, trait_ko2id):
    decks = []
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            carries = [c.strip() for c in r["carry"].split("+")]
            trait_name = r["deck"]
            for c in sorted(carries, key=len, reverse=True):
                trait_name = trait_name.replace(c, " ")
            # 캐리 칸에 없는 유닛 이름(예: '기원자 티모 알리스타'의 알리스타)도 덱 이름 끝에서 제거
            toks = trait_name.split()
            while len(toks) > 1 and toks[-1] in ko2ids and toks[-1] not in trait_ko2id:
                toks.pop()
            trait_name = " ".join(toks)
            trait_name = " ".join(trait_name.split())
            decks.append({**r, "avg": float(r["avg_place"]), "pick": float(r["pick_rate"]),
                          "carries": carries, "primary": carries[0],
                          "units_ko": [x.strip() for x in (r.get("units") or "").split("|") if x.strip()],
                          "carry_ids": ko2ids.get(carries[0], []),
                          "trait_ko": trait_name, "trait_id": trait_ko2id.get(trait_name)})
    return decks


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tft.db")
    ap.add_argument("--set", type=int, default=18)
    ap.add_argument("--since", default="2026-11-28 18:00", help="KST")
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--roles", default=None, help="기본: analysis/item_roles_{set}.json")
    ap.add_argument("--baseline-roles", default=None, help="유물 민감도 비교용 (A) 역할표")
    ap.add_argument("--report", default=REPORT)
    ap.add_argument("--title", default="")
    args = ap.parse_args(argv)

    conn = db.connect(args.db)
    since = datetime.datetime.strptime(args.since, "%Y-%m-%d %H:%M").replace(tzinfo=KST)
    since_ms = int(since.timestamp() * 1000)
    where = f"m.set_number = {int(args.set)} AND m.queue_id = 1100 AND m.game_datetime >= {since_ms}"
    with open(args.roles or roles_file(args.set), encoding="utf-8") as f:
        roles = json.load(f)
    cd = load_cdragon()
    champs = cd["sets"][str(args.set)]["champions"]
    names = {c["apiName"]: c["name"] for c in champs}
    ko2ids = defaultdict(list)
    for c in champs:
        ko2ids[c["name"]].append(c["apiName"])
    trait_ko2id = {t["name"]: t["apiName"] for t in cd["sets"][str(args.set)]["traits"]}

    out = Out()
    boards = load_boards(conn, where)
    n_matches = len({b["match_id"] for b in boards})
    out(f"# D″ 티어리스트 (set {args.set}, KST {args.since} 이후, 랭크){args.title}")
    out()
    out(f"**사용 데이터: 경기 {n_matches}개, 보드 {len(boards)}개**")
    out()

    for b in boards:
        b["cls"] = classify_board(b, roles, names)  # config 동률 규칙
        b["cls_b"] = classify_board(b, roles, names, tie="high" if CFG["tie_rule"] == "low" else "low")

    # ---- 2. 티어리스트
    ci = bootstrap_ci(boards, lambda b: b["cls"]["label"], n_iter=args.boot)
    rows = deck_table(boards, n_matches, ci)
    out("## 2. 우리 티어리스트 (D″, 동률 규칙: config.json)")
    out("픽률 = 판수 / 경기 수 (MetaTFT 선택률과 같은 단위). 경합률 = 같은 경기에 같은 라벨이 또 있는 보드 비율.")
    out()
    out.table(["티어", "라벨", "판수", "평균 등수", "95% CI", "top4", "1등", "픽률", "경합률", "high 비율"],
              [(r["tier"], r["label"], r["games"], f"{r['avg']:.2f}",
                f"{r['ci'][0]:.2f}–{r['ci'][1]:.2f}" if r["ci"] else "-",
                f"{r['top4']:.1%}", f"{r['win']:.1%}", f"{r['pick']:.2f}",
                f"{r['contest']:.1%}", f"{r['high']:.0%}") for r in rows])

    # ---- 품질 지표
    out("### 품질 지표")
    big = {r["label"] for r in rows if r["games"] >= MIN_GAMES and r["label"] != UNKNOWN}
    cov = []
    for p in range(1, 9):
        bs = [b for b in boards if b["placement"] == p]
        cov.append((p, len(bs), f"{sum(b['cls']['label'] != UNKNOWN for b in bs) / len(bs):.1%}",
                    f"{sum(b['cls']['label'] in big for b in bs) / len(bs):.1%}"))
    out.table(["등수", "보드", "라벨 있음(UNKNOWN 아님)", "30판+ 덱에 포함"], cov)
    n_high = sum(b["cls"]["confidence"] == "high" for b in boards)
    unchecked = sum(b["cls"]["unchecked_used"] for b in boards)
    changed = sum(b["cls"]["label"] != b["cls_b"]["label"] for b in boards)
    tied = sum(b["cls"]["tied"] for b in boards)
    out(f"- high 신뢰도 보드: {n_high}/{len(boards)} ({n_high / len(boards):.1%})")
    out(f"- **checked=false 항목(auto·researched)이 캐리 판정(캐리의 offense 집계)에 쓰인 보드: "
        f"{unchecked}/{len(boards)} ({unchecked / len(boards):.1%})**")
    for src in sorted({r.get("source") for r in roles.values()} - {"fixed"}):
        k = sum(any(roles.get(it, {}).get("source") == src and not roles.get(it, {}).get("checked")
                    and roles[it]["role"] == "offense"
                    for u in b["units"] if u["slot"] == b["cls"]["carry_slot"] for it in u["items"]) for b in boards)
        out(f"  - 그중 source={src}: {k} ({k / len(boards):.1%})")
    out(f"- 캐리 동률 보드: {tied} ({tied / len(boards):.1%}); 반대 동률 규칙이면 라벨이 바뀌는 보드: "
        f"{changed} ({changed / len(boards):.1%}), 덱 수 (a) {len({b['cls']['label'] for b in boards})} vs "
        f"(b) {len({b['cls_b']['label'] for b in boards})}")
    out()
    high_by = defaultdict(list)
    for b in boards:
        if b["cls"]["confidence"] == "high":
            high_by[b["cls"]["label"]].append(b["placement"])
    hrows = []
    for r in rows:
        if r["label"] == UNKNOWN or r["games"] < MIN_GAMES:
            continue
        hp = high_by.get(r["label"], [])
        if not hp:
            hrows.append((r["label"], r["games"], f"{r['avg']:.2f}", 0, "-", "-", "high 없음"))
            continue
        d = mean(hp) - r["avg"]
        hrows.append((r["label"], r["games"], f"{r['avg']:.2f}", len(hp), f"{mean(hp):.2f}",
                      f"{d:+.2f}", "⚠ 0.2+" if abs(d) >= 0.2 else ""))
    out("**전체 vs high-only 평균 등수 (30판+ 덱)**")
    out.table(["라벨", "전체 판수", "전체 평균", "high 판수", "high 평균", "차이", "경고"], hrows)

    # ---- 3. MetaTFT 비교
    out("## 3. MetaTFT 비교 (18.7, 최근 3일, 마스터+)")
    decks = parse_metatft(METATFT, ko2ids, trait_ko2id)
    fail_units = sorted({c for d in decks for c in d["carries"] if c not in ko2ids})
    fail_traits = sorted({d["trait_ko"] for d in decks if not d["trait_id"]})
    out(f"- 유닛명 매핑 실패: {', '.join(fail_units) or '없음'}")
    out(f"- 특성명 매핑 실패: {', '.join(fail_traits) or '없음'}")
    out("- 대표 캐리 = MetaTFT 캐리 칸의 첫 번째 유닛. 같은 캐리 덱이 여럿이면 선택률 가중평균.")
    out()
    mt = defaultdict(list)
    for d in decks:
        mt[d["primary"]].append(d)
    ours_by_carry = defaultdict(list)
    for b in boards:
        if b["cls"]["carry"]:
            ours_by_carry[b["cls"]["carry"]].append(b)

    matched, cmp_rows, big_diff = [], [], []
    for carry, ds in sorted(mt.items(), key=lambda kv: min(d["avg"] for d in kv[1])):
        w = sum(d["pick"] for d in ds)
        mavg = sum(d["avg"] * d["pick"] for d in ds) / w
        ids = ds[0]["carry_ids"]
        bs = [b for i in ids for b in ours_by_carry.get(i, [])]
        mtier = tier_of(mavg)
        note = f"{len(ds)}개 덱 가중" if len(ds) > 1 else ds[0]["tier"]
        if not bs:
            cmp_rows.append((carry, f"{mtier} / {mavg:.2f} ({note})", "-", "-", 0))
            continue
        oavg = mean([b["placement"] for b in bs])
        otier = tier_of(oavg, len(bs))
        diff = oavg - mavg
        cmp_rows.append((carry, f"{mtier} / {mavg:.2f} ({note})", f"{otier} / {oavg:.2f}", f"{diff:+.2f}", len(bs)))
        if len(bs) >= MIN_GAMES:
            matched.append((carry, mavg, oavg))
            if abs(diff) >= 0.3:
                big_diff.append((carry, f"{mavg:.2f}", f"{oavg:.2f}", f"{diff:+.2f}", len(bs)))
    out("### a) 매칭 표")
    out.table(["캐리", "MetaTFT 티어/평균", "우리 티어/평균", "차이(우리−Meta)", "우리 판수"], cmp_rows)
    out("### b) 스피어만 순위상관 (우리 30판+ 로 매칭된 캐리만)")
    if len(matched) >= 3:
        rho = spearman([m[1] for m in matched], [m[2] for m in matched])
        out(f"ρ = {rho:.3f} (n = {len(matched)})")
    else:
        out(f"매칭 {len(matched)}개 — 계산 불가")
    out()
    out("### c) 차이 0.3 이상 (우리 30판+)")
    out.table(["캐리", "MetaTFT", "우리", "차이", "우리 판수"], big_diff) if big_diff else out("(없음)\n")
    out("### d) 한쪽에만 있는 덱")
    mt_ids = {i for ds in mt.values() for i in ds[0]["carry_ids"]}
    mt_only = [c for c, ds in mt.items()
               if sum(len(ours_by_carry.get(i, [])) for i in ds[0]["carry_ids"]) < MIN_GAMES]
    out(f"- MetaTFT에만 (우리 판수 30 미만): " + ", ".join(
        f"{c}({sum(len(ours_by_carry.get(i, [])) for i in mt[c][0]['carry_ids'])})" for c in mt_only))
    ours_only = [r for r in rows if r["label"] != UNKNOWN and r["games"] >= MIN_GAMES and r["carry"] not in mt_ids]
    out(f"- 우리에게만 (30판+): " + (", ".join(f"{r['label']}({r['games']})" for r in ours_only) or "없음"))
    small_only = [r for r in rows if r["label"] != UNKNOWN and r["games"] < MIN_GAMES and r["carry"] not in mt_ids]
    out(f"- 우리에게만 (관찰 중, {len(small_only)}개): " +
        ", ".join(f"{r['label']}({r['games']})" for r in small_only[:25]) + (" …" if len(small_only) > 25 else ""))
    out()

    # ---- 분리 검증
    out("### 분리 검증: MetaTFT식 특성 기준으로 우리 보드 다시 나누기")
    out("각 보드를 해당 MetaTFT 덱 특성이 활성(tier_current>0)이고 보조 캐리(예: 렝가, 이즈리얼)가 보드에 있는 덱 중 "
        "보조 캐리 수 → 특성 단계 → 유닛 수 순으로 가장 높은 것에 배정. 해당 없으면 '기타'.")
    out()
    split_rows = []
    for carry in ("모르가나", "아리", "드레이븐", "어미 부리", "세트", "베이가", "카직스", "마스터 이"):
        ds = mt.get(carry)
        if not ds or len(ds) < 2:
            continue
        bs = [b for i in ds[0]["carry_ids"] for b in ours_by_carry.get(i, [])]
        groups = defaultdict(list)
        for b in bs:
            tr = {t["name"]: t for t in b["traits"] if t["tier_current"] and t["num_units"]}
            on_board = {x["id"] for x in b["units"]}
            best = None
            for d in ds:
                t = tr.get(d["trait_id"])
                extra = [set(ko2ids.get(c, [])) for c in d["carries"][1:]]
                if not t or not all(e & on_board for e in extra):
                    continue  # 특성 비활성이거나 보조 캐리(예: 렝가)가 보드에 없음
                key = (len(extra), t["tier_current"], t["num_units"])
                if best is None or key > best[0]:
                    best = (key, d["deck"])
            groups[best[1] if best else "기타"].append(b["placement"])
        for d in sorted(ds, key=lambda d: d["avg"]):
            pl = groups.get(d["deck"], [])
            split_rows.append((carry, d["deck"], f"{d['avg']:.2f}", f"{d['pick']:.2f}", len(pl),
                               f"{mean(pl):.2f}" if pl else "-"))
        if groups.get("기타"):
            split_rows.append((carry, "기타(해당 특성 비활성)", "-", "-", len(groups["기타"]),
                               f"{mean(groups['기타']):.2f}"))
    out.table(["캐리", "MetaTFT 덱", "Meta 평균", "Meta 선택률", "우리 판수", "우리 평균"], split_rows)

    if args.baseline_roles:
        with open(args.baseline_roles, encoding="utf-8") as f:
            base = json.load(f)
        out("## 유물 민감도: (A) 기준 역할표 vs 현재 (B)")
        for b in boards:
            b["cls_A"] = classify_board(b, base, names)
        ch = [b for b in boards if b["cls_A"]["label"] != b["cls"]["label"]]
        out(f"- 라벨이 바뀐 보드: {len(ch)}/{len(boards)} ({len(ch) / len(boards):.1%})")
        art_only = sum(any("Artifact_" in it for u in b["units"] for it in u["items"]) for b in ch)
        out(f"  - 그중 보드에 유물이 있는 보드: {art_only} / 없는 보드(유물 외 auto 규칙 변경 효과): {len(ch) - art_only}")
        tA = {r["label"]: r for r in deck_table([dict(b, cls=b["cls_A"]) for b in boards], n_matches)}
        tB = {r["label"]: r for r in rows}
        diff = []
        for lab in sorted(set(tA) | set(tB)):
            a, bb = tA.get(lab), tB.get(lab)
            ta = a["tier"] if a else "없음"
            tb = bb["tier"] if bb else "없음"
            if ta != tb and lab != UNKNOWN and not (ta in ("관찰 중", "없음") and tb in ("관찰 중", "없음")):
                diff.append((lab, ta, f"{a['avg']:.2f} ({a['games']})" if a else "-",
                             tb, f"{bb['avg']:.2f} ({bb['games']})" if bb else "-"))
        out(f"- 티어가 바뀐 덱: {len(diff)}개")
        out.table(["라벨", "(A) 티어", "(A) 평균 (판수)", "(B) 티어", "(B) 평균 (판수)"], diff)
        flows = defaultdict(int)
        for b in ch:
            flows[(b["cls_A"]["label"], b["cls"]["label"])] += 1
        out("라벨 이동 상위 15 ((A) → (B))")
        out.table(["(A) 라벨", "(B) 라벨", "보드"],
                  [(a, b2, n) for (a, b2), n in sorted(flows.items(), key=lambda x: -x[1])[:15]])

    with open(args.report, "w", encoding="utf-8") as f:
        f.write("\n".join(out.lines) + "\n")
    print(f"→ {args.report}")


if __name__ == "__main__":
    main()
