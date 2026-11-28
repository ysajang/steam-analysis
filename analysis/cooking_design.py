"""요리 로그라이트 설계 기준용 비교: 히트 / 중간 / 실패 ($10 이상, 요리가 핵심인 게임만)

수집 (게임당 요청 2~3회, 1.5초 간격):
- Store 상세: 가격, 출시일, 싱글/코옵, 지원 언어 수, 도전과제 수, DLC 수, 앞서해보기, 소개문
- 리뷰 API: 영어 리뷰 최대 100개 → 리뷰 작성 시점 플레이 시간(콘텐츠 양 추정), 긍정/부정 대표 리뷰

사용:
  python3 analysis/cooking_design.py
출력: analysis/out_cooking_design.json + 화면 요약
"""
import json
import os
import statistics
import time
import urllib.parse
import urllib.request

INTERVAL = 1.5
HEADERS = {"User-Agent": "personal-steam-analysis/1.0"}
DETAIL = "https://store.steampowered.com/api/appdetails?appids={a}&cc=us&l=english"
REVIEWS = "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/?input_json="

GROUPS = {
    "hit": {  # 리뷰 500건 이상
        1599600: "PlateUp!", 1963570: "Cuisineer", 2870920: "Restaurats",
        1432910: "Godlike Burger", 2417470: "Beastro", 3205380: "Omelet You Cook",
        3966510: "Feed the Scorchpot", 3330210: "Kinny and the Cosmic Cauldron",
        2649080: "Coffee Caravan",
    },
    "mid": {  # 리뷰 100~499건
        2118250: "Kitchen Crisis", 3085910: "Feastopia", 2342690: "Call of Boba",
        2336220: "Feed the Cups",
    },
    "miss": {  # 리뷰 100건 미만, 출시 5개월 이상 지남
        3180680: "A la Card", 3844150: "RippleIsland Kyle and Cal's Restaurant",
        3434130: "Food Wagon", 2141280: "GladiEATers",
    },
}


def get_json(url):
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8-sig"))
        except Exception:
            time.sleep(4 * (i + 1))
    return None


def detail(a):
    d = get_json(DETAIL.format(a=a))
    time.sleep(INTERVAL)
    data = ((d or {}).get(str(a)) or {}).get("data") or {}
    if not data:
        return None
    cats = [c["description"] for c in data.get("categories", [])]
    langs = data.get("supported_languages", "") or ""
    price = (data.get("price_overview") or {}).get("initial", 0) / 100
    return {
        "price": price,
        "release": (data.get("release_date") or {}).get("date", ""),
        "single": "Single-player" in cats,
        "online_coop": "Online Co-op" in cats,
        "local_coop": any(c in cats for c in ("Shared/Split Screen Co-op", "Shared/Split Screen")),
        "langs": langs.count(",") + 1 if langs else 0,
        "achievements": (data.get("achievements") or {}).get("total", 0),
        "dlc": len(data.get("dlc", []) or []),
        "early_access": any(g.get("description") == "Early Access" for g in data.get("genres", [])),
        "dev": data.get("developers", []),
        "pub": data.get("publishers", []),
        "short": data.get("short_description", ""),
    }


def reviews(a, kind, n):
    # store /appreviews는 2026-10-22 종료 → IUserReviewsService/GetAppReviews (키 불필요)
    inp = {"appid": a, "filter": 0, "languages": ["english"], "day_range": 0,
           "review_type": {"all": 0, "positive": 1, "negative": 2}[kind],
           "purchase_type": 1, "num_per_page": n}
    d = get_json(REVIEWS + urllib.parse.quote(json.dumps(inp)))
    time.sleep(INTERVAL)
    d = (d or {}).get("response", d)
    if not d or "reviews" not in d:
        return None
    out = []
    for r in d.get("reviews", []):
        au = r.get("author", {})
        out.append({
            "up": r.get("voted_up"),
            "hours_at_review": round((au.get("playtime_at_review") or 0) / 60, 1),
            "helpful": r.get("votes_up", 0),
            "text": (r.get("review") or "").replace("\n", " ")[:400],
        })
    return {"summary": d.get("query_summary", {}), "items": out}


def main():
    outpath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out_cooking_design.json")
    state = json.load(open(outpath, encoding="utf-8")) if os.path.exists(outpath) else {}

    for grp, games in GROUPS.items():
        for a, name in games.items():
            key = str(a)
            if key in state and state[key].get("detail") and state[key].get("reviews_all") is not None:
                continue
            print(f"[{grp}] {name} 수집 중...", flush=True)
            state[key] = {
                "group": grp, "name": name,
                "detail": detail(a),
                "reviews_all": reviews(a, "all", 100),
                "reviews_neg": reviews(a, "negative", 20),
            }
            json.dump(state, open(outpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # ---- 화면 요약 ----
    for grp in GROUPS:
        print(f"\n===== {grp} =====")
        for key, g in state.items():
            if g["group"] != grp:
                continue
            d = g.get("detail") or {}
            ra = (g.get("reviews_all") or {}).get("items", [])
            hrs = [r["hours_at_review"] for r in ra if r["hours_at_review"] > 0]
            med_h = statistics.median(hrs) if hrs else None
            mode = "+".join(m for m, f in (("싱글", d.get("single")), ("온라인코옵", d.get("online_coop")),
                                          ("로컬코옵", d.get("local_coop"))) if f) or "-"
            print(f"{g['name']} | ${d.get('price')} | {d.get('release')} | {mode} | 언어 {d.get('langs')} | "
                  f"도전과제 {d.get('achievements')} | DLC {d.get('dlc')} | EA {d.get('early_access')} | "
                  f"리뷰시점 플레이 중앙값 {med_h}시간 (n={len(hrs)})")
    if not any((g.get("reviews_all") or {}).get("items") for g in state.values()):
        print("\n주의: 리뷰 API 응답이 없음 (리뷰 항목 비어 있음)")
    print(f"\n저장 → {outpath}")


if __name__ == "__main__":
    main()
