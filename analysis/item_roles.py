"""아이템 역할표(item_roles.json) 생성 + 교차검증 리포트.

실행: python3 -m analysis.item_roles --db tft.db --set 18
결과: analysis/item_roles.json, analysis/item_roles_review.md

규칙
- 확정값(FIXED): source=fixed, checked=true. 실제 ID(DA_ 접두사 등)에 매칭.
- 이름에 Emblem → emblem (source=fixed).
- 유물(Artifact): 사용자가 효과 기반으로 판단한 표(ARTIFACTS) → source=researched, checked=false.
  표에 없는 유물은 unknown.
- 나머지 auto(checked=false), 지표 우선:
  1) 탱커지표/딜러지표 중 한쪽이 15% 이상이고 다른 쪽의 2배 이상 → 그 역할 (source=auto-data)
  2) 애매하면: 찬란한 아이템은 원본 역할 상속, 아니면 조합 재료 스탯
     (공격 재료 수 > 방어 재료 수 → offense, 반대 → defense) (source=auto-recipe)
  3) 둘 다 애매하면 utility (source=auto-recipe)
  Community Dragon set 18 아이템은 desc(효과 설명)가 비어 있어 효과 텍스트는 쓰지 않음.
- 기존 json 에서 checked=true 인 항목은 덮어쓰지 않음(사용자 검토 보존).
"""
import argparse
import json
import os
import re
from collections import defaultdict

from collector import db

HERE = os.path.dirname(__file__)
def roles_file(set_number):
    return os.path.join(HERE, f"item_roles_{int(set_number)}.json")


def review_file(set_number):
    return os.path.join(HERE, f"item_roles_review_{int(set_number)}.md")


def load_roles(set_number):
    with open(roles_file(set_number), encoding="utf-8") as f:
        return json.load(f)


ROLES_FILE = roles_file(18)  # 하위 호환
CDRAGON = os.path.join(HERE, "..", "data", "cdragon", "ko_kr.json")

FIXED = {
    "offense": "InfinityEdge GuinsoosRageblade JeweledGauntlet RabadonsDeathcap GiantSlayer LastWhisper "
               "HextechGunblade NashorsTooth BlueBuff SpearOfShojin ArchangelsStaff RunaansHurricane "
               "Bloodthirster HandOfJustice EdgeOfNight Quicksilver Deathblade StatikkShiv Guardbreaker "
               "KrakensFury".split(),
    "defense": "WarmogsArmor GargoyleStoneplate BrambleVest DragonsClaw SunfireCape Redemption "
               "ProtectorsVow SteadfastHeart Evenshroud".split(),
    "utility": "ThiefsGloves TitansResolve SteraksGage AdaptiveHelm Crownguard Morellonomicon RedBuff "
               "ZekesHerald ChaliceOfPower LocketOfTheIronSolari ZzRotPortal VirtueOfTheMartyr".split(),
}
ARTIFACTS = {  # 효과 기반 개별 판단 + 지표 검토 반영 (2026-12-02)
    "offense": "BlightingJewel Dawncore Fishbones Flickerblade GamblersBlade GoldCollector HellfireHatchet "
               "InfinityForce LichBane LudensTempest Manazane RapidFirecannon StatikkShiv "
               "TalismanOfAscension TitanicHydra WitsEnd "
               "EternalPact SilvermereDawn Mittens SeekersArmguard ZhonyasParadox".split(),
    "defense": "AegisOfDawn AegisOfDusk LightshieldCrest MogulsMail TheIndomitable VoidGauntlet "
               "ForbiddenIdol Hullcrusher HorizonFocus".split(),
    "utility": "LesserMirroredPersona".split(),
}
# 사용자 확정 (2026-12-02): 재료 아이템 전부·전략가의 왕관은 utility
USER_UTILITY = ("_Component_", "DA_TacticiansCrown")

OFF_COMP = {"BFSword", "RecurveBow", "NeedlesslyLargeRod", "SparringGloves"}
DEF_COMP = {"ChainVest", "NegatronCloak", "GiantsBelt"}
TANK_REF = {"DA_WarmogsArmor", "DA_GargoyleStoneplate"}
DPS_REF = {"DA_InfinityEdge", "DA_JeweledGauntlet", "DA_GuinsoosRageblade"}
KO = {"offense": "공격", "defense": "방어", "utility": "유틸", "emblem": "상징", "unknown": "미상"}


