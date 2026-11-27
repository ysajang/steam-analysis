"""태그별 인디 게임 성공률 비교 (출시 기간 고정 코호트)

기존 refine_tag_cohort.py 의 편향 보정:
- 모집단: Steam 상점 검색(태그 + Indie, 게임만)에서 출시 기간 내 전량 수집
  (SteamSpy tag API는 인기작 위주로 잘린 목록을 반환해 성공률이 부풀려짐)
- 출시 기간 고정: 같은 기간 출시작끼리만 비교 → 판매 누적 시간 차이 제거
- 성과: Steam 공식 리뷰 수(검색 결과의 리뷰 요약). 리뷰 10건 미만은 요약이 없어 0으로 집계
- 가격: 정가(할인 전)

사용:
  python analysis/cohort.py --start 2024-07 --end 2025-10
  python analysis/cohort.py --tags "Puzzle,Horror" --start 2024-07 --end 2025-10
출력: analysis/out_cohort_<start>_<end>.json
"""
import argparse
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime

SEARCH = ("https://store.steampowered.com/search/results/?query&start={start}&count={count}"
          "&tags={tags}&category1=998&sort_by=Released_DESC&infinite=1&cc=us&l=english")
TAGS_URL = "https://store.steampowered.com/tagdata/populartags/english"
INDIE = 492
INTERVAL = 1.5          # Store 요청 간격(초)
PAGE = 100
THRESHOLDS = (100, 500, 2000)   # 성공 기준(리뷰 수) — 변수
DEFAULT_TAGS = ["Roguelike Deckbuilder", "Auto Battler", "Tower Defense", "Bullet Heaven",
                "Idler", "Puzzle", "Card Game", "Online Co-Op", "Horror", "Simulation",
                "Cozy", "Roguelite"]
HEADERS = {"User-Agent": "personal-steam-analysis/1.0"}


def get_json(url, retries=4):
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except Exception as e:
            if i == retries - 1:
                print(f"  실패: {e}", flush=True)
                return None
            time.sleep(5 * (i + 1))
    return None


