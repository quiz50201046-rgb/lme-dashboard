import json
import os
import re
import time
from datetime import datetime, timezone, timedelta
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from bs4 import BeautifulSoup
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

URL = "https://www.nonferrous.or.kr/stats/?act=sub3"
OUT_PATH = os.path.join("data", "lme_prices.json")
KST = timezone(timedelta(hours=9))

def parse_num(val: str) -> float:
    cleaned = re.sub(r"[^0-9.-]", "", val or "")
    return float(cleaned) if cleaned else 0.0

def normalize_date(raw: str) -> str:
    m = re.search(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", raw)
    if not m:
        return ""
    return f"{int(m.group(1)):04d}. {int(m.group(2)):02d}. {int(m.group(3)):02d}"

def create_session():
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=2,
        status_forcelist=[429, 500, 502, 503, 504],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session

def fetch_latest_rows():
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": "https://www.nonferrous.or.kr/",
        "Connection": "keep-alive",
    }
    session = create_session()
    resp = session.get(URL, headers=headers, timeout=(15, 45), verify=False)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding or "utf-8"
    soup = BeautifulSoup(resp.text, "html.parser")

    records = []
    for tr in soup.find_all("tr"):
        cols = [c.get_text(strip=True) for c in tr.find_all(["td", "th"])]
        if len(cols) >= 7:
            date_str = normalize_date(cols[0])
            if date_str:
                records.append({
                    "date": date_str,
                    "Cu": parse_num(cols[1]),
                    "Al": parse_num(cols[2]),
                    "Zn": parse_num(cols[3]),
                    "Pb": parse_num(cols[4]),
                    "Ni": parse_num(cols[5]),
                    "Sn": parse_num(cols[6]),
                })
    return records

def main():
    os.makedirs("data", exist_ok=True)
    existing = []
    if os.path.exists(OUT_PATH):
        try:
            with open(OUT_PATH, "r", encoding="utf-8") as f:
                existing = json.load(f).get("records", [])
        except Exception:
            existing = []

    fetched = fetch_latest_rows()
    if not fetched:
        raise RuntimeError("LME 시세 테이블을 찾지 못했습니다.")

    by_date = {r["date"]: r for r in existing if "date" in r}
    for r in fetched:
        by_date[r["date"]] = r

    merged = sorted(by_date.values(), key=lambda x: x["date"], reverse=True)
    payload = {
        "updatedAt": datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"),
        "source": URL,
        "unit": "US$/ton (Cash Seller & Settlement)",
        "records": merged,
    }
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Updated {len(merged)} rows. Latest: {merged[0]['date']}")

if __name__ == "__main__":
    main()