def base_key(item_id):
    """DA_18_Foo / DA_FooRadiant / DA_Foo_Radiant → Foo (확정 목록 매칭용)."""
    k = re.sub(r"^(DA|TFT\d*)_(\d+_)?(Item_)?", "", item_id)
    return re.sub(r"_?Radiant$", "", k)


def is_radiant(item_id):
    return bool(re.search(r"_?Radiant$", item_id))


def load_cdragon(path=CDRAGON):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def recipe_role(comp):
    names = [c.replace("DA_Component_", "").replace("TFT_Item_", "") for c in comp]
    o = sum(n in OFF_COMP for n in names)
    d = sum(n in DEF_COMP for n in names)
    desc = "+".join(names)
    if o > d:
        return "offense", f"재료 {desc}: 공격 스탯 우세"
    if d > o:
        return "defense", f"재료 {desc}: 방어 스탯 우세"
    return "utility", f"재료 {desc}: 공격/방어 혼합"


def is_artifact(item_id):
    return "Artifact_" in item_id


def artifact_key(item_id):
    return item_id.split("Artifact_")[-1]


def match_artifact(item_id, lookup):
    """표 이름 → 실제 ID. 대소문자 무시, 접두어 허용(Flickerblade → NavoriFlickerblade)."""
    k = artifact_key(item_id).lower()
    for name in lookup:
        if k == name.lower() or k.endswith(name.lower()):
            return name
    return None


def auto_role(item_id, cd_items, resolved, metrics):
    """지표 우선 → (찬란한 상속 | 조합 재료) → utility. (role, source, reason)."""
    info = cd_items.get(item_id) or {}
    name = info.get("name") or item_id
    cnt, tank, dps = metrics.get(item_id, (0, 0.0, 0.0))
    mrole = metric_role(tank, dps)
    if mrole != "utility":
        return mrole, "auto-data", f"{name}: 지표 탱커 {tank:.0%} / 딜러 {dps:.0%} (보유 {cnt})"
    if is_radiant(item_id):
        bk = base_key(item_id)
        for k, v in resolved.items():
            if not is_radiant(k) and base_key(k) == bk:
                return v["role"], "auto-recipe", f"{name}: 지표 애매 → 원본 {k} 역할 상속"
    comp = info.get("composition") or []
    if len(comp) == 2:
        role, why = recipe_role(comp)
        return role, "auto-recipe", f"{name}: 지표 애매 → {why}"
    return "utility", "auto-recipe", f"{name}: 지표·조합 모두 애매 (탱커 {tank:.0%} / 딜러 {dps:.0%})"


def build_roles(item_ids, cd_items, existing=None, metrics=None):
    """반환: roles, 확정 목록 중 데이터에 없는 것, 유물 표 중 데이터에 없는 것, 표에 없는 유물."""
    existing = existing or {}
    metrics = metrics or {}
    roles = {}
    fixed_lookup = {k: r for r, ks in FIXED.items() for k in ks}
    art_lookup = {k: r for r, ks in ARTIFACTS.items() for k in ks}
    hit, art_hit, art_missing = set(), set(), []
    ordered = sorted(item_ids, key=lambda i: (is_radiant(i), i))  # Radiant 는 원본 다음에
    for it in ordered:
        name = (cd_items.get(it) or {}).get("name") or it
        if "Emblem" in it:
            roles[it] = {"role": "emblem", "source": "fixed", "checked": True, "reason": f"{name}: 이름에 Emblem"}
        elif any(k in it for k in USER_UTILITY):
            roles[it] = {"role": "utility", "source": "user", "checked": True,
                         "reason": f"{name}: 사용자 확정 (재료/전략가의 왕관 → utility)"}
        elif is_artifact(it):
            m = match_artifact(it, art_lookup)
            if m:
                art_hit.add(m)
                roles[it] = {"role": art_lookup[m], "source": "researched", "checked": False,
                             "reason": f"{name}: 효과 기반 개별 판단 ({m})"}
            else:
                art_missing.append(it)
                roles[it] = {"role": "unknown", "source": "researched", "checked": False,
                             "reason": f"{name}: 유물 표에 없음"}
        elif not is_radiant(it) and base_key(it) in fixed_lookup:
            hit.add(base_key(it))
            roles[it] = {"role": fixed_lookup[base_key(it)], "source": "fixed", "checked": True,
                         "reason": f"{name}: 확정값"}
        else:
            role, source, reason = auto_role(it, cd_items, roles, metrics)
            roles[it] = {"role": role, "source": source, "checked": False, "reason": reason}
        prev = existing.get(it)
        if prev and prev.get("checked") and prev.get("source") not in ("fixed", "user"):
            roles[it] = prev  # 사용자가 체크한 항목은 보존
    return (roles, sorted(k for k in fixed_lookup if k not in hit),
            sorted(k for k in art_lookup if k not in art_hit), art_missing)


