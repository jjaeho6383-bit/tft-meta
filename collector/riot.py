"""Riot TFT API 클라이언트 + 라우팅별 슬라이딩 윈도우 rate limiter.

API 키는 환경변수 RIOT_API_KEY 에서만 읽는다.
"""
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

# 개발 키 한도(20/1s, 100/2min)보다 여유 있게
DEFAULT_LIMITS = ((19, 1.0), (95, 120.0))
LEAGUE_TIERS = ("challenger", "grandmaster", "master")


class KeyExpiredError(Exception):
    """401/403: 키 만료 또는 무효."""


class RiotAPIError(Exception):
    pass


class BudgetExhausted(Exception):
    """시간 예산 안에 rate limit 슬롯이 나지 않음."""


class RateLimiter:
    """여러 (횟수, 초) 윈도우를 동시에 지키는 슬라이딩 윈도우 리미터."""

    def __init__(self, limits=DEFAULT_LIMITS, clock=time.monotonic, sleep=time.sleep):
        self.limits = limits
        self.clock = clock
        self.sleep = sleep
        self.max_window = max(w for _, w in limits)
        self.history = deque()

    def acquire(self, deadline=None):
        """deadline(monotonic) 을 넘겨야만 슬롯이 나면 기다리지 않고 BudgetExhausted."""
        while True:
            now = self.clock()
            while self.history and now - self.history[0] >= self.max_window:
                self.history.popleft()
            wait = 0.0
            for limit, window in self.limits:
                recent = [t for t in self.history if now - t < window]
                if len(recent) >= limit:
                    # 가장 오래된 'limit번째 전' 요청이 윈도우 밖으로 나갈 때까지
                    wait = max(wait, recent[-limit] + window - now)
            if wait <= 0:
                self.history.append(now)
                return
            if deadline is not None and now + wait > deadline:
                raise BudgetExhausted()
            self.sleep(wait + 0.01)


class RiotClient:
    def __init__(self, api_key=None, platform="kr", region="asia",
                 timeout=15, max_retries=5, limits=DEFAULT_LIMITS, log=print):
        self.api_key = api_key or os.environ.get("RIOT_API_KEY")
        if not self.api_key:
            raise ValueError("환경변수 RIOT_API_KEY 가 설정되어 있지 않습니다.")
        self.platform = platform
        self.region = region
        self.timeout = timeout
        self.max_retries = max_retries
        self.log = log
        self.limiters = {platform: RateLimiter(limits), region: RateLimiter(limits)}
        self.calls = 0
        self.deadline = None  # time.monotonic() 기준. 설정 시 대기가 이를 넘기면 BudgetExhausted

    # ---- low level -------------------------------------------------------
    def get(self, routing, path, params=None):
        url = f"https://{routing}.api.riotgames.com{path}"
        if params:
            q = {k: v for k, v in params.items() if v is not None}
            if q:
                url += "?" + urllib.parse.urlencode(q)
        backoff = 1.0
        failures = 0
        while True:
            self.limiters[routing].acquire(self.deadline)
            self.calls += 1
            req = urllib.request.Request(url, headers={
                "X-Riot-Token": self.api_key,
                "User-Agent": "tft-meta-collector",
                "Accept": "application/json",
            })
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read())
            except urllib.error.HTTPError as e:
                code = e.code
                if code == 404:
                    return None
                if code in (401, 403):
                    raise KeyExpiredError(
                        f"HTTP {code}: API 키가 만료됐거나 유효하지 않습니다. "
                        "developer.riotgames.com 에서 재발급 후 RIOT_API_KEY 를 갱신하세요."
                    ) from None
                if code == 429:
                    ra = e.headers.get("Retry-After")
                    wait = float(ra) if ra else 10.0
                    self.log(f"  [429] rate limit 초과 → {wait:.0f}초 대기 ({routing})")
                    time.sleep(wait)
                    continue
                if 500 <= code < 600:
                    failures += 1
                    if failures > self.max_retries:
                        raise RiotAPIError(f"HTTP {code} 반복 실패: {path}") from None
                    self.log(f"  [{code}] 서버 오류 → {backoff:.0f}초 후 재시도 ({failures}/{self.max_retries})")
                    time.sleep(backoff + random.random())
                    backoff = min(backoff * 2, 60)
                    continue
                raise RiotAPIError(f"HTTP {code}: {path}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                failures += 1
                if failures > self.max_retries:
                    raise RiotAPIError(f"네트워크 오류 반복: {e}") from None
                self.log(f"  [net] {e} → {backoff:.0f}초 후 재시도")
                time.sleep(backoff + random.random())
                backoff = min(backoff * 2, 60)

    # ---- endpoints -------------------------------------------------------
    def league(self, tier):
        """tier: challenger | grandmaster | master"""
        return self.get(self.platform, f"/tft/league/v1/{tier}", {"queue": "RANKED_TFT"})

    def summoner(self, summoner_id):
        return self.get(self.platform, f"/tft/summoner/v1/summoners/{summoner_id}")

    def match_ids(self, puuid, start_time=None, count=20):
        return self.get(self.region, f"/tft/match/v1/matches/by-puuid/{puuid}/ids",
                        {"start": 0, "count": count, "startTime": start_time})

    def match(self, match_id):
        return self.get(self.region, f"/tft/match/v1/matches/{match_id}")
