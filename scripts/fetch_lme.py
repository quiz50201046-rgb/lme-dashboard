import json
import os
from datetime import datetime, timezone, timedelta
import requests

OUT_PATH = os.path.join("data", "lme_prices.json")
KST = timezone(timedelta(hours=9))

# Yahoo Finance 티커 매핑 (symbol, 단위환산배수)
# HG=F는 US$/lb 이므로 1 metric ton = 2204.62262 lbs 환산
YAHOO_SYMBOLS = {
    "Cu": [("HG=F", 2204.62262)],
    "Al": [("ALI=F", 1.0)],
    "Zn": [("ZNC=F", 1.0), ("ZN=F", 1.0)],
    "Pb": [("PBD=F", 1.0), ("PB=F", 1.0)],
    "Ni": [("NIK=F", 1.0), ("NI=F", 1.0)],
    "Sn": [("TIN=F", 1.0), ("SN=F", 1.0)],
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json",
}

def fetch_yahoo_history(symbol: str, multiplier: float, range_str: str = "1mo"):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range={range_str}"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        if resp.status_code != 200:
            return {}
        data = resp.json()
        result = data.get("chart", {}).get("result")
        if not result:
            return {}
        timestamps = result[0].get("timestamp", [])
        closes = result[0].get("indicators", {}).get("quote", [{}])[0].get("close", [])
        daily = {}
        for ts, close in zip(timestamps, closes):
            if close is not None and close > 0:
                dt_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y. %m. %d")
                daily[dt_str] = round(float(close) * multiplier, 2)
        return daily
    except Exception as e:
        print(f"[WARN] Failed {symbol}: {e}")
        return {}

def main():
    os.makedirs("data", exist_ok=True)
    existing = []
    if os.path.exists(OUT_PATH):
        try:
            with open(OUT_PATH, "r", encoding="utf-8") as f:
                existing = json.load(f).get("records", [])
        except Exception:
            existing = []

    by_date = {r["date"]: r for r in existing if "date" in r}

    # 각 금속별 시세 수집
    metal_series = {k: {} for k in YAHOO_SYMBOLS}
    for metal, candidates in YAHOO_SYMBOLS.items():
        for sym, mult in candidates:
            series = fetch_yahoo_history(sym, mult, range_str="1mo")
            if series:
                metal_series[metal] = series
                print(f"[OK] {metal} fetched from {sym}: {len(series)} days")
                break

    all_dates = sorted(set().union(*[s.keys() for s in metal_series.values()]))
    if not all_dates:
        raise RuntimeError("Yahoo Finance에서 시세 데이터를 가져오지 못했습니다.")

    # 직전 유효 가격 보정용 초기값
    last_known = {"Cu": 0.0, "Al": 0.0, "Zn": 0.0, "Pb": 0.0, "Ni": 0.0, "Sn": 0.0}
    if by_date:
        oldest_existing = sorted(by_date.values(), key=lambda x: x["date"])[-1]
        for k in last_known:
            if oldest_existing.get(k, 0) > 0:
                last_known[k] = oldest_existing[k]

    for d in all_dates:
        prev_row = by_date.get(d, {})
        row = {"date": d}
        for metal in ["Cu", "Al", "Zn", "Pb", "Ni", "Sn"]:
            val = metal_series[metal].get(d) or prev_row.get(metal) or last_known[metal]
            row[metal] = round(float(val), 2)
            if row[metal] > 0:
                last_known[metal] = row[metal]
        by_date[d] = row

    merged = sorted(by_date.values(), key=lambda x: x["date"], reverse=True)
    payload = {
        "updatedAt": datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"),
        "source": "Yahoo Finance (Global Metals Futures / LME Reference)",
        "unit": "US$/ton (Converted)",
        "records": merged,
    }
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Updated {len(merged)} rows. Latest: {merged[0]['date']} -> {merged[0]}")

if __name__ == "__main__":
    main()
