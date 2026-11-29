"""인증현황 자동 갱신 (Claude 없이 GitHub Actions 에서 하루 1번).
- 자동: BP/CRO 시세, 코인베이스·제미니 시총(실패 시 이전 값 유지), 감시 페이지 변경 감지, 뉴스 헤드라인(Google News RSS)
- 수동 관리: data/auth-milestones.json (이정표 표). 뉴스·변경 감지로 새 소식이 보이면 이 파일에 한 줄 추가."""
import json, os, re, time, hashlib, datetime, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

OUT = "data/auth.json"
UA = {"User-Agent": "Mozilla/5.0 (auth-bot)"}
WATCH = [
    ("Backpack 미국 주별 라이선스 공시", "https://support.backpack.exchange/legal/us-licenses-registrations-and-regulatory-disclosures/states-where-we-operate"),
    ("CFTC TLD Markets(DCM)", "https://www.cftc.gov/IndustryOversight/IndustryFilings/TradingOrganizations/60617"),
    ("CFTC TLD Clearing(DCO)", "https://www.cftc.gov/IndustryOversight/IndustryFilings/ClearingOrganizations/60669"),
]
NEWS_Q = ['Backpack Exchange license', 'Backpack Exchange CFTC', 'Backpack Exchange MiCA OR FSA OR approval']


def fetch(url, tries=3):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return r.read()
        except Exception as e:
            last = e
            time.sleep(3 * (i + 1))
    raise last


def jget(url):
    return json.loads(fetch(url))


def load_prev():
    try:
        return json.load(open(OUT, encoding="utf-8"))
    except Exception:
        return {}


def money(v):
    return f"${v/1e9:.2f}B" if v >= 1e9 else f"${v/1e6:.1f}M"


def cg_markets(prev):
    d = jget("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&ids=backpack,crypto-com-chain")
    m = {r["id"]: r for r in d}
    out = {}
    if "backpack" in m:
        b = m["backpack"]
        out["bp"] = {"price": b["current_price"], "mcap": b["market_cap"], "fdv": b["fully_diluted_valuation"],
                     "chg24": b["price_change_percentage_24h"]}
    if "crypto-com-chain" in m:
        out["cro"] = {"mcap": m["crypto-com-chain"]["market_cap"]}
    return out


def mcap_from_page(url):
    """주식 시총: 페이지 텍스트에서 'Market Cap' 다음 숫자(B/M)를 찾는다. 구조가 바뀌면 실패 → 이전 값 유지."""
    t = re.sub(r"<[^>]+>", " ", fetch(url).decode("utf-8", "ignore"))
    m = re.search(r"Market Cap[^0-9$]{0,40}\$?\s*([0-9][0-9,.]*)\s*([BMT])", t, re.I)
    if not m:
        raise ValueError("market cap not found")
    mult = {"M": 1e6, "B": 1e9, "T": 1e12}[m.group(2).upper()]
    return float(m.group(1).replace(",", "")) * mult


def stocks(prev):
    out = {}
    today = datetime.date.today().isoformat()
    for key, url in (("coinbase", "https://stockanalysis.com/stocks/coin/"), ("gemini", "https://stockanalysis.com/stocks/gemi/")):
        try:
            out[key] = {"value": mcap_from_page(url), "as_of": today}
        except Exception as e:
            print("stock fail", key, e)
    return out


def news():
    seen, items = set(), []
    for q in NEWS_Q:
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": q + " when:60d", "hl": "en-US", "gl": "US", "ceid": "US:en"})
        try:
            root = ET.fromstring(fetch(url))
        except Exception as e:
            print("news fail", q, e)
            continue
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            if "backpack" not in title.lower() or title in seen:
                continue
            seen.add(title)
            try:
                dt = parsedate_to_datetime(it.findtext("pubDate")).astimezone(datetime.timezone.utc)
            except Exception:
                continue
            src = it.find("source")
            items.append({"title": title, "url": it.findtext("link"), "date": dt.strftime("%Y-%m-%d"),
                          "source": src.text if src is not None else ""})
    items.sort(key=lambda x: x["date"], reverse=True)
    return items[:15]


def watch(prev):
    old = {w["url"]: w for w in prev.get("watch", [])}
    out = []
    today = datetime.date.today().isoformat()
    for name, url in WATCH:
        o = old.get(url, {})
        try:
            body = fetch(url)
            text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", body.decode("utf-8", "ignore"), flags=re.S)
            text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))
            h = hashlib.sha256(text.encode()).hexdigest()[:16]
            changed = o.get("hash") and o["hash"] != h
            out.append({"name": name, "url": url, "hash": h, "ok": True, "checked": today,
                        "changed_at": today if changed else o.get("changed_at")})
        except Exception as e:
            print("watch fail", name, e)
            out.append({**{"name": name, "url": url}, **{k: o.get(k) for k in ("hash", "changed_at")}, "ok": False, "checked": today})
    return out


def main():
    prev = load_prev()
    d = dict(prev)
    d["milestones"] = json.load(open("data/auth-milestones.json", encoding="utf-8"))
    try:
        d["market"] = {**prev.get("market", {}), **cg_markets(prev)}
    except Exception as e:
        print("coingecko fail", e)
    try:
        s = stocks(prev)
        d["stocks"] = {**prev.get("stocks", {}), **s}
    except Exception as e:
        print("stocks fail", e)
    n = news()
    if n:
        d["news"] = n
    d["watch"] = watch(prev)
    d["updated"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    os.makedirs("data", exist_ok=True)
    json.dump(d, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("saved", OUT)


if __name__ == "__main__":
    main()
