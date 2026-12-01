"""통계적 차익거래(페어 트레이딩) 스캐너.
- 국내 10쌍(pykrx, 실패 시 야후 .KS 대체) / 해외 10쌍(야후 수정종가) / 코인 20쌍(야후 -USD 일봉) 일봉 최근 2년
- 쌍마다: 로그가격 OLS(β) -> 스프레드 -> ADF, Engle-Granger 공적분, OU 반감기, 60일 z, 롤링상관, β 안정성
- 결과: data/pairs-kr.json, data/pairs-us.json, data/pairs-coin.json  (사이트 pairs.html 이 읽음)
- 사용법: python scripts/update_pairs.py [kr|us|coin|all]
- GitHub Actions 에서 하루 1번씩 실행. Claude·내 PC 필요 없음. 키·토큰 사용 없음.
- 데이터가 너무 많이 실패하면 기존 파일을 건드리지 않음.
"""
import datetime
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
import warnings

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore", category=FutureWarning)

# ---- 기준값 ------------------------------------------------------------
LOOKBACK_DAYS = 740          # 달력일 기준 약 2년
MIN_COMMON = 400             # 공통 거래일이 이보다 적으면 계산 제외
Z_WIN = 60                   # z-score·롤링상관 창
P_MAX = 0.05                 # 공적분 p-value 상한
HL_MIN, HL_MAX = 3.0, 30.0   # 반감기 허용 범위(일)
BETA_SHIFT_MAX = 0.20        # 전후반기 β 변화 허용(20%)
Z_ENTRY, Z_EXIT, Z_STOP = 2.0, 0.5, 3.5
CHART_DAYS = 500             # 차트용으로 저장할 최대 일수
MIN_OK_RATIO = 0.5           # 성공 쌍이 이 비율 미만이면 기존 파일 유지

# (이름A, 코드A, 이름B, 코드B, 숏 구현 메모)  — 국내 코드는 6자리 종목코드
KR_NOTE = "제도상 가능(2025.3.31 전면 재개). 개인은 증권사 대주 종목·물량 확인 필요"
KR_NOTE_PREF = "제도상 가능. 우선주는 대주 물량이 제한될 수 있어 증권사 확인 필요"
KR_PAIRS = [
    ("삼성전자", "005930", "SK하이닉스", "000660", KR_NOTE),
    ("삼성전자", "005930", "삼성전자우", "005935", KR_NOTE_PREF),
    ("현대차", "005380", "기아", "000270", KR_NOTE),
    ("KB금융", "105560", "신한지주", "055550", KR_NOTE),
    ("하나금융지주", "086790", "우리금융지주", "316140", KR_NOTE),
    ("POSCO홀딩스", "005490", "현대제철", "004020", KR_NOTE),
    ("NAVER", "035420", "카카오", "035720", KR_NOTE),
    ("LG화학", "051910", "삼성SDI", "006400", KR_NOTE),
    ("삼성화재", "000810", "DB손해보험", "005830", KR_NOTE),
    ("아모레퍼시픽", "090430", "LG생활건강", "051900", KR_NOTE),
]
US_PAIRS = [
    ("KO", "KO", "PEP", "PEP", ""),
    ("V", "V", "MA", "MA", ""),
    ("HD", "HD", "LOW", "LOW", ""),
    ("XOM", "XOM", "CVX", "CVX", ""),
    ("GS", "GS", "MS", "MS", ""),
    ("JPM", "JPM", "BAC", "BAC", ""),
    ("GOOGL", "GOOGL", "GOOG", "GOOG", ""),
    ("AMAT", "AMAT", "LRCX", "LRCX", ""),
    ("T", "T", "VZ", "VZ", ""),
    ("LMT", "LMT", "NOC", "NOC", ""),
]

# 코인 20쌍(야후 -USD 일봉, 24시간 거래라 주말 포함). 코드는 야후 티커.
COIN_NOTE = "선물·마진 거래소에서 숏 가능 여부·펀딩비 확인 필요"
COIN_PAIRS = [
    ("BTC", "BTC-USD", "ETH", "ETH-USD", COIN_NOTE),
    ("SOL", "SOL-USD", "AVAX", "AVAX-USD", COIN_NOTE),
    ("XRP", "XRP-USD", "XLM", "XLM-USD", COIN_NOTE),
    ("ADA", "ADA-USD", "DOT", "DOT-USD", COIN_NOTE),
    ("LTC", "LTC-USD", "BCH", "BCH-USD", COIN_NOTE),
    ("DOGE", "DOGE-USD", "SHIB", "SHIB-USD", COIN_NOTE),
    ("LINK", "LINK-USD", "AAVE", "AAVE-USD", COIN_NOTE),
    ("ATOM", "ATOM-USD", "NEAR", "NEAR-USD", COIN_NOTE),
    ("ETC", "ETC-USD", "XMR", "XMR-USD", COIN_NOTE),
    ("FIL", "FIL-USD", "ICP", "ICP-USD", COIN_NOTE),
    ("ALGO", "ALGO-USD", "HBAR", "HBAR-USD", COIN_NOTE),
    ("VET", "VET-USD", "XTZ", "XTZ-USD", COIN_NOTE),
    ("TRX", "TRX-USD", "BNB", "BNB-USD", COIN_NOTE),
    ("UNI", "UNI7083-USD", "MKR", "MKR-USD", COIN_NOTE),
    ("CRV", "CRV-USD", "LDO", "LDO-USD", COIN_NOTE),
    ("APT", "APT21794-USD", "SUI", "SUI20947-USD", COIN_NOTE),
    ("OP", "OP11840-USD", "ARB", "ARB11841-USD", COIN_NOTE),
    ("ETH", "ETH-USD", "SOL", "SOL-USD", COIN_NOTE),
    ("BNB", "BNB-USD", "ETH", "ETH-USD", COIN_NOTE),
    ("INJ", "INJ-USD", "NEAR", "NEAR-USD", COIN_NOTE),
]


