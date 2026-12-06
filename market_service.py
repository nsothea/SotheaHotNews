#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Market & Weather Live Financial Service for Sothea Hot News
- Fetches real-time live market indicators:
  1. Phnom Penh Weather (Open-Meteo API)
  2. USD to KHR Exchange Rate (Open Exchange Rates API)
  3. World Gold Spot Price (GC=F / XAU)
  4. World Brent Crude Oil Price (BZ=F)
- Implements 30-minute caching to ensure 0ms page loads and resilience against network timeouts.
"""

import os
import sys
import re
import json
import time
import datetime
from datetime import timezone, timedelta
import urllib.request
import threading
import requests

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
CACHE_FILE = os.path.join(BASE_DIR, "market_data_cache.json")
CACHE_TTL_SECONDS = 1800  # 30 minutes

_cache_lock = threading.Lock()

KH_DIGITS = {'0':'០', '1':'១', '2':'២', '3':'៣', '4':'៤', '5':'៥', '6':'៦', '7':'៧', '8':'៨', '9':'៩'}
KH_MONTHS = ['', 'មករា', 'កុម្ភៈ', 'មីនា', 'មេសា', 'ឧសភា', 'មិថុនា', 'កក្កដា', 'សីហា', 'កញ្ញា', 'តុលា', 'វិច្ឆិកា', 'ធ្នូ']

def to_kh_digits(num_str: str) -> str:
    return "".join(KH_DIGITS.get(c, c) for c in str(num_str))

def format_khmer_timestamp(ts: float) -> str:
    try:
        # Cambodia is UTC+7
        tz_kh = timezone(timedelta(hours=7))
        dt = datetime.datetime.fromtimestamp(ts, tz=tz_kh)
        day = to_kh_digits(dt.day)
        month = KH_MONTHS[dt.month] if 1 <= dt.month <= 12 else ''
        year = to_kh_digits(dt.year)
        
        hour = dt.hour
        am_pm = 'ព្រឹក' if hour < 12 else 'រសៀល' if hour < 18 else 'យប់'
        h12 = hour if 1 <= hour <= 12 else (hour - 12 if hour > 12 else 12)
        hour_str = to_kh_digits(f"{h12:02d}")
        min_str = to_kh_digits(f"{dt.minute:02d}")
        
        return f"{day} {month} {year} ម៉ោង {hour_str}:{min_str} {am_pm}"
    except Exception:
        return "ទើបធ្វើបច្ចុប្បន្នភាព"

def format_khr_price(amount: int) -> str:
    return to_kh_digits(f"{int(amount):,}")


def build_cambodia_fuel_payload(
    regular_92: int,
    diesel: int,
    effective_period: str = "០១ ដល់ ១១ ធ្នូ ២០២៦",
    effective_from: str = "2026-12-01",
    effective_to: str = "2026-12-11",
    source_url: str = "https://moc.gov.kh/kh/news/4820",
    notice_image: str = "https://s2.moc.gov.kh/mocspace/mocspace_1796101617212.jpg",
) -> dict:
    reg = int(regular_92)
    dsl = int(diesel)
    reg_kh = format_khr_price(reg)
    dsl_kh = format_khr_price(dsl)
    return {
        "status": "success",
        "effective_period": effective_period,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "source": "ក្រសួងពាណិជ្ជកម្ម (Ministry of Commerce)",
        "source_full": "សេចក្តីជូនដំណឹងស្តីពីថ្លៃលក់រាយប្រេងឥន្ធនៈនៅតាមស្ថានីយ (ក្រសួងពាណិជ្ជកម្ម)",
        "source_url": source_url,
        "notice_image": notice_image,
        "regulated_ceiling": {
            "regular_92": reg,
            "regular_display": f"{reg_kh} ៛/លីត្រ",
            "diesel": dsl,
            "diesel_display": f"{dsl_kh} ៛/លីត្រ",
        },
        "brands": [
            {
                "id": "caltex",
                "name": "Caltex (Chevron)",
                "country": "🇺🇸 សហរដ្ឋអាមេរិក",
                "badge": "Chevron",
                "brand_color": "#e11d48",
                "tagline": "រូបមន្ត Techron® Cleans Injectors",
                "regular_92": f"{reg_kh} ៛",
                "super_95": f"{format_khr_price(reg + 900)} ៛",
                "diesel": f"{dsl_kh} ៛",
                "specialty": "Techron® Gold (ជួយលាងកម្ទេចកំបោរ និងការពារការកកិត)",
            },
            {
                "id": "total",
                "name": "TotalEnergies",
                "country": "🇫🇷 បារាំង",
                "badge": "France",
                "brand_color": "#2563eb",
                "tagline": "រូបមន្ត Excellium™ Anti-friction",
                "regular_92": f"{reg_kh} ៛",
                "super_95": f"{format_khr_price(reg + 930)} ៛",
                "diesel": f"{dsl_kh} ៛",
                "specialty": "Excellium™ (ជួយការពារច្រែះ និងសន្សំសំចៃប្រេងបានល្អ)",
            },
            {
                "id": "tela",
                "name": "Kampuchea Tela",
                "country": "🇰🇭 កម្ពុជា",
                "badge": "Cambodia",
                "brand_color": "#059669",
                "tagline": "ស្តង់ដារជាតិកម្ពុជា Super 95 & Regular 92",
                "regular_92": f"{reg_kh} ៛",
                "super_95": f"{format_khr_price(reg + 800)} ៛",
                "diesel": f"{dsl_kh} ៛",
                "specialty": "បណ្តាញស្ថានីយធំទូលាយច្រើនបំផុតទូទាំងប្រទេសកម្ពុជា",
            },
        ],
    }


DEFAULT_DATA = {
    "status": "success",
    "is_live": True,
    "weather": {
        "city": "រាជធានីភ្នំពេញ",
        "temp": 28,
        "temp_display": "28°C",
        "condition": "ពពកតិចតួច",
        "icon": "🌤️"
    },
    "exchange": {
        "currency": "USD/KHR",
        "rate": 4081,
        "display": "4,081 ៛"
    },
    "gold": {
        "asset": "មាស (Gold Spot)",
        "price": 3783.3,
        "display": "$3,783"
    },
    "oil": {
        "asset": "ប្រេង (Brent Crude)",
        "price": 91.63,
        "display": "$91.63"
    },
    "cambodia_fuel": build_cambodia_fuel_payload(3800, 4650),
    "updated_at": time.time(),
    "updated_at_kh": format_khmer_timestamp(time.time()),
    "source_notes": "Live API: Open-Meteo, Global FX, World Commodities & MoC Fuel"
}

def load_cached_data() -> dict:
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if "cambodia_fuel" not in data:
                    data["cambodia_fuel"] = DEFAULT_DATA["cambodia_fuel"]
                return data
        except Exception as e:
            print(f"[!] Warning reading market cache: {e}")
    return DEFAULT_DATA.copy()

def save_cached_data(data: dict):
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[!] Warning saving market cache: {e}")

def fetch_weather() -> dict:
    url = "https://api.open-meteo.com/v1/forecast?latitude=11.5564&longitude=104.9282&current_weather=true"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=4.5) as r:
        payload = json.loads(r.read().decode("utf-8"))
        cur = payload.get("current_weather", {})
        temp = round(cur.get("temperature", 28))
        wcode = cur.get("weathercode", 0)
        
        icon = "☀️"
        cond = "មេឃស្រឡះ"
        if wcode in [1, 2, 3]:
            icon = "🌤️"
            cond = "ពពកតិចតួច"
        elif wcode in [45, 48]:
            icon = "🌫️"
            cond = "ចុះអ័ព្ទ"
        elif wcode in [51, 53, 55, 61, 63, 65, 80, 81, 82]:
            icon = "🌧️"
            cond = "មានភ្លៀង"
        elif wcode >= 95:
            icon = "⛈️"
            cond = "ផ្គររន្ទះ"
            
        return {
            "city": "រាជធានីភ្នំពេញ",
            "temp": temp,
            "temp_display": f"{temp}°C",
            "condition": cond,
            "icon": icon
        }

def fetch_exchange_rate() -> dict:
    url = "https://open.er-api.com/v6/latest/USD"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=4.5) as r:
        payload = json.loads(r.read().decode("utf-8"))
        rate = round(payload.get("rates", {}).get("KHR", 4068))
        return {
            "currency": "USD/KHR",
            "rate": rate,
            "display": f"{rate:,.0f} ៛"
        }

def fetch_gold_price() -> dict:
    url = "https://query1.finance.yahoo.com/v8/finance/chart/GC=F?interval=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=4.5) as r:
        payload = json.loads(r.read().decode("utf-8"))
        meta = payload["chart"]["result"][0]["meta"]
        price = meta.get("regularMarketPrice") or meta.get("chartPreviousClose")
        if price:
            p_val = round(float(price), 1)
            return {
                "asset": "មាស (Gold Spot)",
                "price": p_val,
                "display": f"${p_val:,.0f}"
            }
    raise ValueError("Gold price not found in payload")

def fetch_oil_price() -> dict:
    url = "https://query1.finance.yahoo.com/v8/finance/chart/BZ=F?interval=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=4.5) as r:
        payload = json.loads(r.read().decode("utf-8"))
        meta = payload["chart"]["result"][0]["meta"]
        price = meta.get("regularMarketPrice") or meta.get("chartPreviousClose")
        if price:
            p_val = round(float(price), 2)
            return {
                "asset": "ប្រេង (Brent Crude)",
                "price": p_val,
                "display": f"${p_val:,.2f}"
            }
    raise ValueError("Oil price not found in payload")

EN_MONTHS = {
    'january': 1, 'february': 2, 'march': 3, 'april': 4, 'may': 5, 'june': 6,
    'july': 7, 'august': 8, 'september': 9, 'october': 10, 'november': 11, 'december': 12
}


def _parse_moc_dates(name_en: str, name_kh: str):
    """Parses MoC announcement title into (effective_period_kh, effective_from_iso, effective_to_iso)."""
    eff_period = ""
    eff_from = ""
    eff_to = ""
    try:
        # e.g. "...from 1 PM on December 1 to December 11, 2026." or "...November 21 to December 1, 2026."
        m = re.search(
            r'([A-Za-z]+)\s+(\d{1,2})(?:,\s*(\d{4}))?\s+to\s+([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})',
            name_en or "",
            re.I,
        )
        if m:
            m1_name, d1, y1, m2_name, d2, y2 = m.groups()
            m1 = EN_MONTHS.get(m1_name.lower())
            m2 = EN_MONTHS.get(m2_name.lower())
            yr2 = int(y2)
            yr1 = int(y1) if y1 else (yr2 - 1 if m1 and m2 and m1 > m2 else yr2)
            if m1 and m2:
                eff_from = f"{yr1:04d}-{m1:02d}-{int(d1):02d}"
                eff_to = f"{yr2:04d}-{m2:02d}-{int(d2):02d}"
                if m1 == m2 and yr1 == yr2:
                    eff_period = f"{to_kh_digits(f'{int(d1):02d}')} ដល់ {to_kh_digits(f'{int(d2):02d}')} {KH_MONTHS[m2]} {to_kh_digits(yr2)}"
                else:
                    eff_period = f"{to_kh_digits(f'{int(d1):02d}')} {KH_MONTHS[m1]} ដល់ {to_kh_digits(f'{int(d2):02d}')} {KH_MONTHS[m2]} {to_kh_digits(yr2)}"
    except Exception:
        pass
    if not eff_period and name_kh:
        eff_period = name_kh.split("ថ្ងៃទី", 1)[-1].strip() if "ថ្ងៃទី" in name_kh else name_kh
    return eff_period, eff_from, eff_to


def _extract_prices_via_gemini_vision(img_url: str):
    """Uses Gemini Vision OCR on official MoC notice image when GEMINI_API_KEY is available."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key or not img_url:
        return None, None
    try:
        from google import genai
        from google.genai import types
        img_resp = requests.get(img_url, timeout=8, verify=False, headers={"User-Agent": "Mozilla/5.0"})
        if img_resp.status_code != 200 or len(img_resp.content) < 2000:
            return None, None
        mime = img_resp.headers.get("Content-Type", "image/jpeg").split(";")[0]
        client = genai.Client(api_key=api_key)
        prompt = (
            "Read the retail fuel prices in KHR/liter from this Cambodia Ministry of Commerce notice. "
            "Return ONLY valid JSON: {\"regular_92\": <int>, \"diesel\": <int>}. "
            "Use the effective price column (final retail price for EA92 regular gasoline and diesel)."
        )
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[prompt, types.Part.from_bytes(data=img_resp.content, mime_type=mime)],
        )
        txt = (resp.text or "").strip()
        m_json = re.search(r'\{[^}]+\}', txt)
        if m_json:
            parsed = json.loads(m_json.group(0))
            reg = int(parsed.get("regular_92", 0))
            dsl = int(parsed.get("diesel", 0))
            if 2500 <= reg <= 7500 and 2500 <= dsl <= 7500:
                return reg, dsl
    except Exception as e:
        print(f"[!] MoC Vision OCR fallback skipped: {e}")
    return None, None


