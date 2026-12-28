import json
import os
import re
from datetime import datetime, timezone, timedelta
import requests
from bs4 import BeautifulSoup

NONFERROUS_URL = "https://www.nonferrous.or.kr/stats/?act=sub3"
WESTMETALL_URL = "https://www.westmetall.com/en/markdaten.php"
FTMERCATI_URL = "https://www.ftmercati.com/en/index.html"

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
FTMERCATI_PATTERNS = {
    "Cu": r"Copper\s+CU\b[^$]{0,40}\$/TON\s*([0-9,]+(?:\.\d+)?)",
    "Al": r"Aluminium\s+AL\b[^$]{0,40}\$/TON\s*([0-9,]+(?:\.\d+)?)",
    "Zn": r"Zinc\s+ZN\b[^$]{0,40}\$/TON\s*([0-9,]+(?:\.\d+)?)",
    "Pb": r"Lead\s+PB\b[^$]{0,40}\$/TON\s*([0-9,]+(?:\.\d+)?)",
    "Ni": r"Nickel\s+NI\b[^$]{0,40}\$/TON\s*([0-9,]+(?:\.\d+)?)",
    "Sn": r"Tin\s+SN\b[^$]{0,40}\$/TON\s*([0-9,]+(?:\.\d+)?)",
}
FTMERCATI_CARD_PATTERNS = {
    "Cu": r"Copper\s+[▲▼\-][^U]{0,80}?[A-Za-z]+\s+\d{1,2},\s*20\d{2}\s*[▲▼\-]?\s*([0-9,]+(?:\.\d+)?)\s*USD/t",
    "Al": r"Aluminium\s+[▲▼\-][^U]{0,80}?[A-Za-z]+\s+\d{1,2},\s*20\d{2}\s*[▲▼\-]?\s*([0-9,]+(?:\.\d+)?)\s*USD/t",
    "Zn": r"Zinc\s+[▲▼\-][^U]{0,80}?[A-Za-z]+\s+\d{1,2},\s*20\d{2}\s*[▲▼\-]?\s*([0-9,]+(?:\.\d+)?)\s*USD/t",
    "Pb": r"Lead\s+[▲▼\-][^U]{0,80}?[A-Za-z]+\s+\d{1,2},\s*20\d{2}\s*[▲▼\-]?\s*([0-9,]+(?:\.\d+)?)\s*USD/t",
    "Ni": r"Nickel\s+[▲▼\-][^U]{0,80}?[A-Za-z]+\s+\d{1,2},\s*20\d{2}\s*[▲▼\-]?\s*([0-9,]+(?:\.\d+)?)\s*USD/t",
    "Sn": r"Tin\s+[▲▼\-][^U]{0,80}?[A-Za-z]+\s+\d{1,2},\s*20\d{2}\s*[▲▼\-]?\s*([0-9,]+(?:\.\d+)?)\s*USD/t",
}
MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}
METALS = ("Cu", "Al", "Zn", "Pb", "Ni", "Sn")
VALID_BOUNDS = {
    "Cu": (3000.0, 50000.0),
    "Al": (1000.0, 15000.0),
    "Zn": (1000.0, 15000.0),
    "Pb": (800.0, 10000.0),
    "Ni": (5000.0, 100000.0),
    "Sn": (10000.0, 150000.0),
}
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
    d = row.get("date", "")
    if not re.match(r"^\d{4}\. \d{2}\. \d{2}$", d):
        return False
    max_date = (datetime.now(KST) + timedelta(days=1)).strftime("%Y. %m. %d")
    if d > max_date:
        return False
    for m in METALS:
        v = row.get(m)
        lo, hi = VALID_BOUNDS[m]
        if not isinstance(v, (int, float)) or not (lo <= float(v) <= hi):
            return False
    return True


