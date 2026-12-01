"""D″ 덱 분류 규칙.

1) 메인 캐리 = offense 아이템 수가 가장 많은 유닛.
   동률 → tie="low"(확정, config.json): 코스트 낮은 쪽 / tie="high": 코스트 높은 쪽(비교용).
   그래도 같으면 성급 높은 쪽 → slot 앞쪽.
2) 라벨: 캐리 코스트 ≤ 3 → "{캐리} 리롤", ≥ 4 → "{캐리}".
3) offense 0개 보드만 UNKNOWN.
4) 신뢰도 high = 캐리 offense 3개 & 동률 없음, 그 외 low.
5) 특성·성급·레벨·히든특성은 라벨에 쓰지 않음.
"""
from analysis.config import CFG

UNKNOWN = "UNKNOWN"


def offense_items(unit, roles):
    return [it for it in unit["items"] if (roles.get(it) or {}).get("role") == "offense"]


def classify_board(board, roles, names=None, tie=None):
    """board: {"level", "units": [{"id", "cost", "star", "slot", "items": [item ids]}]}
    roles: item_roles.json dict. names: character_id → 표시 이름(없으면 id).
    """
    names = names or {}
    tie = tie or CFG["tie_rule"]
    scored = [(len(offense_items(u, roles)), u) for u in board["units"]]
    top = max((n for n, _ in scored), default=0)
    if top == 0:
        return {"label": UNKNOWN, "carry": None, "carry_slot": None, "carry_cost": None, "confidence": "low",
                "tied": False, "is_reroll_estimated": False, "sub_carry": None, "unchecked_used": False}
    cands = [u for n, u in scored if n == top]
    sign = -1 if tie == "high" else 1
    cands.sort(key=lambda u: (sign * u["cost"], -u["star"], u["slot"]))
    carry = cands[0]
    rest = sorted(((n, u) for n, u in scored if u is not carry and n > 0),
                  key=lambda x: (-x[0], sign * x[1]["cost"], -x[1]["star"], x[1]["slot"]))
    name = names.get(carry["id"], carry["id"])
    tied = len(cands) > 1
    return {
        "label": f"{name} 리롤" if carry["cost"] <= 3 else name,
        "carry": carry["id"],
        "carry_slot": carry["slot"],
        "carry_cost": carry["cost"],
        "confidence": "high" if top == 3 and not tied else "low",
        "tied": tied,
        "is_reroll_estimated": carry["cost"] <= 3 and carry["star"] == 3 and board.get("level", 99) <= 8,
        "sub_carry": rest[0][1]["id"] if rest else None,
        "unchecked_used": any(not (roles.get(it) or {}).get("checked", False)
                              for it in offense_items(carry, roles)),
    }


def load_boards(conn, where, params=()):
    """matches m 에 대한 where 조건으로 보드 목록 (아이템 ID 목록 포함)."""
    boards = {}
    for mid, puuid, place, level in conn.execute(f"""
            SELECT p.match_id, p.puuid, p.placement, p.level FROM participants p
            JOIN matches m USING(match_id) WHERE {where}""", params):
        boards[(mid, puuid)] = {"match_id": mid, "puuid": puuid, "placement": place, "level": level,
                                "units": {}, "traits": []}
    for mid, puuid, slot, cid, star, cost in conn.execute(f"""
            SELECT u.match_id, u.puuid, u.slot, u.character_id, u.star, u.cost FROM units u
            JOIN matches m USING(match_id) WHERE {where}""", params):
        boards[(mid, puuid)]["units"][slot] = {"id": cid, "star": star, "cost": cost, "slot": slot, "items": []}
    for mid, puuid, slot, item in conn.execute(f"""
            SELECT ui.match_id, ui.puuid, ui.slot, ui.item FROM unit_items ui
            JOIN matches m USING(match_id) WHERE {where} ORDER BY ui.rowid""", params):
        boards[(mid, puuid)]["units"][slot]["items"].append(item)
    for mid, puuid, name, nu, tc, style in conn.execute(f"""
            SELECT t.match_id, t.puuid, t.name, t.num_units, t.tier_current, t.style FROM traits t
            JOIN matches m USING(match_id) WHERE {where}""", params):
        boards[(mid, puuid)]["traits"].append({"name": name, "num_units": nu, "tier_current": tc, "style": style})
    out = []
    for b in boards.values():
        b["units"] = [b["units"][k] for k in sorted(b["units"])]
        out.append(b)
    return out


def tied_units(board, roles):
    """offense 아이템 수가 최대인 유닛들 (동률 후보)."""
    scored = [(len(offense_items(u, roles)), u) for u in board["units"]]
    top = max((n for n, _ in scored), default=0)
    return [u for n, u in scored if n == top] if top else []


def is_five_cost_funnel(board, roles, cls):
    """'5코 몰아주기 변형': 동률 후보에 5코가 있고 캐리로는 더 낮은 코스트가 뽑혔으며 동률 offense ≥ 2."""
    if not cls.get("tied") or cls.get("carry_cost") is None or cls["carry_cost"] >= 5:
        return False
    cands = tied_units(board, roles)
    return bool(cands) and len(offense_items(cands[0], roles)) >= 2 and any(u["cost"] == 5 for u in cands)
