# tft-meta

한국 서버 TFT(전략적 팀 전투) **마스터 이상 랭크 게임**을 모아 덱별 성적을 집계하고,
덱 티어표를 정적 웹사이트(GitHub Pages)로 공개하는 프로젝트입니다.

> **tft-meta 는 Riot Games 와 무관하며, Riot Games 의 보증을 받지 않았습니다.**
> TFT 및 관련 명칭·자산은 Riot Games, Inc. 의 상표 또는 등록 상표입니다.

## 데이터 출처
- 경기 데이터: [Riot Games API](https://developer.riotgames.com/) (`tft-league-v1`, `tft-match-v1`, KR / ASIA)
- 유닛·특성·아이템 한국어 이름: [Community Dragon](https://communitydragon.org/) `cdragon/tft/ko_kr.json`
- 공개 저장소에는 **집계 결과**(`site/public/data/*.json`)만 올라갑니다. 원본 경기 DB(`tft.db`), 플레이어 식별자, API 키는 커밋하지 않습니다.

## 구조
| 경로 | 내용 |
|---|---|
| `collector/` | Riot API 수집기 (rate limit, 재시도, SQLite 저장) |
| `analysis/` | 덱 분류(D″)·티어 집계·export. 확정 규칙은 `analysis/config.json` |
| `analysis/item_roles_{세트}.json` | 아이템 역할표 (캐리 판정용) |
| `site/` | Vite + TypeScript 정적 사이트 (조합·챔피언 탭, `?mode=compact`), 다크 테마 |
| `site/public/fonts` | Pretendard (SIL OFL 1.1) 자체 호스팅 |
| `site/public/img` | Community Dragon 아이콘 (webp) |
| `scripts/update.sh` | 맥에서 수집 → export → 변경 시 commit & push |
| `.github/workflows/pages.yml` | main push 시 사이트 빌드·배포 (API 호출 없음) |

## 분류·티어 규칙 (요약)
- 메인 캐리 = 공격 아이템을 가장 많이 든 유닛. 동률이면 코스트 낮은 쪽.
- 캐리 코스트 ≤ 3 이면 `{캐리} 리롤`, 4 이상이면 `{캐리}`.
- 티어: 평균 등수 S ≤ 4.24 / A ≤ 4.47 / B ≤ 4.74 / C ≤ 4.95 / D, 30판 미만은 "표본 부족".
- 평균 등수 신뢰구간은 경기 단위 클러스터 부트스트랩(1000회) 95%.

## 로컬 실행
필요: Python 3.11+ (표준 라이브러리만), Node 20+, 아이콘 변환용 `cwebp` (`brew install webp`)

```bash
# 1) 테스트 (API 키 불필요)
python3 -m unittest discover -s tests

# 2) API 키: 키체인에 저장 (프롬프트에 붙여넣기 — 셸 기록에 남지 않음)
security add-generic-password -s riot-api-key -a "$USER" -w

# 3) 수집 → 집계 → 사이트 데이터
RIOT_API_KEY="$(security find-generic-password -s riot-api-key -w)" \
  python3 -m collector.crawl --set 18 --minutes 40
python3 -m analysis.icons --set 18    # 챔피언·아이템·특성 아이콘 → site/public/img (webp)
python3 -m analysis.export --set 18   # → site/public/data (comps, champions, champion_builds/...)

# 4) 사이트
cd site && npm install && npm run dev   # http://localhost:5173 , compact: ?mode=compact
```

`analysis.export` 는 Community Dragon 데이터가 `data/cdragon/ko_kr.json` 에 있어야 합니다
(`scripts/update.sh` 가 없으면 자동으로 내려받습니다).

## 자동 업데이트 (맥)
```bash
scripts/update.sh --dry-run   # API 호출·push 없이 단계 확인
scripts/update.sh             # 실제 실행 (로그: logs/update_YYYYMMDD.log)
```
세트가 바뀌면 `analysis/config.json` 의 `current_set` 만 수정합니다.