def normalize_kr_date(raw: str) -> str:
    m = re.search(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", raw or "")
    if not m:
        return ""
    y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (2000 <= y <= 2100 and 1 <= mo <= 12 and 1 <= da <= 31):
        return ""
    return f"{y:04d}. {mo:02d}. {da:02d}"


def normalize_en_date(raw: str) -> str:
    m = re.search(r"(\d{1,2})\.\s*([A-Za-z]+)\s+(\d{4})", raw or "")
    if not m:
        return ""
    mon = MONTHS.get(m.group(2).lower(), 0)
    da = int(m.group(1))
    y = int(m.group(3))
    if not (mon and 1 <= da <= 31 and 2000 <= y <= 2100):
        return ""
    return f"{y:04d}. {mon:02d}. {da:02d}"


def match_overview_metal(raw_label: str) -> str:
    s = (raw_label or "").strip().lower()
    if "alloy" in s or "nasaac" in s:
        return ""
    for k, sym in OVERVIEW_NAME_MAP.items():
        if s == k or s.startswith(k + " "):
            return sym
    return ""


def extract_ftmercati_date(text: str) -> str:
    m_iso = re.search(r"(20\d{2})-(\d{2})-(\d{2})\s*LME\s*CU", text or "")
    if m_iso:
        y, mo, da = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if 2000 <= y <= 2100 and 1 <= mo <= 12 and 1 <= da <= 31:
            return f"{y:04d}. {mo:02d}. {da:02d}"
    for pat in (
        r"EUR/t\s*([A-Za-z]+)\s+(\d{1,2}),\s*(20\d{2})",
        r"LME\s+([A-Za-z]+)\s+(\d{1,2}),\s*(20\d{2})",
    ):
        m_us = re.search(pat, text or "")
        if m_us:
            mon = MONTHS.get(m_us.group(1).lower(), 0)
            da, y = int(m_us.group(2)), int(m_us.group(3))
            if mon and 1 <= da <= 31 and 2000 <= y <= 2100:
                return f"{y:04d}. {mon:02d}. {da:02d}"
    return ""


def fetch_from_ftmercati() -> list:
    try:
        resp = requests.get(FTMERCATI_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        text = soup.get_text(" ", strip=True)
        d = extract_ftmercati_date(text)
        if not d:
            print("[ftmercati] date not found")
            return []
        row = {"date": d}
        for metal, pat in FTMERCATI_PATTERNS.items():
            m = re.search(pat, text)
            if not m:
                m = re.search(FTMERCATI_CARD_PATTERNS[metal], text)
            if m:
                row[metal] = parse_num(m.group(1))
        if is_valid_row(row):
            print(f"[ftmercati] OK: 1 row (latest: {d})")
            return [row]
        print(f"[ftmercati] incomplete row: {row}")
        return []
    except Exception as exc:
        print(f"[ftmercati] warning: {exc}")
        return []


def fetch_from_nonferrous() -> list:
    try:
        resp = requests.get(NONFERROUS_URL, headers=HEADERS, timeout=6)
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
        if rows:
            latest = sorted(rows, key=lambda x: x["date"], reverse=True)[0]["date"]
            print(f"[nonferrous] OK: {len(rows)} rows (latest: {latest})")
        return rows
    except Exception as exc:
        print(f"[nonferrous] skipped: {exc}")
        return []


def fetch_from_westmetall() -> list:
    by_date = {}
    for metal, field in WESTMETALL_FIELDS.items():
        try:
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
        except Exception as exc:
            print(f"[westmetall-{metal}] warning: {exc}")

    try:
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
                            m_key = match_overview_metal(cols[0])
                            val = parse_num(cols[1])
                            if m_key and val > 0:
                                by_date.setdefault(d, {"date": d})[m_key] = val
                break
    except Exception as exc:
        print(f"[westmetall-overview] warning: {exc}")

    rows = [row for row in by_date.values() if is_valid_row(row)]
    if rows:
        latest = sorted(rows, key=lambda x: x["date"], reverse=True)[0]["date"]
        print(f"[westmetall] OK: {len(rows)} rows (latest: {latest})")
    return rows


def main():
    os.makedirs("data", exist_ok=True)
    existing = []
    if os.path.exists(OUT_PATH):
        try:
            with open(OUT_PATH, "r", encoding="utf-8") as f:
                existing = [r for r in json.load(f).get("records", []) if is_valid_row(r)]
        except Exception:
            existing = []

    ft_rows = fetch_from_ftmercati()
    west_rows = fetch_from_westmetall()
    nf_rows = fetch_from_nonferrous()

    if not ft_rows and not west_rows and not nf_rows:
        raise RuntimeError("LME 6대 품목 시세를 가져오지 못했습니다.")

    by_date = {r["date"]: r for r in existing}
    for r in ft_rows:
        by_date[r["date"]] = r
    for r in west_rows:
        by_date[r["date"]] = r
    for r in nf_rows:
        by_date[r["date"]] = r

    merged = sorted(by_date.values(), key=lambda x: x["date"], reverse=True)[:60]
    force_update = os.environ.get("FORCE_UPDATE", "") == "1"

    if merged == existing and not force_update:
        latest_str = merged[0]["date"] if merged else "none"
        print(f"No changes in LME records (latest: {latest_str}).")
        return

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
