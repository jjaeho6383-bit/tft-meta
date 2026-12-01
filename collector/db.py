"""SQLite 스키마 + 저장 함수.

2층 구조:
  원본층  matches.raw  — API 응답 JSON 을 gzip 으로 통째로 보관 (재계산용)
  분석층  participants / units / unit_items / traits / augments
  관리용  players / skipped
"""
import gzip
import json
import re
import sqlite3
import os
import time
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS matches (
    match_id      TEXT PRIMARY KEY,
    game_datetime INTEGER,          -- epoch ms
    game_version  TEXT,
    patch         TEXT,             -- 예: "19.1"
    set_number    INTEGER,
    queue_id      INTEGER,
    game_length   REAL,             -- 초
    raw           BLOB NOT NULL     -- gzip(JSON)
);
CREATE INDEX IF NOT EXISTS idx_matches_set_patch ON matches(set_number, patch);

CREATE TABLE IF NOT EXISTS participants (
    match_id     TEXT NOT NULL,
    puuid        TEXT NOT NULL,
    placement    INTEGER,
    level        INTEGER,
    last_round   INTEGER,
    gold_left    INTEGER,
    total_damage INTEGER,
    zero_unit_traits TEXT,          -- num_units=0 인데 활성인 특성(히든 특성 등), 콤마 구분. 덱 분류엔 미사용
    emblems      TEXT,              -- 보드의 상징 아이템(이름에 Emblem), 중복 포함 콤마 구분
    PRIMARY KEY (match_id, puuid)
);

CREATE TABLE IF NOT EXISTS units (
    match_id     TEXT NOT NULL,
    puuid        TEXT NOT NULL,
    slot         INTEGER NOT NULL,  -- units 배열 내 순서
    character_id TEXT,
    star         INTEGER,           -- API 의 tier 필드
    rarity       INTEGER,
    cost         INTEGER,           -- rarity + 1 (0→1코 … 4→5코), 원본에서 재계산
    PRIMARY KEY (match_id, puuid, slot)
);
CREATE INDEX IF NOT EXISTS idx_units_char ON units(character_id);

CREATE TABLE IF NOT EXISTS unit_items (
    match_id     TEXT NOT NULL,
    puuid        TEXT NOT NULL,
    slot         INTEGER NOT NULL,
    character_id TEXT,
    item         TEXT
);
CREATE INDEX IF NOT EXISTS idx_unit_items_match ON unit_items(match_id, puuid, slot);
CREATE INDEX IF NOT EXISTS idx_unit_items_item ON unit_items(item);

CREATE TABLE IF NOT EXISTS traits (
    match_id     TEXT NOT NULL,
    puuid        TEXT NOT NULL,
    name         TEXT NOT NULL,
    num_units    INTEGER,
    style        INTEGER,
    tier_current INTEGER,
    tier_total   INTEGER,
    PRIMARY KEY (match_id, puuid, name)
);
CREATE INDEX IF NOT EXISTS idx_traits_name ON traits(name);

CREATE TABLE IF NOT EXISTS augments (
    match_id   TEXT NOT NULL,
    puuid      TEXT NOT NULL,
    pick_order INTEGER NOT NULL,
    augment    TEXT,
    PRIMARY KEY (match_id, puuid, pick_order)
);

CREATE TABLE IF NOT EXISTS players (
    puuid         TEXT PRIMARY KEY,
    tier          TEXT,
    league_points INTEGER,
    last_crawled  INTEGER           -- epoch s, NULL = 아직 안 돌았음
);