def _extract_prices_from_khmer_times():
    """Fetches newest Cambodia Ministry of Commerce retail fuel prices from Khmer Times articles."""
    headers = {"User-Agent": "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"}
    from bs4 import BeautifulSoup
    candidates = []
    for search_url in [
        "https://www.khmertimeskh.com/?s=retail+fuel+prices",
        "https://www.khmertimeskh.com/?s=fuel+prices+drop+in+cambodia",
    ]:
        try:
            r = requests.get(search_url, headers=headers, timeout=8, verify=False)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                m_id = re.search(r'khmertimeskh\.com/(\d{6,})/', href)
                if m_id:
                    t_low = (a.get_text(strip=True) + " " + href).lower()
                    if any(k in t_low for k in ["fuel", "petrol", "gasoline"]):
                        candidates.append((int(m_id.group(1)), href))
        except Exception:
            pass

    # Highest WordPress post ID is the newest article
    candidates = sorted(set(candidates), key=lambda x: x[0], reverse=True)
    for _, art_url in candidates[:4]:
        try:
            r2 = requests.get(art_url, headers=headers, timeout=8, verify=False)
            if r2.status_code != 200:
                continue
            s2 = BeautifulSoup(r2.text, "html.parser")
            body = " ".join(p.get_text(" ", strip=True) for p in s2.find_all("p"))
            if not body:
                continue
            m_reg = re.search(
                r'(?:regular\s+gasoline|gasoline\s*\(?(?:ea\s*)?92\)?|petrol).{0,80}?([345],?\d{3})\s*riels?',
                body,
                re.I | re.S,
            )
            m_dsl = re.search(
                r'diesel.{0,80}?([3456],?\d{3})\s*riels?',
                body,
                re.I | re.S,
            )
            if m_reg and m_dsl:
                reg = int(m_reg.group(1).replace(",", ""))
                dsl = int(m_dsl.group(1).replace(",", ""))
                if 2500 <= reg <= 7500 and 2500 <= dsl <= 7500:
                    return reg, dsl
        except Exception:
            continue
    return None, None


