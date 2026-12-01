#!/bin/bash
# 맥 자동 업데이트: crawl → export → 공개 데이터가 바뀌었으면 commit & push
#
#   scripts/update.sh            실제 실행
#   scripts/update.sh --dry-run  Riot API 호출·commit·push 없이 각 단계 확인 (export 는 임시 폴더로)
#
# - 세트 번호: analysis/config.json 의 current_set
# - API 키: macOS 키체인 (service = riot-api-key). 화면·로그에 절대 출력하지 않음.
# - 로그: logs/update_YYYYMMDD.log. 어느 단계든 실패하면 push 하지 않고 종료.
set -euo pipefail

DRY_RUN=0
[[ "${1:-}" == "--dry-run" ]] && DRY_RUN=1

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"   # cron 환경 대비
export TZ="Asia/Seoul"

mkdir -p logs
LOG="logs/update_$(date +%Y%m%d).log"
# 화면과 로그 파일에 같이 기록 (키는 어떤 단계에서도 echo 하지 않음)
exec > >(tee -a "$LOG") 2>&1
set +x

step() { echo; echo "[$(date '+%Y-%m-%d %H:%M:%S')] ── $*"; }
fail() { echo "[실패] $*  → push 하지 않고 종료"; exit 1; }

step "시작 (dry-run=$DRY_RUN, 저장소 $ROOT)"

SET="$(python3 -c 'import json;print(json.load(open("analysis/config.json"))["current_set"])')" \
  || fail "config.json 에서 current_set 을 읽지 못함"
echo "current_set = $SET"

step "1/4 API 키 (키체인 service=riot-api-key)"
if KEY="$(security find-generic-password -s riot-api-key -w 2>/dev/null)" && [[ -n "$KEY" ]]; then
  export RIOT_API_KEY="$KEY"
  unset KEY
  echo "키체인에서 키를 읽음 (값은 출력하지 않음)"
else
  unset KEY
  if [[ $DRY_RUN -eq 1 ]]; then
    echo "키체인에 riot-api-key 없음 — 실제 실행이면 여기서 중단됨"
  else
    fail "키체인에 riot-api-key 없음"
  fi
fi

step "2/4 수집: python3 -m collector.crawl --set $SET --minutes 40"
if [[ $DRY_RUN -eq 1 ]]; then
  echo "(dry-run) 수집 생략 — Riot API 호출 없음"
else
  python3 -u -m collector.crawl --set "$SET" --minutes 40 || fail "수집 실패 (키 만료면 키체인 값을 갱신)"
fi
unset RIOT_API_KEY

step "3/4 아이콘·집계 export: python3 -m analysis.export --set $SET"
if [[ ! -s data/cdragon/ko_kr.json ]]; then
  echo "Community Dragon ko_kr.json 없음 → 내려받기"
  mkdir -p data/cdragon
  curl -sSf -m 600 -o data/cdragon/ko_kr.json https://raw.communitydragon.org/latest/cdragon/tft/ko_kr.json \
    || fail "Community Dragon 데이터 다운로드 실패"
fi
DATA_DIR="site/public/data"
if [[ $DRY_RUN -eq 1 ]]; then
  echo "(dry-run) 새 유닛·아이템 아이콘 받기 생략 (python3 -m analysis.icons --set $SET)"
else
  python3 -m analysis.icons --set "$SET" || fail "아이콘 받기 실패 (cwebp 필요: brew install webp)"
fi
if [[ $DRY_RUN -eq 1 ]]; then
  OUT="$(mktemp -d)"
  python3 -m analysis.export --set "$SET" --out "$OUT" || fail "export 실패 (해당 세트 경기 0판일 수 있음)"
else
  OUT="$DATA_DIR"
  python3 -m analysis.export --set "$SET" || fail "export 실패 (해당 세트 경기 0판일 수 있음)"
fi

step "4/4 변경 확인 → commit & push"
# meta.json 은 생성 시각만 바뀌어도 달라지므로 제외하고, 나머지 data/*.json·img 가 바뀐 경우만 '변경'
changed=0
while IFS= read -r f; do
  rel="${f#"$OUT"/}"
  [[ "$rel" == "meta.json" ]] && continue
  # 마지막 커밋본과 비교 (커밋본이 없으면 pipefail 로 '변경' 처리)
  if ! git show "HEAD:$DATA_DIR/$rel" 2>/dev/null | cmp -s "$f" -; then
    echo "변경: $rel"
    changed=1
  fi
done < <(find "$OUT" -name '*.json' | sort)
if [[ -n "$(git status --porcelain -- site/public/img)" ]]; then
  echo "변경: 새 아이콘"
  changed=1
fi

if [[ $changed -eq 0 ]]; then
  echo "공개 데이터 변경 없음 → commit 안 함"
  [[ $DRY_RUN -eq 0 ]] && git checkout -- "$DATA_DIR/meta.json" 2>/dev/null || true
  [[ $DRY_RUN -eq 1 ]] && rm -rf "$OUT"
  step "끝"
  exit 0
fi

MSG="data: $(date +%Y-%m-%d)"
if [[ $DRY_RUN -eq 1 ]]; then
  echo "(dry-run) git add $DATA_DIR site/public/img && git commit -m \"$MSG\" && git push origin main"
  rm -rf "$OUT"
else
  git add -A "$DATA_DIR" site/public/img
  git commit -m "$MSG" || fail "commit 실패"
  git push origin main || fail "push 실패"
  echo "push 완료: $MSG"
fi
step "끝"
