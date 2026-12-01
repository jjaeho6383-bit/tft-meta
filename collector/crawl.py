"""한국 서버 챌린저/그마/마스터 랭크 경기 수집기.

예) python3 -m collector.crawl --set 18 --minutes 5 --max-players 20
"""
import argparse
import os
import sys
import time
from datetime import datetime, timedelta, timezone

from . import db
from .riot import LEAGUE_TIERS, BudgetExhausted, KeyExpiredError, RiotAPIError, RiotClient

RANKED_QUEUE_ID = 1100
KST = timezone(timedelta(hours=9))


def load_dotenv(path=".env"):
    """.env 가 있으면 RIOT_API_KEY 등을 환경변수로 올린다 (이미 설정된 값은 유지)."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def kst_date_to_epoch(s):
    d = datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=KST)
    return int(d.timestamp())


def classify(match, set_number):
    """저장 대상이면 None, 아니면 건너뛸 이유 문자열."""
    info = match.get("info") or {}
    if info.get("queue_id") != RANKED_QUEUE_ID:
        return f"queue_{info.get('queue_id')}"
    if info.get("tft_set_number") != set_number:
        return f"set_{info.get('tft_set_number')}"
    return None


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Riot TFT 상위 랭커 경기 수집기")
    p.add_argument("--set", type=int, required=True, help="tft_set_number 필터 (예: 18)")
    p.add_argument("--since", help="이 날짜(KST, YYYY-MM-DD) 이후 경기만")
    p.add_argument("--minutes", type=float, help="시간 예산(분)")
    p.add_argument("--max-players", type=int, help="이번 실행에서 돌 최대 플레이어 수")
    p.add_argument("--per-player", type=int, default=20, help="플레이어당 경기 ID 수 (기본 20)")
    p.add_argument("--db", default="tft.db", help="SQLite 파일 (기본 tft.db)")
    return p.parse_args(argv)


def fetch_league(client, conn, need):
    """3개 리그를 받아 players 를 갱신하고, 이번에 보인 puuid 목록을 돌려준다."""
    rows, no_puuid = [], []
    for tier in LEAGUE_TIERS:
        data = client.league(tier) or {}
        entries = data.get("entries") or []
        with_puuid = sum(1 for e in entries if e.get("puuid"))
        print(f"  {tier:12s} entries={len(entries):5d}  puuid 포함={with_puuid}")
        for e in entries:
            if e.get("puuid"):
                rows.append((e["puuid"], tier.upper(), e.get("leaguePoints")))
            elif e.get("summonerId"):
                no_puuid.append((e["summonerId"], tier.upper(), e.get("leaguePoints")))
    if no_puuid:
        # 구형 응답 대비: summonerId → puuid 변환 (필요한 만큼만)
        print(f"  ! puuid 없는 엔트리 {len(no_puuid)}개 → summoner API로 변환 (최대 {need or '전체'}명)")
        no_puuid.sort(key=lambda r: -(r[2] or 0))
        for sid, tier, lp in no_puuid[: need or None]:
            s = client.summoner(sid)
            if s and s.get("puuid"):
                rows.append((s["puuid"], tier, lp))
    db.upsert_players(conn, rows)
    return [r[0] for r in rows]


def main(argv=None):
    args = parse_args(argv)
    load_dotenv()
    try:
        client = RiotClient()
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2

    conn = db.connect(args.db)
    start_time = kst_date_to_epoch(args.since) if args.since else None
    t0 = time.monotonic()
    deadline = t0 + args.minutes * 60 if args.minutes else None
    client.deadline = deadline
    st = {"saved": 0, "skipped": 0, "known": 0, "not_found": 0, "players": 0}

    def out_of_time():
        return deadline is not None and time.monotonic() >= deadline

    def status():
        return (f"저장 {st['saved']} / 건너뜀 {st['skipped']} / 이미있음 {st['known']} / "
                f"API 호출 {client.calls} / {time.monotonic() - t0:.0f}s")

    print(f"[설정] set={args.set} since={args.since or '-'} minutes={args.minutes or '-'} "
          f"max_players={args.max_players or '-'} per_player={args.per_player} db={args.db}")
    code = 0
    try:
        print("[1] 리그 목록 수집")
        puuids = fetch_league(client, conn, args.max_players)
        players = db.pick_players(conn, puuids, args.max_players)
        print(f"[2] 플레이어 {len(players)}명 순회 (오래 전에 돈 사람부터)")

        for i, (puuid, tier, lp, _) in enumerate(players, 1):
            if out_of_time():
                print("  시간 예산 소진 → 중단")
                break
            ids = client.match_ids(puuid, start_time, args.per_player) or []
            finished = True
            new = 0
            for mid in ids:
                if out_of_time():
                    finished = False
                    break
                if db.is_known(conn, mid):
                    st["known"] += 1
                    continue
                m = client.match(mid)
                if m is None:
                    db.add_skipped(conn, mid, "not_found")
                    st["not_found"] += 1
                    st["skipped"] += 1
                    continue
                reason = classify(m, args.set)
                if reason:
                    db.add_skipped(conn, mid, reason)
                    st["skipped"] += 1
                elif db.save_match(conn, m):
                    st["saved"] += 1
                    new += 1
            if finished:
                db.mark_crawled(conn, puuid)
                st["players"] += 1
            print(f"  [{i}/{len(players)}] {tier} {lp}LP  ids={len(ids)} 신규저장={new}  | {status()}")
            if not finished:
                print("  시간 예산 소진 → 중단")
                break
    except BudgetExhausted:
        print("  시간 예산 소진(rate limit 대기 전에 중단) → 중단")
    except KeyExpiredError as e:
        print(f"\n[중단] {e}", file=sys.stderr)
        code = 1
    except RiotAPIError as e:
        print(f"\n[중단] API 오류: {e}", file=sys.stderr)
        code = 1
    except KeyboardInterrupt:
        print("\n[중단] 사용자 인터럽트")
    finally:
        print(f"[완료] 플레이어 {st['players']}명 완료 | {status()} (404 {st['not_found']})")
        conn.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