CREATE TABLE IF NOT EXISTS skipped (
    match_id TEXT PRIMARY KEY,
    reason   TEXT
);
"""

ANALYSIS_TABLES = ("participants", "units", "unit_items", "traits", "augments")


def connect(path="tft.db"):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


MIGRATIONS = (
    ("participants", "zero_unit_traits", "TEXT"),
    ("participants", "emblems", "TEXT"),
    ("units", "cost", "INTEGER"),
)


def _migrate(conn):
    """기존 DB 에 새 컬럼 추가. 값은 rebuild_analysis() 로 채운다. 추가했으면 True."""
    added = False
    for table, col, typ in MIGRATIONS:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if cols and col not in cols:
            with conn:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
            added = True
    return added


def is_emblem(item):
    return "Emblem" in str(item)


def unit_cost(rarity):
    return None if rarity is None else rarity + 1


def zero_unit_traits(participant):
    """num_units == 0 인데 활성(style>0 또는 tier_current>0)인 특성 이름들."""
    names = sorted(t.get("name") for t in (participant.get("traits") or [])
                   if (t.get("num_units") or 0) == 0
                   and ((t.get("style") or 0) > 0 or (t.get("tier_current") or 0) > 0))
    return ",".join(names) or None


# ---- 변환 헬퍼 -------------------------------------------------------------
_PATCH_PATTERNS = (
    re.compile(r"<Releases/(\d+)\.(\d+)>"),
    re.compile(r"Version\s+(\d+)\.(\d+)"),
    re.compile(r"^(\d+)\.(\d+)"),
)


def extract_patch(game_version):
    """'Version 19.1.xxx (...) [PUBLIC] <Releases/19.1>' → '19.1'"""
    if not game_version:
        return None
    for pat in _PATCH_PATTERNS:
        m = pat.search(game_version)
        if m:
            return f"{int(m.group(1))}.{int(m.group(2))}"
    return None


PATCHES_FILE = os.path.join(os.path.dirname(__file__), "patches.json")


def load_patch_schedule(path=PATCHES_FILE):
    """[(set, start_ms, patch), ...] 시작 시각 오름차순. 파일 없으면 빈 목록."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        entries = json.load(f)
    out = [(e["set"], int(datetime.fromisoformat(e["start"]).timestamp() * 1000), e["patch"])
           for e in entries]
    return sorted(out, key=lambda r: r[1])


def resolve_patch(info, schedule=None):
    """game_version 에서 패치를 읽고, 없으면(현재 API: 'TFT Unreal Version ?.?.?.?')
    patches.json 일정표에서 같은 세트·경기 시각 기준으로 찾는다."""
    p = extract_patch(info.get("game_version"))
    if p:
        return p
    if schedule is None:
        schedule = load_patch_schedule()
    ts, set_no = info.get("game_datetime"), info.get("tft_set_number")
    found = None
    for s, start_ms, patch in schedule:
        if s == set_no and ts is not None and start_ms <= ts:
            found = patch
    return found


