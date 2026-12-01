"""돈의 이동: 10년 일봉을 Yahoo Finance에서 받아 data/money-flow.json 으로 저장.
- 하루 1번 GitHub Actions 에서 실행 (Claude·내 PC 필요 없음)
- 일부 종목이 실패하면 이전 파일의 해당 종목을 그대로 유지
- 성공한 종목이 너무 적으면 파일을 건드리지 않음
"""
import json, os, sys, time, datetime, urllib.request

OUT = "data/money-flow.json"
# (id, 이름, 그룹, 야후 티커)
ASSETS = [
    ("BTC",  "비트코인",        "asset",  "BTC-USD"),
    ("GOLD", "금",              "asset",  "GC=F"),
    ("SILVER","은",             "asset",  "SI=F"),
    ("WTI",  "WTI 원유",        "asset",  "CL=F"),
    ("BRENT","브렌트유",        "asset",  "BZ=F"),
    ("NG",   "천연가스",        "asset",  "NG=F"),
    ("COPPER","구리",           "asset",  "HG=F"),
    ("ETH",  "이더리움",        "coin",   "ETH-USD"),
    ("SOL",  "솔라나",          "coin",   "SOL-USD"),
    ("XRP",  "리플",            "coin",   "XRP-USD"),
    ("BNB",  "BNB",             "coin",   "BNB-USD"),
    ("DOGE", "도지코인",        "coin",   "DOGE-USD"),
    ("ADA",  "카르다노",        "coin",   "ADA-USD"),
    ("SPY",  "S&P500 (SPY)",    "index",  "SPY"),
    ("XLK",  "기술 XLK",        "sector", "XLK"),
    ("XLF",  "금융 XLF",        "sector", "XLF"),
    ("XLV",  "헬스케어 XLV",    "sector", "XLV"),
    ("XLY",  "경기소비재 XLY",  "sector", "XLY"),
    ("XLP",  "필수소비재 XLP",  "sector", "XLP"),
    ("XLE",  "에너지 XLE",      "sector", "XLE"),
    ("XLI",  "산업재 XLI",      "sector", "XLI"),
    ("XLB",  "소재 XLB",        "sector", "XLB"),
    ("XLU",  "유틸리티 XLU",    "sector", "XLU"),
    ("XLRE", "부동산 XLRE",     "sector", "XLRE"),
    ("XLC",  "커뮤니케이션 XLC","sector", "XLC"),
]
MIN_OK = 12


def fetch(ticker):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=10y&interval=1d"
           % urllib.request.quote(ticker, safe=""))
    last = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:  # 재시도
            last = e
            time.sleep(2 * (i + 1))
    raise last


def parse(data):
    """야후 응답 -> (일수 리스트, 종가 리스트). 배당 포함 수정종가가 있으면 그것을 사용."""
    res = data["chart"]["result"][0]
    ts = res["timestamp"]
    q = res["indicators"]["quote"][0]["close"]
    adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose")
    close = adj if adj else q
    days, vals = [], []
    for t, c in zip(ts, close):
        if c is None:
            continue
        d = t // 86400
        if days and d == days[-1]:      # 같은 날 중복이면 마지막 값
            vals[-1] = round(c, 4)
            continue
        days.append(d)
        vals.append(round(c, 4))
    if len(days) < 200:
        raise ValueError("too few bars: %d" % len(days))
    return days, vals


def main():
    old = {}
    if os.path.exists(OUT):
        try:
            with open(OUT, encoding="utf-8") as f:
                old = {s["id"]: s for s in json.load(f).get("series", [])}
        except Exception:
            old = {}
    series, ok = [], 0
    for sid, name, grp, tk in ASSETS:
        try:
            days, vals = parse(fetch(tk))
            series.append({"id": sid, "name": name, "group": grp, "ticker": tk, "d": days, "c": vals})
            ok += 1
            print("ok  ", tk, len(days))
        except Exception as e:
            print("FAIL", tk, e, file=sys.stderr)
            if sid in old:
                series.append(old[sid])
    if ok < MIN_OK:
        sys.exit("성공 %d개 (<%d). 기존 파일 유지." % (ok, MIN_OK))
    out = {"updated": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ"), "series": series}
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print("saved", OUT, len(series), "series")


if __name__ == "__main__":
    main()