# ---- 데이터 수집 --------------------------------------------------------
def _yahoo_series(ticker):
    """야후 chart API -> pandas Series(수정종가, 날짜 인덱스). 기존 스크립트와 같은 방식."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=2y&interval=1d"
           % urllib.parse.quote(ticker, safe=""))
    last = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            res = data["chart"]["result"][0]
            ts = res["timestamp"]
            q = res["indicators"]["quote"][0]["close"]
            adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose")
            close = adj if adj else q
            idx, vals = [], []
            for t, c in zip(ts, close):
                if c is None or not (c > 0):
                    continue
                idx.append(datetime.datetime.fromtimestamp(t, datetime.timezone.utc).date())
                vals.append(float(c))
            if not vals:
                raise ValueError("empty")
            s = pd.Series(vals, index=pd.to_datetime(idx))
            return s[~s.index.duplicated(keep="last")].sort_index()
        except Exception as e:
            last = e
            time.sleep(2 * (i + 1))
    raise last


def _pykrx_series(code):
    from pykrx import stock  # 국내 수정주가(adjusted=True 기본)
    end = datetime.date.today()
    start = end - datetime.timedelta(days=LOOKBACK_DAYS)
    df = stock.get_market_ohlcv_by_date(start.strftime("%Y%m%d"), end.strftime("%Y%m%d"), code)
    if df is None or len(df) == 0:
        raise ValueError("pykrx empty")
    s = df["종가"].astype(float)
    s = s[s > 0]
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


_cache = {}


def get_series(market, code):
    """(Series, 출처이름). 국내는 pykrx 우선, 실패하면 야후(.KS)로 대체."""
    key = (market, code)
    if key in _cache:
        return _cache[key]
    if market == "kr":
        try:
            out = (_pykrx_series(code), "pykrx")
        except Exception as e:
            print("  pykrx 실패 %s: %s -> 야후 대체" % (code, str(e)[:80]))
            out = (_yahoo_series(code + ".KS"), "yahoo")
    else:
        out = (_yahoo_series(code), "yahoo")
    _cache[key] = out
    return out


# ---- 계산 ---------------------------------------------------------------
def ols(y, x):
    X = np.column_stack([np.ones(len(x)), x])
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    return float(coef[0]), float(coef[1])


def half_life(spread):
    """AR(1) 로 OU 반감기(일). 평균회귀가 아니면 None, 너무 빠르면 0."""
    s = np.asarray(spread, dtype=float)
    a, phi = ols(s[1:], s[:-1])
    if phi >= 1.0:
        return None
    if phi <= 0.0:
        return 0.0
    return float(-math.log(2) / math.log(phi))


def _px(v):
    """차트 저장용 가격 반올림. 1 이상은 소수 2자리, 1 미만(SHIB 등)은 유효숫자 6자리."""
    v = float(v)
    return round(v, 2) if v >= 1 else float("%.6g" % v)


def analyze(name_a, code_a, name_b, code_b, sa, sb):
    from statsmodels.tsa.stattools import adfuller, coint

    df = pd.concat([sa.rename("a"), sb.rename("b")], axis=1, join="inner").dropna()
    if len(df) < MIN_COMMON:
        raise ValueError("공통 거래일 부족(%d일)" % len(df))
    la, lb = np.log(df["a"].values), np.log(df["b"].values)

    alpha, beta = ols(la, lb)
    spread = la - beta * lb
    adf_p = float(adfuller(spread, autolag="AIC")[1])
    eg_p = float(coint(la, lb, trend="c", autolag="aic")[1])
    hl = half_life(spread)

    sp = pd.Series(spread, index=df.index)
    mu = sp.rolling(Z_WIN).mean()
    sd = sp.rolling(Z_WIN).std(ddof=1)
    z = (sp - mu) / sd
    z_now = float(z.iloc[-1])

    ret = np.log(df).diff()
    corr60 = float(ret["a"].rolling(Z_WIN).corr(ret["b"]).iloc[-1])

    n1 = 252
    _, b1 = ols(la[:n1], lb[:n1])
    _, b2 = ols(la[-n1:], lb[-n1:])
    shift = abs(b2 - b1) / abs(b1) if b1 != 0 else float("inf")

    for v in (beta, adf_p, eg_p, z_now, corr60, b1, b2, shift):
        if not np.isfinite(v):
            raise ValueError("계산값이 유효하지 않음")

    reasons = []
    if not (beta > 0 and b1 > 0 and b2 > 0):
        reasons.append("β가 0 이하(전·후반 포함)")
    if not (eg_p < P_MAX):
        reasons.append("공적분 p≥%.2f" % P_MAX)
    if hl is None or not (HL_MIN <= hl <= HL_MAX):
        reasons.append("반감기 범위 밖(%s)" % ("없음" if hl is None else "%.1f일" % hl))
    if not (shift < BETA_SHIFT_MAX):
        reasons.append("β 변동 %.0f%%" % (shift * 100))
    candidate = not reasons

    if not candidate:
        signal = "excluded"
    elif abs(z_now) >= Z_STOP:
        signal = "stop_zone"         # 손절선 이상 = 신규 진입 보류
    elif z_now >= Z_ENTRY:
        signal = "short_a_long_b"    # 스프레드 높음: A 비쌈
    elif z_now <= -Z_ENTRY:
        signal = "long_a_short_b"    # 스프레드 낮음: A 쌈
    else:
        signal = "wait"

    tail = df.iloc[-CHART_DAYS:]
    ztail = z.iloc[-CHART_DAYS:]
    chart = {
        "d": [d.strftime("%Y-%m-%d") for d in tail.index],
        "a": [_px(v) for v in tail["a"]],
        "b": [_px(v) for v in tail["b"]],
        "z": [None if (v is None or not np.isfinite(v)) else round(float(v), 3) for v in ztail],
    }
    return {
        "ok": True,
        "a": {"name": name_a, "code": code_a},
        "b": {"name": name_b, "code": code_b},
        "n": int(len(df)),
        "asof": df.index[-1].strftime("%Y-%m-%d"),
        "beta": round(beta, 4),
        "beta_first": round(b1, 4),
        "beta_last": round(b2, 4),
        "beta_shift": round(float(shift), 4),
        "eg_p": round(eg_p, 4),
        "adf_p": round(adf_p, 4),
        "half_life": None if hl is None else round(hl, 1),
        "z": round(z_now, 2),
        "corr60": round(corr60, 3),
        "candidate": candidate,
        "reasons": reasons,
        "signal": signal,
        "chart": chart,
    }


def run_market(market):
    pairs = {"kr": KR_PAIRS, "us": US_PAIRS, "coin": COIN_PAIRS}[market]
    out_pairs, sources, ok_n = [], set(), 0
    for na, ca, nb, cb, note in pairs:
        print("[%s] %s - %s" % (market, na, nb))
        try:
            sa, srca = get_series(market, ca)
            sb, srcb = get_series(market, cb)
            sources.update([srca, srcb])
            r = analyze(na, ca, nb, cb, sa, sb)
            ok_n += 1
        except Exception as e:
            print("  실패:", str(e)[:120])
            r = {"ok": False, "a": {"name": na, "code": ca}, "b": {"name": nb, "code": cb},
                 "error": str(e)[:120], "signal": "error", "candidate": False, "reasons": []}
        r["short_note"] = note
        out_pairs.append(r)
    return {
        "market": market,
        "updated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "+".join(sorted(sources)) or "-",
        "params": {"z_win": Z_WIN, "p_max": P_MAX, "hl": [HL_MIN, HL_MAX],
                   "beta_shift_max": BETA_SHIFT_MAX, "entry": Z_ENTRY, "exit": Z_EXIT, "stop": Z_STOP},
        "pairs": out_pairs,
    }, ok_n, len(pairs)


def main():
    arg = (sys.argv[1] if len(sys.argv) > 1 else "all").lower()
    markets = ["kr", "us", "coin"] if arg == "all" else [arg]
    os.makedirs("data", exist_ok=True)
    failed = False
    for m in markets:
        if m not in ("kr", "us", "coin"):
            print("사용법: update_pairs.py [kr|us|coin|all]")
            sys.exit(2)
        result, ok_n, total = run_market(m)
        if ok_n / float(total) < MIN_OK_RATIO:
            print("[%s] 성공 %d/%d - 너무 적어서 기존 파일 유지" % (m, ok_n, total))
            failed = True
            continue
        path = "data/pairs-%s.json" % m
        with open(path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        print("[%s] saved %s (%d/%d)" % (m, path, ok_n, total))
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