def fetch_cambodia_fuel_price(current_fuel: dict = None) -> dict:
    """
    Auto-detects new Ministry of Commerce (moc.gov.kh) retail fuel price notices
    and extracts the latest Regular 92 & Diesel ceilings whenever prices change.
    """
    existing = current_fuel if isinstance(current_fuel, dict) else DEFAULT_DATA["cambodia_fuel"]
    moc_url = existing.get("source_url", "https://moc.gov.kh/kh/news/4820")
    eff_period = existing.get("effective_period", "")
    eff_from = existing.get("effective_from", "")
    eff_to = existing.get("effective_to", "")
    notice_img = existing.get("notice_image", "")

    # 1. Check moc.gov.kh homepage for latest fuel price announcement
    r = requests.get("https://www.moc.gov.kh", timeout=8, verify=False, headers={"User-Agent": "Mozilla/5.0"})
    if r.status_code == 200 and r.text:
        unescaped = r.text.replace('\\"', '"')
        matches = re.findall(
            r'\{"id":\d+,"name":"([^"]*ប្រេងឥន្ធនៈ[^"]*)","name_en":"([^"]*)","link":"(https://moc\.gov\.kh/[^"]+)"',
            unescaped,
        )
        if matches:
            name_kh, name_en, found_link = matches[0]
            p_kh, p_from, p_to = _parse_moc_dates(name_en, name_kh)
            is_new_notice = (found_link != existing.get("source_url")) or (not existing.get("regulated_ceiling", {}).get("regular_92"))

            # Fetch announcement detail page for official stamped image URL
            found_img = notice_img
            try:
                r_det = requests.get(found_link, timeout=8, verify=False, headers={"User-Agent": "Mozilla/5.0"})
                if r_det.status_code == 200:
                    imgs = re.findall(r'https://s2\.moc\.gov\.kh/mocspace/[^"\'\\]+\.(?:jpg|jpeg|png)', r_det.text, re.I)
                    if imgs:
                        # Prefer jpg notice body image if available
                        jpgs = [u for u in imgs if u.lower().endswith(".jpg") or u.lower().endswith(".jpeg")]
                        found_img = jpgs[0] if jpgs else imgs[0]
            except Exception:
                pass

            if not is_new_notice and existing.get("regulated_ceiling", {}).get("regular_92"):
                # Same active MoC notice: just ensure period & notice image are synced cleanly
                updated = dict(existing)
                if p_kh:
                    updated["effective_period"] = p_kh
                if p_from:
                    updated["effective_from"] = p_from
                if p_to:
                    updated["effective_to"] = p_to
                if found_img:
                    updated["notice_image"] = found_img
                return updated

            # New MoC notice detected! Extract updated prices automatically
            reg, dsl = _extract_prices_via_gemini_vision(found_img)
            if not reg or not dsl:
                reg, dsl = _extract_prices_from_khmer_times()

            if reg and dsl:
                return build_cambodia_fuel_payload(
                    reg,
                    dsl,
                    effective_period=p_kh or eff_period,
                    effective_from=p_from or eff_from,
                    effective_to=p_to or eff_to,
                    source_url=found_link,
                    notice_image=found_img,
                )

            # Even if numeric OCR failed locally, update notice metadata so user sees latest official MoC link & dates
            updated = dict(existing)
            updated["source_url"] = found_link
            if p_kh:
                updated["effective_period"] = p_kh
            if p_from:
                updated["effective_from"] = p_from
            if p_to:
                updated["effective_to"] = p_to
            if found_img:
                updated["notice_image"] = found_img
            return updated

    return existing