def cross_metrics(conn, setf):
    """아이템별: 같은 유닛이 탱커 기준템 / 딜러 기준템도 든 비율."""
    rows = conn.execute(f"""
        SELECT ui.match_id, ui.puuid, ui.slot, ui.item FROM unit_items ui
        JOIN matches m USING(match_id) WHERE {setf}""").fetchall()
    per_unit = defaultdict(list)
    for mid, p, s, it in rows:
        per_unit[(mid, p, s)].append(it)
    n = defaultdict(int)
    tank = defaultdict(int)
    dps = defaultdict(int)
    for items in per_unit.values():
        for it in set(items):
            others = list(items)
            others.remove(it)
            n[it] += 1
            tank[it] += any(o in TANK_REF for o in others)
            dps[it] += any(o in DPS_REF for o in others)
    return {it: (n[it], tank[it] / n[it], dps[it] / n[it]) for it in n}


def metric_role(tank, dps, floor=0.15):
    if dps >= floor and dps >= 2 * tank:
        return "offense"
    if tank >= floor and tank >= 2 * dps:
        return "defense"
    return "utility"


def flag(role, mrole):
    if role in ("emblem",):
        return ""
    if role == "unknown":
        return "unknown"
    if {role, mrole} == {"offense", "defense"}:
        return "conflict"
    if role != mrole:
        return "약한 불일치"
    return ""


