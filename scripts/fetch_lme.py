import json
import os
import re
from datetime import datetime, timezone, timedelta
import requests
from bs4 import BeautifulSoup

NONFERROUS_URL = "https://www.nonferrous.or.kr/stats/?act=sub3"
WESTMETALL_URL = "https://www.westmetall.com/en/markdaten.php"
WESTMETALL_FIELDS = {
    "Cu": "LME_Cu_cash",
    "Al": "LME_Al_cash",
    "Zn": "LME_Zn_cash",
    "Pb": "LME_Pb_cash",
    "Ni": "LME_Ni_cash",
    "Sn": "LME_Sn_cash",
}
OVERVIEW_NAME_MAP = {
    "copper": "Cu",
    "aluminium": "Al",
    "aluminum": "Al",
    "zinc": "Zn",
    "lead": "Pb",
    "nickel": "Ni",
    "tin": "Sn",
}
MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}
METALS = ("Cu", "Al", "Zn", "Pb", "Ni", "Sn")
OUT_PATH = os.path.join("data", "lme_prices.json")
KST = timezone(timedelta(hours=9))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
}

def parse_num(val: str) -> float:
    cleaned = re.sub(r"[^0-9.-]", "", val or "")
    try:
        return round(float(cleaned), 1) if cleaned and cleaned not in ("-", ".", "-.") else 0.0
    except ValueError:
        return 0.0

def is_valid_row(row: dict) -> bool:
    return bool(row.get("date")) and all(isinstance(row.get(m), (int, float)) and row[m] > 0 for m in METALS)

def normalize_kr_date(raw: str) -> str:
    m = re.search(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", raw or "")
    if not m:
        return ""
    return f"{int(m.group(1)):04d}. {int(m.group(2)):02d}. {int(m.group(3)):02d}"

def normalize_en_date(raw: str) -> str:
    m = re.search(r"(\d{1,2})\.\s*([A-Za-z]+)\s+(\d{4})", raw or "")
    if not m:
        return ""
    mon = MONTHS.get(m.group(2).lower(), 0)
    if not mon:
        return ""
    return f"{int(m.group(3)):04d}. {mon:02d}. {int(m.group(1)):02d}"

def fetch_from_nonferrous() -> list:
    resp = requests.get(NONFERROUS_URL, headers=HEADERS, timeout=10)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding or "utf-8"
    soup = BeautifulSoup(resp.text, "html.parser")
    rows = []
    for tr in soup.find_all("tr"):
        cols = [c.get_text(strip=True) for c in tr.find_all(["td", "th"])]
        if len(cols) >= 7:
            d = normalize_kr_date(cols[0])
            if d:
                item = {
                    "date": d,
                    "Cu": parse_num(cols[1]),
                    "Al": parse_num(cols[2]),
                    "Zn": parse_num(cols[3]),
                    "Pb": parse_num(cols[4]),
                    "Ni": parse_num(cols[5]),
                    "Sn": parse_num(cols[6]),
                }
                if is_valid_row(item):
                    rows.append(item)
    return rows

def fetch_from_westmetall() -> list:
    by_date = {}
    for metal, field in WESTMETALL_FIELDS.items():
        resp = requests.get(f"{WESTMETALL_URL}?action=table&field={field}", headers=HEADERS, timeout=20)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for tr in soup.find_all("tr"):
            cols = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if len(cols) >= 2:
                d = normalize_en_date(cols[0])
                val = parse_num(cols[1])
                if d and val > 0:
                    by_date.setdefault(d, {"date": d})[metal] = val

    resp = requests.get(WESTMETALL_URL, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    for table in soup.find_all("table"):
        t_text = table.get_text(" ", strip=True)
        if "Copper" in t_text and ("Settlement" in t_text or "Kasse" in t_text):
            d = normalize_en_date(t_text)
            if not d:
                prev = table.find_previous(string=re.compile(r"\d{1,2}\.\s*[A-Za-z]+\s+\d{4}"))
                if prev:
                    d = normalize_en_date(str(prev))
            if d:
                for tr in table.find_all("tr"):
                    cols = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
                    if len(cols) >= 2:
                        m_key = OVERVIEW_NAME_MAP.get(cols[0].strip().lower())
                        val = parse_num(cols[1])
                        if m_key and val > 0:
                            by_date.setdefault(d, {"date": d})[m_key] = val
            break

    return [row for row in by_date.values() if is_valid_row(row)]

def main():
    os.makedirs("data", exist_ok=True)
    existing = []
    if os.path.exists(OUT_PATH):
        try:
            with open(OUT_PATH, "r", encoding="utf-8") as f:
                existing = [r for r in json.load(f).get("records", []) if is_valid_row(r)]
        except Exception:
            existing = []

    fetched = []
    try:
        fetched = fetch_from_nonferrous()
    except Exception:
        fetched = []

    if not fetched:
        fetched = fetch_from_westmetall()

    if not fetched:
        raise RuntimeError("LME 6대 품목 시세를 가져오지 못했습니다.")

    by_date = {r["date"]: r for r in existing}
    for r in fetched:
        by_date[r["date"]] = r

    merged = sorted(by_date.values(), key=lambda x: x["date"], reverse=True)[:60]
    payload = {
        "updatedAt": datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"),
        "source": NONFERROUS_URL,
        "unit": "US$/ton (Cash Seller & Settlement)",
        "records": merged,
    }
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Updated {len(merged)} valid 6-metal rows. Latest: {merged[0]['date']}")

if __name__ == "__main__":
    main()