def update_live_market_data() -> dict:
    current = load_cached_data()
    now_ts = time.time()
    
    # 1. Fetch weather
    try:
        current["weather"] = fetch_weather()
    except Exception as e:
        print(f"[!] Weather API fetch error: {e}")

    # 2. Fetch USD/KHR
    try:
        current["exchange"] = fetch_exchange_rate()
    except Exception as e:
        print(f"[!] Exchange API fetch error: {e}")

    # 3. Fetch Gold
    try:
        current["gold"] = fetch_gold_price()
    except Exception as e:
        print(f"[!] Gold API fetch error: {e}")

    # 4. Fetch Oil
    try:
        current["oil"] = fetch_oil_price()
    except Exception as e:
        print(f"[!] Oil API fetch error: {e}")

    # 5. Fetch Cambodia MoC Retail Fuel Prices automatically when updated
    try:
        current["cambodia_fuel"] = fetch_cambodia_fuel_price(current.get("cambodia_fuel"))
    except Exception as e:
        print(f"[!] Cambodia fuel fetch error: {e}")

    current["status"] = "success"
    current["is_live"] = True
    current["updated_at"] = now_ts
    current["updated_at_kh"] = format_khmer_timestamp(now_ts)
    
    save_cached_data(current)
    return current

def get_market_data(force_refresh: bool = False) -> dict:
    with _cache_lock:
        cached = load_cached_data()
        now_ts = time.time()
        cached_ts = cached.get("updated_at", 0)

        # Force refresh immediately if cached MoC fuel period has expired
        tz_kh = timezone(timedelta(hours=7))
        today_iso = datetime.datetime.now(tz_kh).strftime("%Y-%m-%d")
        fuel_to = (cached.get("cambodia_fuel") or {}).get("effective_to", "")
        fuel_expired = bool(fuel_to and today_iso > fuel_to)
        
        # If cache is valid and not expired, return immediately
        if not force_refresh and not fuel_expired and (now_ts - cached_ts < CACHE_TTL_SECONDS):
            return cached
            
        # Otherwise, update live
        try:
            return update_live_market_data()
        except Exception as e:
            print(f"[!] Error updating market data: {e}")
            return cached

if __name__ == "__main__":
    print("[*] Fetching live market data...")
    res = get_market_data(force_refresh=True)
    print(json.dumps(res, ensure_ascii=False, indent=2))