def parse_date(s):
    s = (s or "").strip()
    for fmt in ("%b %d, %Y", "%d %b, %Y", "%b %Y"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def parse_price(row):
    """정가(USD). 무료·미표시는 0."""
    m = re.search(r'discount_original_price">\s*\$([\d,.]+)', row)
    if not m:
        m = re.search(r'discount_final_price">\s*\$([\d,.]+)', row)
    return float(m.group(1).replace(",", "")) if m else 0.0


def parse_reviews(row):
    m = re.search(r'data-tooltip-html="[^"]*?(\d+)% of the ([\d,]+) user reviews', row)
    if not m:
        return 0, None
    return int(m.group(2).replace(",", "")), int(m.group(1))


def parse_rows(results_html):
    rows = re.split(r'(?=<a href="https://store\.steampowered\.com/app/)', results_html)
    out = []
    for r in rows:
        m = re.search(r'data-ds-appid="(\d+)"', r)
        if not m:
            continue
        d = re.search(r'search_released[^>]*>\s*([^<]*)', r)
        name = re.search(r'class="title">([^<]*)', r)
        rev, pos = parse_reviews(r)
        out.append({
            "appid": int(m.group(1)),
            "name": html.unescape(name.group(1)) if name else "",
            "date": parse_date(d.group(1) if d else ""),
            "price": parse_price(r),
            "reviews": rev,
            "pos_pct": pos,
        })
    return out


def page(tag_ids, start, count=PAGE):
    url = SEARCH.format(start=start, count=count, tags=",".join(map(str, tag_ids)))
    d = get_json(url)
    time.sleep(INTERVAL)
    if not d:
        return None, 0
    return parse_rows(d.get("results_html", "")), d.get("total_count", 0)


def first_date_at(tag_ids, start):
    rows, _ = page(tag_ids, start, count=1)
    if not rows:
        return None
    return rows[0]["date"]


def find_start(tag_ids, total, end_excl):
    """Released_DESC 목록에서 출시일 < end_excl 이 처음 나오는 위치(이진 탐색)."""
    lo, hi = 0, total
    while lo < hi:
        mid = (lo + hi) // 2
        d = first_date_at(tag_ids, mid)
        if d is None or d >= end_excl:   # 날짜 미상(출시예정 등)은 앞쪽으로 간주
            lo = mid + 1
        else:
            hi = mid
    return max(lo - PAGE, 0)   # 경계 여유


def collect_tag(tag_ids, start_dt, end_excl):
    first, total = page(tag_ids, 0, count=1)
    if first is None:
        return None
    pos = find_start(tag_ids, total, end_excl)
    games = {}
    while pos < total:
        rows, _ = page(tag_ids, pos)
        if not rows:
            break
        for g in rows:
            if g["date"] and start_dt <= g["date"] < end_excl:
                games[g["appid"]] = g
        last = rows[-1]["date"]
        pos += len(rows)
        if last and last < start_dt:
            break
    return list(games.values()), total


def stats(games):
    paid = [g for g in games if g["price"] > 0]
    n = len(paid)
    if not n:
        return {"n_paid": 0}
    revs = sorted(g["reviews"] for g in paid)
    res = {"n_paid": n, "n_free": len(games) - n, "median_reviews": revs[n // 2]}
    for t in THRESHOLDS:
        res[f"ge{t}"] = round(100 * sum(1 for r in revs if r >= t) / n, 1)
        res[f"ge{t}_n"] = sum(1 for r in revs if r >= t)
    prices = sorted(g["price"] for g in paid)
    res["median_price"] = prices[n // 2]
    top = sorted(paid, key=lambda g: -g["reviews"])[:5]
    res["top"] = [{"name": g["name"], "reviews": g["reviews"], "price": g["price"]} for g in top]
    return res


def price_bands(games):
    bands = [(0.01, 4.99), (5, 9.99), (10, 14.99), (15, 19.99), (20, 1e9)]
    out = {}
    for lo, hi in bands:
        grp = [g for g in games if lo <= g["price"] <= hi]
        n = len(grp)
        key = f"${lo:g}-{hi:g}" if hi < 1e9 else f"${lo:g}+"
        out[key] = {"n": n, **{f"ge{t}": round(100 * sum(1 for g in grp if g["reviews"] >= t) / n, 1)
                                for t in THRESHOLDS}} if n else {"n": 0}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tags", default=",".join(DEFAULT_TAGS))
    ap.add_argument("--start", required=True, help="YYYY-MM (포함)")
    ap.add_argument("--end", required=True, help="YYYY-MM (포함)")
    args = ap.parse_args()

    start_dt = datetime.strptime(args.start, "%Y-%m")
    ey, em = map(int, args.end.split("-"))
    end_excl = datetime(ey + (em == 12), em % 12 + 1, 1)

    tagmap = {t["name"]: t["tagid"] for t in (get_json(TAGS_URL) or [])}
    names = [t.strip() for t in args.tags.split(",") if t.strip()]
    missing = [n for n in names if n not in tagmap]
    if missing:
        print(f"태그 ID 없음: {missing}")
        sys.exit(1)

    outpath = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           f"out_cohort_{args.start}_{args.end}.json")
    state = json.load(open(outpath, encoding="utf-8")) if os.path.exists(outpath) else {"tags": {}}
    all_games = {}

    for name in names:
        if name in state["tags"] and "games" in state["tags"][name]:
            games = state["tags"][name]["games"]
        else:
            print(f"[{name}] 수집 중...", flush=True)
            res = collect_tag([tagmap[name], INDIE], start_dt, end_excl)
            if res is None:
                print(f"[{name}] 실패 → 다음 실행에서 재시도", flush=True)
                continue
            games, total = res
            for g in games:
                g["date"] = g["date"].strftime("%Y-%m-%d")
            state["tags"][name] = {"tag_total_indie": total, "games": games}
            json.dump(state, open(outpath, "w", encoding="utf-8"), ensure_ascii=False)
        st = stats(games)
        state["tags"][name]["stats"] = st
        for g in games:
            all_games[g["appid"]] = g
        print(f"[{name}] 유료 {st.get('n_paid', 0)} | " +
              " | ".join(f"리뷰{t}+ {st.get(f'ge{t}', '-')}%" for t in THRESHOLDS), flush=True)

    paid_all = [g for g in all_games.values() if g["price"] > 0]
    state["window"] = {"start": args.start, "end": args.end}
    state["thresholds"] = THRESHOLDS
    state["overall"] = stats(list(all_games.values()))
    state["price_bands"] = price_bands(paid_all)
    state["generated_at"] = datetime.now().isoformat(timespec="seconds")
    json.dump(state, open(outpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"완료 → {outpath}")


if __name__ == "__main__":
    main()