def compress(obj):
    return gzip.compress(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def decompress(blob):
    return json.loads(gzip.decompress(blob).decode("utf-8"))


def _unit_items(unit):
    """itemNames(문자열, 신형) 우선, 없으면 items(정수 ID, 구형)."""
    items = unit.get("itemNames")
    if not items:
        items = unit.get("items") or []
    return [str(i) for i in items]


# ---- 저장 -----------------------------------------------------------------
def _insert_analysis(conn, match_id, info):
    for t in ANALYSIS_TABLES:
        conn.execute(f"DELETE FROM {t} WHERE match_id = ?", (match_id,))

    for p in info.get("participants", []):
        puuid = p.get("puuid")
        conn.execute(
            "INSERT INTO participants (match_id, puuid, placement, level, last_round, "
            "gold_left, total_damage, zero_unit_traits, emblems) VALUES (?,?,?,?,?,?,?,?,?)",
            (match_id, puuid, p.get("placement"), p.get("level"), p.get("last_round"),
             p.get("gold_left"), p.get("total_damage_to_players"), zero_unit_traits(p),
             ",".join(sorted(i for u in (p.get("units") or []) for i in _unit_items(u)
                             if is_emblem(i))) or None),
        )
        for slot, u in enumerate(p.get("units") or []):
            cid = u.get("character_id")
            conn.execute(
                "INSERT INTO units (match_id, puuid, slot, character_id, star, rarity, cost) "
                "VALUES (?,?,?,?,?,?,?)",
                (match_id, puuid, slot, cid, u.get("tier"), u.get("rarity"), unit_cost(u.get("rarity"))),
            )
            conn.executemany(
                "INSERT INTO unit_items VALUES (?,?,?,?,?)",
                [(match_id, puuid, slot, cid, it) for it in _unit_items(u)],
            )
        conn.executemany(
            "INSERT OR REPLACE INTO traits VALUES (?,?,?,?,?,?,?)",
            [(match_id, puuid, t.get("name"), t.get("num_units"), t.get("style"),
              t.get("tier_current"), t.get("tier_total")) for t in (p.get("traits") or [])],
        )
        augs = p.get("augments")  # 필드 없으면 건너뜀
        if augs:
            conn.executemany(
                "INSERT INTO augments VALUES (?,?,?,?)",
                [(match_id, puuid, i, a) for i, a in enumerate(augs)],
            )


def save_match(conn, match):
    """경기 저장. 새로 저장했으면 True, 이미 있으면 False (idempotent)."""
    match_id = match["metadata"]["match_id"]
    info = match["info"]
    with conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO matches VALUES (?,?,?,?,?,?,?,?)",
            (match_id, info.get("game_datetime"), info.get("game_version"),
             resolve_patch(info), info.get("tft_set_number"),
             info.get("queue_id"), info.get("game_length"), compress(match)),
        )
        if cur.rowcount == 0:
            return False
        _insert_analysis(conn, match_id, info)
        conn.execute("DELETE FROM skipped WHERE match_id = ?", (match_id,))
    return True


def load_raw(conn, match_id):
    row = conn.execute("SELECT raw FROM matches WHERE match_id = ?", (match_id,)).fetchone()
    return decompress(row[0]) if row else None


def rebuild_analysis(conn):
    """원본층(raw)에서 분석층 전체를 다시 만든다. API 호출 없음."""
    n = 0
    schedule = load_patch_schedule()
    with conn:
        for t in ANALYSIS_TABLES:
            conn.execute(f"DELETE FROM {t}")
        for match_id, raw in conn.execute("SELECT match_id, raw FROM matches").fetchall():
            m = decompress(raw)
            conn.execute("UPDATE matches SET patch = ? WHERE match_id = ?",
                         (resolve_patch(m["info"], schedule), match_id))
            _insert_analysis(conn, match_id, m["info"])
            n += 1
    return n


# ---- 관리용 ---------------------------------------------------------------
def is_known(conn, match_id):
    return conn.execute(
        "SELECT 1 FROM matches WHERE match_id = ? UNION ALL "
        "SELECT 1 FROM skipped WHERE match_id = ? LIMIT 1",
        (match_id, match_id),
    ).fetchone() is not None


def add_skipped(conn, match_id, reason):
    with conn:
        conn.execute("INSERT OR REPLACE INTO skipped VALUES (?,?)", (match_id, reason))


def upsert_players(conn, rows):
    """rows: [(puuid, tier, league_points), ...]"""
    with conn:
        conn.executemany(
            "INSERT INTO players (puuid, tier, league_points) VALUES (?,?,?) "
            "ON CONFLICT(puuid) DO UPDATE SET tier = excluded.tier, "
            "league_points = excluded.league_points",
            rows,
        )


def pick_players(conn, puuids, limit=None):
    """현재 리그에 있는 플레이어 중 오래 전에 돈 사람부터 (미수집 → LP 높은 순)."""
    wanted = set(puuids)
    rows = [r for r in conn.execute(
        "SELECT puuid, tier, league_points, last_crawled FROM players").fetchall()
        if r[0] in wanted]
    rows.sort(key=lambda r: (r[3] is not None, r[3] or 0, -(r[2] or 0)))
    return rows[:limit] if limit else rows


def mark_crawled(conn, puuid, ts=None):
    with conn:
        conn.execute("UPDATE players SET last_crawled = ? WHERE puuid = ?",
                     (int(ts if ts is not None else time.time()), puuid))
