"""Community Dragon 아이콘 → site/public/img/{champions,items,traits}/<apiName>.webp

실행: python3 -m analysis.icons --set 18
- 해당 세트 DB 에 나온 유닛·아이템·특성만 받는다. 이미 있으면 건너뜀.
- webp 변환: cwebp (brew install webp)
"""
import argparse
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from collector import db
from analysis.item_roles import load_cdragon

HERE = os.path.dirname(__file__)
IMG_DIR = os.path.join(HERE, "..", "site", "public", "img")
BASE = "https://raw.communitydragon.org/latest/game/"
SIZES = {"champions": 96, "items": 64, "traits": 48}


def asset_url(path):
    """CDragon 자산 경로(.tex/.dds) → raw png URL."""
    if not path:
        return None
    p = path.lower()
    for ext in (".tex", ".dds"):
        if p.endswith(ext):
            p = p[: -len(ext)] + ".png"
    return BASE + p.lstrip("/")


def fetch_webp(url, dest, size):
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "src.png")
        req = urllib.request.Request(url, headers={"User-Agent": "tft-meta-icons"})
        with urllib.request.urlopen(req, timeout=30) as r, open(src, "wb") as f:
            shutil.copyfileobj(r, f)
        subprocess.run(["cwebp", "-quiet", "-q", "82", "-resize", str(size), "0", src, "-o", dest], check=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tft.db")
    ap.add_argument("--set", type=int, required=True)
    ap.add_argument("--out", default=IMG_DIR)
    args = ap.parse_args(argv)
    if not shutil.which("cwebp"):
        raise SystemExit("cwebp 없음 — brew install webp")
    conn = db.connect(args.db)
    setf = f"m.set_number = {int(args.set)} AND m.queue_id = 1100"
    cd = load_cdragon()
    sd = cd["sets"][str(args.set)]
    want = {
        "champions": {r[0] for r in conn.execute(
            f"SELECT DISTINCT u.character_id FROM units u JOIN matches m USING(match_id) WHERE {setf}")},
        "items": {r[0] for r in conn.execute(
            f"SELECT DISTINCT ui.item FROM unit_items ui JOIN matches m USING(match_id) WHERE {setf}")},
        "traits": {r[0] for r in conn.execute(
            f"SELECT DISTINCT t.name FROM traits t JOIN matches m USING(match_id) WHERE {setf}")},
    }
    paths = {
        "champions": {c["apiName"]: c.get("tileIcon") or c.get("squareIcon") for c in sd["champions"]},
        "items": {i["apiName"]: i.get("icon") for i in cd["items"]},
        "traits": {t["apiName"]: t.get("icon") for t in sd["traits"]},
    }
    missing = {}
    for kind, ids in want.items():
        os.makedirs(os.path.join(args.out, kind), exist_ok=True)
        got = skip = 0
        miss = []
        for i in sorted(ids):
            dest = os.path.join(args.out, kind, f"{i}.webp")
            if os.path.exists(dest):
                skip += 1
                continue
            url = asset_url(paths[kind].get(i))
            if not url:
                miss.append(i)
                continue
            try:
                fetch_webp(url, dest, SIZES[kind])
                got += 1
                time.sleep(0.05)
            except (urllib.error.URLError, subprocess.CalledProcessError, TimeoutError) as e:
                miss.append(f"{i} ({type(e).__name__})")
        missing[kind] = miss
        print(f"{kind}: 받음 {got}, 이미 있음 {skip}, 실패/경로없음 {len(miss)}")
    for kind, miss in missing.items():
        if miss:
            print(f"  {kind} 아이콘 없음: {', '.join(miss)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
