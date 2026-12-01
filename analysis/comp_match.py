"""MetaTFT 비교 v2: 유닛 구성 매칭.

metatft_18_7_master.csv 의 units 열(한국어 유닛명, '|' 구분)과 우리 보드의 유닛 집합을
가중 Jaccard 로 비교해 가장 겹치는 MetaTFT 덱에 배정한다.
  가중치 = 유닛 코스트 (고코스트 핵심 유닛이 덱 정체성을 더 많이 결정)
  J = Σ_{공통 유닛} w / Σ_{합집합 유닛} w,  J < 0.5 이면 미배정
"""
from collections import defaultdict

MIN_JACCARD = 0.5
# Community Dragon ko_kr 에 없는 MetaTFT 표기 → 추정 ID (가정, 리포트에 표시)
ALIASES = {"감시자": ["DA_Sentinel18"]}  # CDragon 이름은 '파수꾼'(Sentinel, 4코)
UNASSIGNED = "(미배정)"


def weighted_jaccard(a, b, weight):
    union = a | b
    if not union:
        return 0.0
    return sum(weight(u) for u in a & b) / sum(weight(u) for u in union)


def deck_unit_sets(decks, ko2ids, aliases=None):
    """decks: parse_metatft 결과(units_ko 포함). 반환 {deck: set(character_id)}, 매핑 실패 이름 목록."""
    sets, fails = {}, set()
    for d in decks:
        ids = set()
        for name in d.get("units_ko") or []:
            cands = ko2ids.get(name) or (aliases or {}).get(name)
            if not ko2ids.get(name):
                fails.add(name)
            if not cands:
                continue
            da = [c for c in cands if c.startswith("DA_")]  # TFT_Krug 같은 PvE 몬스터 ID 제외
            ids.update(da or cands)
        sets[d["deck"]] = ids
    return sets, sorted(fails)


def assign(board, deck_sets, cost_of, min_j=MIN_JACCARD, deck_meta=None):
    """(deck, J). 미배정이면 (UNASSIGNED, 최고 J).
    deck_meta: {deck: (trait_id, carry_ids)} — J가 같은 덱(유닛 목록이 같은 덱)끼리는
    ① 덱 특성 활성 단계(tier_current, num_units) ② 보드 캐리(board["carry"])가 덱 대표 캐리인지 로 고름.
    """
    units = {u["id"] for u in board["units"]}

    def w(cid):
        return cost_of.get(cid, 1)

    scored = [(weighted_jaccard(units, ds, w), deck) for deck, ds in deck_sets.items()]
    best_j = max((j for j, _ in scored), default=0.0)
    if best_j < min_j or best_j == 0:
        return UNASSIGNED, best_j
    tied = [d for j, d in scored if abs(j - best_j) < 1e-9]
    if len(tied) > 1 and deck_meta:
        traits = {t["name"]: t for t in board.get("traits", []) if t.get("tier_current") and t.get("num_units")}

        def key(d):
            tid, carry_ids = deck_meta.get(d, (None, ()))
            t = traits.get(tid)
            return ((t["tier_current"], t["num_units"]) if t else (0, 0), board.get("carry") in carry_ids)

        tied.sort(key=key, reverse=True)  # 안정 정렬: 완전 동률이면 csv 순서
    return tied[0], best_j


def per_deck(boards, key="mt_deck"):
    by = defaultdict(list)
    for b in boards:
        by[b[key]].append(b["placement"])
    return by
