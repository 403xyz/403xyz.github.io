"""CCR(암호화폐 리포트) 자동 갱신: 시세·공포탐욕·환율·뉴스 헤드라인을 받아 data/ccr.json 저장.
Claude 없이 GitHub Actions 에서 하루 1번 실행. 항목별로 실패하면 이전 값을 유지한다."""
import json, os, sys, time, datetime, urllib.request, xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

OUT = "data/ccr.json"
UA = {"User-Agent": "Mozilla/5.0 (ccr-bot)"}
FEEDS = [
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    ("Cointelegraph", "https://cointelegraph.com/rss"),
    ("The Block", "https://www.theblock.co/rss.xml"),
    ("Decrypt", "https://decrypt.co/feed"),
    ("Bitcoin Magazine", "https://bitcoinmagazine.com/.rss/full/"),
]


def get(url, tries=3, raw=False):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                b = r.read()
            return b if raw else json.loads(b)
        except Exception as e:
            last = e
            time.sleep(3 * (i + 1))
    raise last


def coins():
    url = ("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&order=market_cap_desc"
           "&per_page=100&page=1&price_change_percentage=24h,7d,30d")
    rows = get(url)
    keep = ("id", "symbol", "name", "current_price", "market_cap", "market_cap_rank", "total_volume",
            "ath", "ath_change_percentage", "price_change_percentage_24h_in_currency",
            "price_change_percentage_7d_in_currency", "price_change_percentage_30d_in_currency")
    return [{k: r.get(k) for k in keep} for r in rows]


def btc_ma200():
    j = get("https://api.coingecko.com/api/v3/coins/bitcoin/market_chart?vs_currency=usd&days=200&interval=daily")
    p = [x[1] for x in j["prices"]]
    p = p[-200:]
    return round(sum(p) / len(p), 2), len(p)


def global_mkt():
    d = get("https://api.coingecko.com/api/v3/global")["data"]
    return {"cap": d["total_market_cap"]["usd"], "cap24": d["market_cap_change_percentage_24h_usd"],
            "vol": d["total_volume"]["usd"], "btc_dom": d["market_cap_percentage"]["btc"],
            "eth_dom": d["market_cap_percentage"]["eth"]}


def fng():
    d = get("https://api.alternative.me/fng/?limit=8")["data"]
    return {"now": int(d[0]["value"]), "label": d[0]["value_classification"],
            "d1": int(d[1]["value"]), "d7": int(d[7]["value"]) if len(d) > 7 else None}


def usdkrw():
    j = get("https://query1.finance.yahoo.com/v8/finance/chart/KRW%3DX?range=5d&interval=1d")
    c = [x for x in j["chart"]["result"][0]["indicators"]["quote"][0]["close"] if x is not None]
    return {"now": round(c[-1], 2), "prev": round(c[-2], 2) if len(c) > 1 else None}


def parse_feed(name, raw):
    root = ET.fromstring(raw)
    out = []
    for it in root.iter("item"):
        t = (it.findtext("title") or "").strip()
        l = (it.findtext("link") or "").strip()
        d = it.findtext("pubDate")
        try:
            ts = int(parsedate_to_datetime(d).timestamp()) if d else 0
        except Exception:
            ts = 0
        if t and l.startswith("http"):
            out.append({"src": name, "title": t, "url": l, "ts": ts})
    return out


def news():
    items = []
    for name, url in FEEDS:
        try:
            items += parse_feed(name, get(url, tries=2, raw=True))[:15]
        except Exception as e:
            print("FEED FAIL", name, e, file=sys.stderr)
    seen, res = set(), []
    for x in sorted(items, key=lambda z: -z["ts"]):
        k = x["title"].lower()[:60]
        if k in seen:
            continue
        seen.add(k)
        res.append(x)
    return res[:40]


def main():
    old = {}
    if os.path.exists(OUT):
        try:
            old = json.load(open(OUT, encoding="utf-8"))
        except Exception:
            old = {}
    new, ok = dict(old), 0
    for key, fn in [("coins", coins), ("ma200", btc_ma200), ("global", global_mkt), ("fng", fng),
                    ("usdkrw", usdkrw), ("news", news)]:
        try:
            new[key] = fn()
            ok += 1
            print("ok  ", key)
        except Exception as e:
            print("FAIL", key, e, file=sys.stderr)
        time.sleep(2)  # 무료 API 호출 간격
    if ok < 3:
        sys.exit("성공 %d개. 기존 파일 유지." % ok)
    new["updated"] = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ")
    os.makedirs("data", exist_ok=True)
    json.dump(new, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("saved", OUT)


if __name__ == "__main__":
    main()
