"""로그라이트 + 태그 X 조합의 히트작 vs 실패작 비교

- 모집단: Steam 상점 검색 (Roguelite 또는 Roguelike) + X, 기간 제한 없음
- 히트: 유료 + 리뷰 500건 이상 / 실패: 유료 + 리뷰 100건 미만
- 히트·실패작만 Store 상세(소개문, 개발사·배급사, 앞서해보기 여부) 수집

사용:
  python3 analysis/combo_deepdive.py
  python3 analysis/combo_deepdive.py --tags "Cooking,Detective" --miss-sample 15
출력: analysis/out_combo_deepdive.json + 화면 요약
"""
import argparse
import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cohort as c  # noqa: E402

DETAIL = "https://store.steampowered.com/api/appdetails?appids={appid}&cc=us&l=english"
HIT, MISS = 500, 100
MAX_ROWS = 1500


def all_rows(tag_ids):
    rows, total = c.page(tag_ids, 0)
    if rows is None:
        return None
    pos = len(rows)
    while pos < min(total, MAX_ROWS):
        r, _ = c.page(tag_ids, pos)
        if not r:
            break
        rows += r
        pos += len(r)
    return rows


def detail(appid):
    d = c.get_json(DETAIL.format(appid=appid))
    time.sleep(c.INTERVAL)
    data = ((d or {}).get(str(appid)) or {}).get("data") or {}
    if not data:
        return None
    return {
        "short": data.get("short_description", ""),
        "dev": data.get("developers", []),
        "pub": data.get("publishers", []),
        "early_access": any(g.get("description") == "Early Access" for g in data.get("genres", [])),
    }


def summarize(group):
    if not group:
        return {"n": 0}
    prices = [g["price"] for g in group]
    years = [int(g["date"][:4]) for g in group if g.get("date")]
    with_d = [g for g in group if g.get("detail")]
    self_pub = [g for g in with_d if set(g["detail"]["dev"]) & set(g["detail"]["pub"])]
    return {
        "n": len(group),
        "median_price": statistics.median(prices),
        "median_year": statistics.median(years) if years else None,
        "self_published_pct": round(100 * len(self_pub) / len(with_d)) if with_d else None,
        "still_early_access": sum(1 for g in with_d if g["detail"]["early_access"]),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tags", default="Cooking,Colony Sim,Detective")
    ap.add_argument("--miss-sample", type=int, default=12, help="화면에 보여줄 실패작 수")
    args = ap.parse_args()

    tm = {t["name"]: t["tagid"] for t in (c.get_json(c.TAGS_URL) or [])}
    names = [t.strip() for t in args.tags.split(",") if t.strip()]
    for need in names + ["Roguelite", "Roguelike"]:
        if need not in tm:
            print(f"태그 ID 없음: {need}")
            sys.exit(1)

    outpath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out_combo_deepdive.json")
    state = json.load(open(outpath, encoding="utf-8")) if os.path.exists(outpath) else {}

    for x in names:
        if x not in state:
            print(f"[{x}] 목록 수집 중...", flush=True)
            games = {}
            for rl in ("Roguelite", "Roguelike"):
                rows = all_rows([tm[rl], tm[x]])
                if rows is None:
                    print(f"[{x}] 목록 수집 실패 → 다시 실행하면 재시도", flush=True)
                    games = None
                    break
                for g in rows:
                    g["date"] = g["date"].strftime("%Y-%m-%d") if g["date"] else None
                    games[g["appid"]] = g
            if games is None:
                continue
            state[x] = {"games": list(games.values())}
            json.dump(state, open(outpath, "w", encoding="utf-8"), ensure_ascii=False)

        games = state[x]["games"]
        targets = [g for g in games if g["price"] > 0 and (g["reviews"] >= HIT or g["reviews"] < MISS)]
        todo = [g for g in targets if "detail" not in g]
        if todo:
            print(f"[{x}] 상세 수집 {len(todo)}개 (약 {round(len(todo) * c.INTERVAL / 60, 1)}분)...", flush=True)
        for i, g in enumerate(todo, 1):
            dt = detail(g["appid"])
            if dt is not None:
                g["detail"] = dt
            if i % 20 == 0:
                json.dump(state, open(outpath, "w", encoding="utf-8"), ensure_ascii=False)
        json.dump(state, open(outpath, "w", encoding="utf-8"), ensure_ascii=False)

    # ---- 화면 요약 (채팅에 붙여넣기용) ----
    random.seed(42)
    for x in names:
        if x not in state:
            continue
        paid = [g for g in state[x]["games"] if g["price"] > 0]
        hits = sorted([g for g in paid if g["reviews"] >= HIT], key=lambda g: -g["reviews"])
        misses = [g for g in paid if g["reviews"] < MISS]
        print(f"\n===== {x} | 유료 {len(paid)} | 히트 {len(hits)} | 실패 {len(misses)} =====")
        print("히트 요약:", json.dumps(summarize(hits), ensure_ascii=False))
        print("실패 요약:", json.dumps(summarize(misses), ensure_ascii=False))
        print("-- 히트작 --")
        for g in hits:
            d = (g.get("detail") or {}).get("short", "")[:140].replace("\n", " ")
            print(f"H {g['reviews']} ${g['price']} {(g.get('date') or '')[:4]} | {g['name']} | {d}")
        print(f"-- 실패작 (무작위 {min(args.miss_sample, len(misses))}개) --")
        for g in random.sample(misses, min(args.miss_sample, len(misses))):
            d = (g.get("detail") or {}).get("short", "")[:140].replace("\n", " ")
            print(f"M {g['reviews']} ${g['price']} {(g.get('date') or '')[:4]} | {g['name']} | {d}")
    print(f"\n저장 → {outpath}")


if __name__ == "__main__":
    main()