def write_review(roles, metrics, cd_items, unmatched, art_unmatched, art_missing, path):
    rows = []
    for it, r in roles.items():
        cnt, t, d = metrics.get(it, (0, 0.0, 0.0))
        mrole = metric_role(t, d)
        rows.append((flag(r["role"], mrole), cnt, it, r, t, d, mrole))
    order = {"conflict": 0, "unknown": 1, "약한 불일치": 2, "": 3}
    rows.sort(key=lambda x: (order[x[0]], -x[1]))
    arts = sorted((x for x in rows if is_artifact(x[2])), key=lambda x: -x[1])
    art_conf = [x for x in arts if x[3]["role"] != x[6]]
    L = ["# 아이템 역할 검토", "",
         "- 교차검증: 탱커지표 = 같은 유닛이 워모그/가고일도 든 비율, 딜러지표 = 무한의 대검/보석 건틀릿/구인수도 든 비율",
         "- 지표 역할: 한쪽 지표 ≥15% 이고 다른 쪽의 2배 이상 → 공격/방어, 그 외 → 유틸(애매)",
         "- 유물: source=researched (효과 기반 개별 판단 표). 그 외 auto: 지표 우선(auto-data), "
         "애매하면 찬란한 상속·조합 재료(auto-recipe), 둘 다 애매하면 utility",
         "- conflict = 공격↔방어 정반대. 약한 불일치 = 한쪽이 유틸",
         "- Community Dragon set 18 아이템은 효과 설명(desc)이 비어 있음", ""]
    L += ["확정 목록 중 이번 데이터에 없는 ID: " + (", ".join(unmatched) or "없음"),
          "유물 표 중 데이터에서 못 찾은 이름: " + (", ".join(art_unmatched) or "없음"),
          "표에 없는데 데이터에 있는 유물: " + (", ".join(art_missing) or "없음"), ""]
    L += ["## 유물 표 vs 교차검증 지표 역할이 다른 유물", "",
          "| 아이템 | 이름 | 보유 유닛 | 표 역할 | 지표 역할 | 탱커지표 | 딜러지표 |", "|---|---|---|---|---|---|---|"]
    for f, cnt, it, r, t, d, mrole in art_conf:
        L.append(f"| {it} | {(cd_items.get(it) or {}).get('name', '')} | {cnt} | {KO[r['role']]} | "
                 f"{KO[mrole]} | {t:.0%} | {d:.0%} |")
    L += ["", "## 유물 전체", "",
          "| 아이템 | 이름 | 보유 유닛 | 역할(표) | 지표 제안 | 탱커지표 | 딜러지표 | 일치 |", "|---|---|---|---|---|---|---|---|"]
    for f, cnt, it, r, t, d, mrole in arts:
        L.append(f"| {it} | {(cd_items.get(it) or {}).get('name', '')} | {cnt} | {KO[r['role']]} | {KO[mrole]} | "
                 f"{t:.0%} | {d:.0%} | {'O' if r['role'] == mrole else 'X'} |")
    L += ["", "## 전체 아이템", "",
          "| 플래그 | 아이템 | 이름 | 보유 유닛 | 역할 | source | checked | 탱커지표 | 딜러지표 | 지표 역할 | 근거 |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for f, cnt, it, r, t, d, mrole in rows:
        name = (cd_items.get(it) or {}).get("name", "")
        L.append(f"| {f or '-'} | {it} | {name} | {cnt} | {KO[r['role']]} | {r['source']} | "
                 f"{'O' if r['checked'] else 'X'} | {t:.0%} | {d:.0%} | {KO[mrole]} | {r['reason']} |")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return rows, arts, art_conf


def set_items_from_cdragon(cd, set_number):
    """CDragon setData 의 해당 세트 아이템 apiName 목록 (없으면 빈 목록)."""
    out = set()
    for sd in cd.get("setData") or []:
        if str(sd.get("number")) == str(set_number):
            out.update(i if isinstance(i, str) else i.get("apiName") for i in sd.get("items") or [])
    return sorted(x for x in out if x)


def build_inherited(prev_roles, prev_set, item_ids, cd_items, metrics, n_matches, min_matches):
    """새 세트 역할표: 이전 세트 fixed/checked 승계 + 새 아이템은 데이터 min_matches 판 이상일 때 auto-data.
    반환: roles, new_items(이번에 새로 판정/대기한 ID 목록)."""
    roles = {}
    for it, r in prev_roles.items():
        if r.get("checked") or r.get("source") == "fixed":
            roles[it] = dict(r, inherited_from=prev_set)
    prev_by_base = {base_key(k): v for k, v in roles.items() if not is_artifact(k) and "Emblem" not in k}
    new_items = []
    for it in sorted(item_ids, key=lambda i: (is_radiant(i), i)):
        if it in roles:
            continue
        name = (cd_items.get(it) or {}).get("name") or it
        if "Emblem" in it:
            roles[it] = {"role": "emblem", "source": "fixed", "checked": True, "reason": f"{name}: 이름에 Emblem"}
            continue
        if any(k in it for k in USER_UTILITY):
            roles[it] = {"role": "utility", "source": "user", "checked": True,
                         "reason": f"{name}: 사용자 확정 (재료/전략가의 왕관 → utility)"}
            continue
        prev = prev_by_base.get(base_key(it))
        if prev and not is_artifact(it):
            roles[it] = dict(prev, inherited_from=prev_set, reason=f"{name}: set {prev_set} 같은 아이템 승계")
            continue
        new_items.append(it)
        if n_matches >= min_matches:
            role, source, reason = auto_role(it, cd_items, roles, metrics)
            roles[it] = {"role": role, "source": source, "checked": False, "new": True, "reason": reason}
        else:
            roles[it] = {"role": "unknown", "source": "pending", "checked": False, "new": True,
                         "reason": f"{name}: 데이터 {n_matches}판 < {min_matches}판, 판정 대기"}
    return roles, new_items


def write_new_artifacts(path, set_number, artifacts, cd_items, roles):
    L = [f"# set {set_number} 새 유물 목록 (효과 기반 검토용)", "",
         "영문명은 apiName 기준(CDragon en_us 미사용). 역할은 현재 자동 판정값.", "",
         "| apiName | 한국어 | 영문(apiName) | 현재 역할 | source |", "|---|---|---|---|---|"]
    for it in artifacts:
        r = roles.get(it, {})
        L.append(f"| {it} | {(cd_items.get(it) or {}).get('name', '')} | {artifact_key(it)} | "
                 f"{KO.get(r.get('role', 'unknown'), '미상')} | {r.get('source', '-')} |")
    if not artifacts:
        L.append("| (아직 없음 — set 데이터/경기 없음) | | | | |")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tft.db")
    ap.add_argument("--set", type=int, default=18)
    ap.add_argument("--inherit-from", type=int, default=None,
                    help="새 세트: 이전 세트 역할표에서 fixed/checked 승계 (예: --set 19 --inherit-from 18)")
    ap.add_argument("--confirm", nargs="*", default=[],
                    help="이 source 들의 현재 역할을 checked=true 로 확정 (예: auto-data researched)")
    args = ap.parse_args(argv)
    if args.inherit_from:
        return main_inherit(args)
    return main_build(args)


def main_inherit(args):
    from analysis.config import CFG
    conn = db.connect(args.db)
    setf = f"m.set_number = {int(args.set)} AND m.queue_id = 1100"
    n_matches = conn.execute(f"SELECT COUNT(*) FROM matches m WHERE {setf}").fetchone()[0]
    cd = load_cdragon()
    cd_items = {i["apiName"]: i for i in cd["items"]}
    item_ids = {r[0] for r in conn.execute(
        f"SELECT DISTINCT ui.item FROM unit_items ui JOIN matches m USING(match_id) WHERE {setf}")}
    cd_set_items = set_items_from_cdragon(cd, args.set)
    prev = load_roles(args.inherit_from)
    existing = {}
    if os.path.exists(roles_file(args.set)):
        existing = load_roles(args.set)
    metrics = cross_metrics(conn, setf) if item_ids else {}
    roles, new_items = build_inherited(prev, args.inherit_from, item_ids | set(cd_set_items), cd_items, metrics,
                                       n_matches, CFG["artifact_auto_min_matches"])
    for it, r in existing.items():  # 사용자가 이미 체크한 항목 보존
        if r.get("checked") and r.get("source") not in ("fixed", "user"):
            roles[it] = r
    with open(roles_file(args.set), "w", encoding="utf-8") as f:
        json.dump(dict(sorted(roles.items())), f, ensure_ascii=False, indent=1)
    write_review(roles, metrics, cd_items, [], [], [], review_file(args.set))
    new_art = sorted(it for it in new_items if is_artifact(it))
    art_path = os.path.join(HERE, f"new_artifacts_{args.set}.md")
    write_new_artifacts(art_path, args.set, new_art, cd_items, roles)
    inh = sum("inherited_from" in r for r in roles.values())
    print(f"set {args.set}: 경기 {n_matches}판, DB 아이템 {len(item_ids)}종, CDragon set 아이템 {len(cd_set_items)}종")
    print(f"  승계 {inh}종 (set {args.inherit_from}), 새 아이템 {len(new_items)}종 (유물 {len(new_art)}) "
          f"→ {roles_file(args.set)}")
    print(f"  새 유물 목록 → {art_path}")
    return roles


def main_build(args):
    conn = db.connect(args.db)
    setf = f"m.set_number = {int(args.set)} AND m.queue_id = 1100"
    cd = load_cdragon()
    cd_items = {i["apiName"]: i for i in cd["items"]}
    item_ids = [r[0] for r in conn.execute(
        f"SELECT DISTINCT ui.item FROM unit_items ui JOIN matches m USING(match_id) WHERE {setf}")]
    existing = {}
    ROLES_FILE, REVIEW = roles_file(args.set), review_file(args.set)
    if os.path.exists(ROLES_FILE):
        with open(ROLES_FILE, encoding="utf-8") as f:
            existing = json.load(f)
    metrics = cross_metrics(conn, setf)
    roles, unmatched, art_unmatched, art_missing = build_roles(item_ids, cd_items, existing, metrics)
    for r in roles.values():
        if r["source"] in args.confirm:
            r["checked"] = True
    with open(ROLES_FILE, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(roles.items())), f, ensure_ascii=False, indent=1)
    rows, arts, art_conf = write_review(roles, metrics, cd_items, unmatched, art_unmatched, art_missing, REVIEW)
    cnt = defaultdict(int)
    for r in roles.values():
        cnt[(r["source"], r["role"])] += 1
    print(f"아이템 {len(roles)}종 → {ROLES_FILE}")
    print("  " + ", ".join(f"{s}/{r}={c}" for (s, r), c in sorted(cnt.items())))
    print(f"  확정 목록 중 데이터에 없음: {', '.join(unmatched) or '없음'}")
    print(f"  유물 표 중 못 찾음: {', '.join(art_unmatched) or '없음'} / 표에 없는 유물: {', '.join(art_missing) or '없음'}")
    print(f"  유물 표 vs 지표 역할 다름: {len(art_conf)}종 → {REVIEW}")
    return roles


if __name__ == "__main__":
    main()
