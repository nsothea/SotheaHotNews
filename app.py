#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Sothea Hot News Web Portal (គេហទំព័រព័ត៌មានទាន់ហេតុការណ៍អន្តរជាតិ)
- Flask web backend providing real-time international breaking news, multimedia (photos & videos)
- Khmer translations, live updates, and direct verified source links.
"""

import os
import sys
import re
import json
import gzip
import time
import datetime
from datetime import timezone, timedelta
import email.utils
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
import concurrent.futures
import threading
import socket
from flask import Flask, render_template, jsonify, request, Response, send_file, send_from_directory, session
import hashlib
import alert_watcher
import tunnel_manager
import admin_service
import market_service

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

def get_local_wifi_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(('8.8.8.8', 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "sothea_hot_news_secure_admin_key_2026")
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 86400
app.json.ensure_ascii = False

_COMPRESSIBLE_PREFIXES = ("text/", "application/json", "application/javascript", "image/svg+xml")

@app.after_request
def add_header(response):
    existing_cc = (response.headers.get("Cache-Control") or "").lower()
    path_low = (request.path or "").lower()
    is_cacheable_asset = (
        "max-age=" in existing_cc and "max-age=0" not in existing_cc
    ) or path_low.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".ico", ".mp3", ".woff2", ".css", ".js"))

    if is_cacheable_asset:
        if "max-age=" not in existing_cc:
            response.headers["Cache-Control"] = "public, max-age=86400"
    else:
        response.headers["Cache-Control"] = "no-cache, max-age=0, must-revalidate"

    # Transparently Gzip text/HTML/JSON responses (~80-85% outbound bandwidth savings)
    try:
        if (
            not response.direct_passthrough
            and response.status_code == 200
            and not response.headers.get("Content-Encoding")
            and "gzip" in (request.headers.get("Accept-Encoding") or "").lower()
        ):
            ctype = (response.mimetype or "").lower()
            if any(ctype.startswith(p) for p in _COMPRESSIBLE_PREFIXES):
                body = response.get_data()
                if body and len(body) > 1024:
                    gz = gzip.compress(body, compresslevel=6)
                    if len(gz) < len(body):
                        response.set_data(gz)
                        response.headers["Content-Encoding"] = "gzip"
                        response.headers["Content-Length"] = str(len(gz))
                        vary = response.headers.get("Vary")
                        if not vary:
                            response.headers["Vary"] = "Accept-Encoding"
                        elif "accept-encoding" not in vary.lower():
                            response.headers["Vary"] = f"{vary}, Accept-Encoding"
    except Exception:
        pass
    return response

# Live War News Video Streams (Embedded YouTube Live Channels)
LIVE_STREAMS = [
    {
        "id": "aljazeera",
        "title_kh": "Al Jazeera English (ផ្សាយផ្ទាល់ ២៤/៧)",
        "title_en": "Al Jazeera English 24/7 Live Stream",
        "source": "Al Jazeera",
        "flag": "🇶🇦",
        "flag_url": "https://flagcdn.com/w40/qa.png",
        "embed_url": "https://www.youtube.com/embed/gCNeDWCI0vo",
        "channel_url": "https://www.youtube.com/@aljazeeraenglish/live",
        "type": "live"
    },
    {
        "id": "dw",
        "title_kh": "DW News (អាល្លឺម៉ង់ - ផ្សាយផ្ទាល់ ២៤/៧)",
        "title_en": "DW News 24/7 Global Live Stream",
        "source": "DW News",
        "flag": "🇩🇪",
        "flag_url": "https://flagcdn.com/w40/de.png",
        "embed_url": "https://www.youtube.com/embed/LuKwFajn37U",
        "channel_url": "https://www.youtube.com/@dwnews/live",
        "type": "live"
    },
    {
        "id": "skynews",
        "title_kh": "Sky News (អង់គ្លេស - ផ្សាយផ្ទាល់ ២៤/៧)",
        "title_en": "Sky News 24/7 Live Stream",
        "source": "Sky News",
        "flag": "🇬🇧",
        "flag_url": "https://flagcdn.com/w40/gb.png",
        "embed_url": "https://www.youtube.com/embed/mb7EVfWKgLM",
        "channel_url": "https://www.youtube.com/@SkyNews/live",
        "type": "live"
    },
    {
        "id": "france24",
        "title_kh": "France 24 (បារាំង - ផ្សាយផ្ទាល់ ២៤/៧)",
        "title_en": "France 24 English 24/7 Live Stream",
        "source": "France 24",
        "flag": "🇫🇷",
        "flag_url": "https://flagcdn.com/w40/fr.png",
        "embed_url": "https://www.youtube.com/embed/HvZt-nh9sGg",
        "channel_url": "https://www.youtube.com/@france24_en/live",
        "type": "live"
    },
    {
        "id": "abcnews",
        "title_kh": "ABC News Live (សហរដ្ឋអាមេរិក)",
        "title_en": "ABC News Live 24/7 Stream",
        "source": "ABC News",
        "flag": "🇺🇸",
        "flag_url": "https://flagcdn.com/w40/us.png",
        "embed_url": "https://www.youtube.com/embed/KQhNZQ_Uag8",
        "channel_url": "https://www.youtube.com/@ABCNews/live",
        "type": "live"
    },
    {
        "id": "nbcnews",
        "title_kh": "NBC News NOW (សហរដ្ឋអាមេរិក)",
        "title_en": "NBC News NOW 24/7 Stream",
        "source": "NBC News",
        "flag": "🇺🇸",
        "flag_url": "https://flagcdn.com/w40/us.png",
        "embed_url": "https://www.youtube.com/embed/0uwAtfBIVx0",
        "channel_url": "https://www.youtube.com/@NBCNews/live",
        "type": "live"
    },
    {
        "id": "cna",
        "title_kh": "CNA Channel NewsAsia (សិង្ហបុរី/អាស៊ី)",
        "title_en": "CNA 24/7 Live Stream",
        "source": "CNA (Asia)",
        "flag": "🇸🇬",
        "flag_url": "https://flagcdn.com/w40/sg.png",
        "embed_url": "https://www.youtube.com/embed/-PWMxjBgr0k",
        "channel_url": "https://www.youtube.com/@channelnewsasia/live",
        "type": "live"
    },
    {
        "id": "euronews",
        "title_kh": "Euronews (អឺរ៉ុប - ផ្សាយផ្ទាល់ ២៤/៧)",
        "title_en": "Euronews 24/7 Live Stream",
        "source": "Euronews",
        "flag": "🇪🇺",
        "flag_url": "https://flagcdn.com/w40/eu.png",
        "embed_url": "https://www.youtube.com/embed/pykpO5kQJ98",
        "channel_url": "https://www.youtube.com/@euronews/live",
        "type": "live"
    }
]

def auto_refresh_live_streams_worker():
    """Periodically resolves active YouTube live stream IDs to ensure 100% uptime."""
    import threading
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    while True:
        try:
            for s in LIVE_STREAMS:
                ch_url = s.get("channel_url")
                if not ch_url:
                    continue
                try:
                    req = urllib.request.Request(ch_url, headers=headers)
                    with urllib.request.urlopen(req, timeout=6) as resp:
                        html = resp.read().decode('utf-8', errors='ignore')
                        m = re.search(r'"videoId":"([a-zA-Z0-9_-]{11})"', html) or re.search(r'watch\?v=([a-zA-Z0-9_-]{11})', html)
                        if m:
                            vid = m.group(1)
                            s["embed_url"] = f"https://www.youtube.com/embed/{vid}"
                except Exception:
                    pass
        except Exception as e:
            print(f"[!] Live stream resolver warning: {e}", file=sys.stderr)
        time.sleep(7200) # Re-check every 2 hours

CONFLICT_CATEGORIES = {
    "all": {"title_kh": "ព័ត៌មានអន្តរជាតិ", "query": "breaking world news OR international news when:1d", "flag_url": ""},
    "national": {"title_kh": "ព័ត៌មានជាតិ", "query": "Cambodia (news OR government OR Phnom Penh OR national) when:2d", "flag_url": "https://flagcdn.com/w40/kh.png"},
    "politics": {"title_kh": "នយោបាយ", "query": "world politics OR diplomacy OR government OR summit OR election when:1d", "flag_url": ""},
    "economy": {"title_kh": "សេដ្ឋកិច្ច", "query": "global economy OR trade OR inflation OR markets OR Federal Reserve OR oil price when:1d", "flag_url": ""},
    "security": {"title_kh": "យុទ្ធសាស្ត្រ និងសន្តិសុខ", "query": "war Ukraine OR Israel Gaza Iran OR military security OR nuclear weapon OR Sudan war OR Myanmar when:1d", "flag_url": ""},
    "tech": {"title_kh": "បច្ចេកវិទ្យា", "query": "technology OR artificial intelligence OR AI OR semiconductor OR cyber security when:2d", "flag_url": ""},
    "environment": {"title_kh": "បរិស្ថាន និងអាកាសធាតុ", "query": "climate change OR weather OR typhoon OR environment OR flood when:2d", "flag_url": ""},
    # Sub-categories for Security & Region
    "ukraine": {"title_kh": "អ៊ុយក្រែន-រុស្ស៊ី", "query": "Ukraine war OR Russia strikes OR Kyiv OR Russian troops when:1d", "flag_url": "https://flagcdn.com/w40/ua.png"},
    "middle_east": {"title_kh": "ជម្លោះមជ្ឈិមបូព៌ា", "query": "Israel Gaza OR Israel Lebanon OR Iran strikes OR Red Sea Houthis when:1d", "flag_url": "https://flagcdn.com/w40/il.png"},
    "nuclear": {"title_kh": "សន្តិសុខនុយក្លេអ៊ែរ", "query": "nuclear weapon OR nuclear war OR nuclear strike OR Iran nuclear when:2d", "flag_url": ""},
    "thailand": {"title_kh": "ក្នុងស្រុកថៃ", "query": "Thailand (politics OR military OR border OR government OR security) when:1d", "flag_url": "https://flagcdn.com/w40/th.png"},
    "myanmar": {"title_kh": "ជម្លោះមីយ៉ាន់ម៉ា", "query": "Myanmar conflict OR Myanmar junta OR Myanmar rebel fighting when:2d", "flag_url": "https://flagcdn.com/w40/mm.png"},
    "sudan": {"title_kh": "សង្គ្រាមស៊ីវិលស៊ូដង់", "query": "Sudan war OR Sudanese army OR RSF clashes OR Darfur fighting when:2d", "flag_url": "https://flagcdn.com/w40/sd.png"}
}

# Major international feeds providing 100% authentic original newsroom photography
VERIFIED_CAT_PHOTOS = {
    "ukraine": "https://assets.kyivindependent.com/content/images/2026/11/november-5-2026_KI_kattck-on-kyiv-6_20261105-052239.jpg",
    "middle_east": "https://www.twz.com/wp-content/uploads/2026/11/Faaz-missile-launch.png?quality=85",
    "thailand": "https://thethaiger.com/wp-content/uploads/2026/11/%E0%B8%AA%E0%B8%B3%E0%B9%80%E0%B8%99%E0%B8%B2%E0%B8%82%E0%B8%AD%E0%B8%87-23-34-2026-11-05T114244.189.jpg",
    "nuclear": "https://static.independent.co.uk/2026/10/27/18/24/GettyImages-2287743633.jpg",
    "myanmar": "https://myanmar-now.org/en/wp-content/uploads/sites/5/2026/11/MGW-Federal-Unit-1024x768.jpg",
    "sudan": "https://www.dabangasudan.org/wp-content/uploads/2026/06/260620-Smoke-rises-over-El-Obeid-Supplied.jpg",
    "all": "https://s.france24.com/media/display/1182cb7c-d8df-11f1-837f-d18c5759e759/w:1024/p:16x9/EN-20261105-063742-063927-CS.jpg"
}

DIRECT_CATEGORY_FEEDS = {
    "national": [
        ("https://www.khmertimeskh.com/feed/", "Khmer Times", lambda t: True),
        ("https://cambojanews.com/feed/", "CamboJA News", lambda t: True)
    ],
    "politics": [
        ("https://rss.nytimes.com/services/xml/rss/nyt/Politics.xml", "New York Times", lambda t: True),
        ("https://feeds.bbci.co.uk/news/politics/rss.xml", "BBC News", lambda t: True),
        ("https://www.theguardian.com/politics/rss", "The Guardian", lambda t: True)
    ],
    "economy": [
        ("https://www.theguardian.com/business/economics/rss", "The Guardian", lambda t: True),
        ("https://feeds.bbci.co.uk/news/business/rss.xml", "BBC News", lambda t: True),
        ("https://rss.nytimes.com/services/xml/rss/nyt/Economy.xml", "New York Times", lambda t: True),
        ("https://www.cnbc.com/id/100003114/device/rss/rss.html", "CNBC", lambda t: True)
    ],
    "tech": [
        ("https://feeds.bbci.co.uk/news/technology/rss.xml", "BBC News", lambda t: True),
        ("https://rss.nytimes.com/services/xml/rss/nyt/Technology.xml", "New York Times", lambda t: True),
        ("https://feeds.arstechnica.com/arstechnica/index", "Ars Technica", lambda t: True),
        ("https://techcrunch.com/feed/", "TechCrunch", lambda t: True)
    ],
    "environment": [
        ("https://www.theguardian.com/environment/rss", "The Guardian", lambda t: True),
        ("https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "BBC News", lambda t: True),
        ("https://rss.nytimes.com/services/xml/rss/nyt/Climate.xml", "New York Times", lambda t: True)
    ],
    "security": [
        ("https://www.defenseone.com/rss/all/", "Defense One", lambda t: True),
        ("https://www.twz.com/feed", "The War Zone", lambda t: True)
    ],
    "middle_east": [
        ("https://www.france24.com/en/middle-east/rss", "France 24", lambda t: not any(bad in t.lower() for bad in ['football', 'soccer', 'tennis', 'champions league'])),
        ("https://www.theguardian.com/world/middleeast/rss", "The Guardian", lambda t: True),
        ("https://feeds.bbci.co.uk/news/world/middle_east/rss.xml", "BBC News", lambda t: True),
        ("https://www.timesofisrael.com/feed/", "The Times of Israel", lambda t: True),
        ("https://www.twz.com/feed", "The War Zone", lambda t: any(k in t.lower() for k in ['israel', 'iran', 'gaza', 'lebanon', 'yemen', 'houthi', 'hezbollah', 'syria', 'iraq', 'tehran', 'tel aviv', 'netanyahu', 'red sea', 'hormuz', 'persian gulf', 'west bank', 'palestin', 'hamas', 'middle east']))
    ],
    "ukraine": [
        ("https://www.theguardian.com/world/ukraine/rss", "The Guardian", lambda t: True),
        ("https://www.defenseone.com/rss/all/", "Defense One", lambda t: any(k in t.lower() for k in ['ukraine', 'russia', 'kyiv', 'moscow', 'putin', 'zelensky', 'kursk', 'drone', 'missile', 'nato', 'war'])),
        ("https://feeds.bbci.co.uk/news/world/europe/rss.xml", "BBC News", lambda t: any(k in t.lower() for k in ['ukraine', 'russia', 'kyiv', 'moscow', 'putin', 'zelensky', 'kharkiv', 'kursk', 'donbas', 'crimea', 'russian', 'ukrainian'])),
        ("https://www.france24.com/en/rss", "France 24", lambda t: any(k in t.lower() for k in ['ukraine', 'russia', 'kyiv', 'moscow', 'putin', 'zelensky', 'kharkiv', 'kursk', 'donbas', 'crimea', 'russian', 'ukrainian'])),
        ("https://www.twz.com/feed", "The War Zone", lambda t: any(k in t.lower() for k in ['ukraine', 'russia', 'kyiv', 'glide bomb', 'himars', 'kursk', 'zelensky', 'putin']))
    ],
    "nuclear": [
        ("https://www.twz.com/feed", "The War Zone", lambda t: any(k in t.lower() for k in ['nuclear', 'atomic', 'warhead', 'icbm', 'uranium', 'plutonium', 'iaea', 'nuke'])),
        ("https://www.france24.com/en/rss", "France 24", lambda t: any(k in t.lower() for k in ['nuclear', 'uranium', 'iaea', 'atomic', 'warhead'])),
        ("https://www.theguardian.com/world/rss", "The Guardian", lambda t: any(k in t.lower() for k in ['nuclear', 'uranium', 'iaea', 'warhead', 'atomic']))
    ],
    "thailand": [
        ("https://thethaiger.com/category/news/national/feed", "The Thaiger", lambda t: True),
        ("https://www.irrawaddy.com/feed", "The Irrawaddy", lambda t: any(k in t.lower() for k in ['thai', 'thailand', 'bangkok', 'border'])),
        ("https://www.theguardian.com/world/thailand/rss", "The Guardian", lambda t: True),
        ("https://www.france24.com/en/asia-pacific/rss", "France 24", lambda t: any(k in t.lower() for k in ['thai', 'thailand', 'bangkok', 'paetongtarn', 'shinawatra']))
    ],
    "myanmar": [
        ("https://www.irrawaddy.com/feed", "The Irrawaddy", lambda t: True),
        ("https://myanmar-now.org/en/feed/", "Myanmar Now", lambda t: True),
        ("https://english.dvb.no/feed/", "DVB English", lambda t: True),
        ("https://www.theguardian.com/world/myanmar/rss", "The Guardian", lambda t: True)
    ],
    "sudan": [
        ("https://www.dabangasudan.org/en/feed", "Radio Dabanga", lambda t: True),
        ("https://www.theguardian.com/world/sudan/rss", "The Guardian", lambda t: True),
        ("https://www.france24.com/en/africa/rss", "France 24", lambda t: any(k in t.lower() for k in ['sudan', 'darfur', 'khartoum', 'rsf', 'saf', 'burhan', 'hemeti'])),
        ("https://feeds.bbci.co.uk/news/world/africa/rss.xml", "BBC News", lambda t: any(k in t.lower() for k in ['sudan', 'darfur', 'khartoum', 'rsf', 'saf', 'burhan', 'hemeti']))
    ],
    "all": [
        ("https://www.france24.com/en/rss", "France 24", lambda t: not any(bad in t.lower() for bad in ['champions league', 'premier league', 'football', 'soccer', 'tennis', 'nba', 'golf', 'box office', 'oscar', 'celebrity'])),
        ("https://www.theguardian.com/world/rss", "The Guardian", lambda t: not any(bad in t.lower() for bad in ['champions league', 'premier league', 'football', 'soccer', 'tennis', 'nba', 'golf', 'box office', 'oscar', 'celebrity'])),
        ("https://rss.nytimes.com/services/xml/rss/nyt/World.xml", "New York Times", lambda t: not any(bad in t.lower() for bad in ['champions league', 'premier league', 'football', 'soccer', 'tennis', 'nba', 'golf', 'box office', 'oscar', 'celebrity'])),
        ("https://feeds.bbci.co.uk/news/world/rss.xml", "BBC News", lambda t: not any(bad in t.lower() for bad in ['champions league', 'premier league', 'football', 'soccer', 'tennis', 'nba', 'golf', 'box office', 'oscar', 'celebrity'])),
        ("https://www.aljazeera.com/xml/rss/all.xml", "Al Jazeera", lambda t: not any(bad in t.lower() for bad in ['football', 'soccer', 'tennis', 'cricket'])),
        ("https://www.twz.com/feed", "The War Zone", lambda t: True)
    ]
}

KH_DIGITS = {'0':'០', '1':'១', '2':'២', '3':'៣', '4':'៤', '5':'៥', '6':'៦', '7':'៧', '8':'៨', '9':'៩'}
KH_MONTHS = ['', 'មករា', 'កុម្ភៈ', 'មីនា', 'មេសា', 'ឧសភា', 'មិថុនា', 'កក្កដា', 'សីហា', 'កញ្ញា', 'តុលា', 'វិច្ឆិកា', 'ធ្នូ']
KH_DAYS = ['ថ្ងៃច័ន្ទ', 'ថ្ងៃអង្គារ', 'ថ្ងៃពុធ', 'ថ្ងៃព្រហស្បតិ៍', 'ថ្ងៃសុក្រ', 'ថ្ងៃសៅរ៍', 'ថ្ងៃអាទិត្យ']

def to_khmer_num(s) -> str:
    return ''.join(KH_DIGITS.get(c, c) for c in str(s))

def parse_rfc_date(date_str: str) -> datetime.datetime:
    """Parses RFC 2822 or ISO 8601 publication date string into timezone-aware datetime."""
    if not date_str:
        return datetime.datetime.now(timezone.utc)
    date_str = str(date_str).strip()
    try:
        dt = email.utils.parsedate_to_datetime(date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        pass
    try:
        clean_iso = date_str.replace('Z', '+00:00')
        dt = datetime.datetime.fromisoformat(clean_iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        pass
    return datetime.datetime.now(timezone.utc)

def format_khmer_relative_date(dt: datetime.datetime) -> str:
    """Formats datetime into human-readable relative Khmer time with day of the week (e.g. 'ថ្ងៃព្រហស្បតិ៍ • ២៥ នាទីមុន')."""
    ict = timezone(timedelta(hours=7)) # Cambodia ICT (UTC+7)
    dt_local = dt.astimezone(ict)
    now_local = datetime.datetime.now(ict)
    day_name = KH_DAYS[dt_local.weekday()]
    
    diff_sec = (now_local - dt_local).total_seconds()
    if diff_sec < 0:
        diff_sec = 0
    diff_min = int(diff_sec / 60)
    diff_hours = int(diff_sec / 3600)
    
    time_str = dt_local.strftime('%H:%M')
    kh_time = to_khmer_num(time_str)
    
    if diff_sec < 60:
        return f"{day_name} • ទើបចេញផ្សាយអម្បាញ់មិញ"
    elif diff_min < 60:
        return f"{day_name} • {to_khmer_num(diff_min)} នាទីមុន (ម៉ោង {kh_time})"
    elif diff_hours < 24 and dt_local.date() == now_local.date():
        return f"{day_name} • ថ្ងៃនេះ {to_khmer_num(diff_hours)} ម៉ោងមុន (ម៉ោង {kh_time})"
    elif (now_local.date() - dt_local.date()).days == 1:
        return f"{day_name} (ម្សិលមិញ) • ម៉ោង {kh_time}"
    else:
        d = to_khmer_num(dt_local.day)
        m = KH_MONTHS[dt_local.month]
        y = to_khmer_num(dt_local.year)
        return f"{day_name} {d} {m} • ម៉ោង {kh_time}"

def format_khmer_full_date(dt: datetime.datetime) -> str:
    """Formats datetime into full formal Khmer date with exact day of week and time (ICT UTC+7)."""
    ict = timezone(timedelta(hours=7))
    dt_local = dt.astimezone(ict)
    day_name = KH_DAYS[dt_local.weekday()]
    d = to_khmer_num(f"{dt_local.day:02d}")
    m = KH_MONTHS[dt_local.month]
    y = to_khmer_num(dt_local.year)
    t = to_khmer_num(dt_local.strftime('%H:%M'))
    return f"{day_name} ទី {d} {m} {y} ម៉ោង {t} (ICT)"

def extract_all_real_photos_from_item(el) -> tuple:
    """Extracts all authentic newsroom photos directly from RSS item XML in 0ms without network latency."""
    media_candidates = []

    # 1. Enclosure & Media tags
    for child in el:
        tag = child.tag.lower()
        if any(k in tag for k in ["thumbnail", "content", "enclosure"]):
            u = child.attrib.get("url")
            if not u:
                continue
            w_str = child.attrib.get("width", "0")
            try:
                width = int(w_str)
            except Exception:
                width = 0
            media_candidates.append((width, u))

    # Sort media candidates by width descending so highest resolution (e.g. 700, 1700, 1024) is selected first
    media_candidates.sort(key=lambda x: x[0], reverse=True)

    photos = []
    seen = set()

    def add(url):
        if not url:
            return
        url = url.replace("&amp;", "&").strip()
        clean = url.split("?")[0].lower()
        if not any(clean.endswith(ext) or ext in clean for ext in [".jpg", ".jpeg", ".png", ".webp", "ichef.bbci", "static01.nyt", "guim.co.uk", "twz.com", "france24", "irrawaddy", "myanmar-now", "dvb.no", "dabangasudan", "thethaiger"]):
            return
        if any(bad in clean for bad in ["logo", "icon", "avatar", "emoji", "newsletter", "s.w.org", "tracking", "button", "author", "headshot"]):
            return
            
        # BBC: safe to upgrade standard ace /240/ to /976/ (unsigned URL)
        if "ichef.bbci.co.uk" in url and "/240/" in url:
            url = url.replace("/240/", "/976/")
        # WordPress: strip thumbnail dimensions e.g. -300x155.jpg -> .jpg
        elif any(d in url for d in ["irrawaddy.com", "myanmar-now.org", "dvb.no", "dabangasudan.org", "thethaiger.com", "twz.com", "khmertimeskh.com"]):
            url = re.sub(r'-\d+x\d+(\.[a-zA-Z]+)$', r'\1', url)
            clean = url.split("?")[0].lower()

        # NOTE: DO NOT regex-replace 'width=' on guim.co.uk (The Guardian)! Its &s= parameter is a cryptographic
        # HMAC signature over the exact query string. Because media_candidates is sorted by width descending,
        # the authentic signed 700px image provided by Guardian is selected automatically with its valid signature intact.

        # Safely percent-encode any non-ASCII characters in URL paths (e.g. Arabic, Thai filenames)
        try:
            parts = urllib.parse.urlsplit(url)
            quoted_path = urllib.parse.quote(parts.path, safe="/:@&+$,;=")
            quoted_query = urllib.parse.quote(parts.query, safe="=&@+$,;/:?")
            url = urllib.parse.urlunsplit((parts.scheme, parts.netloc, quoted_path, quoted_query, parts.fragment))
        except Exception:
            pass

        if clean not in seen:
            seen.add(clean)
            photos.append(url)

    for w, u in media_candidates:
        add(u)

    # 2. In-content images from content:encoded or description
    for tag_name in ["{http://purl.org/rss/1.0/modules/content/}encoded", "description"]:
        content = el.findtext(tag_name, "")
        if content:
            matches = re.findall(r'<img[^>]+src=[\'"]([^\'"]+)[\'"]', content, re.I)
            for m in matches:
                add(m)

    # 3. Detect embedded video clips (YouTube, Vimeo, MP4 enclosures)
    direct_video_url = ""
    for child in el:
        t = child.attrib.get("type", "").lower()
        m = child.attrib.get("medium", "").lower()
        u = child.attrib.get("url", "")
        if ("video" in t or "video" in m or u.lower().endswith(".mp4")) and u:
            direct_video_url = u
            break

    if not direct_video_url:
        for tag_name in ["{http://purl.org/rss/1.0/modules/content/}encoded", "description"]:
            content = el.findtext(tag_name, "")
            if content:
                yt_m = re.search(r'(?:https?:)?//(?:www\.)?(?:youtube\.com/(?:embed/|watch\?v=)|youtu\.be/)([a-zA-Z0-9_-]{11})', content)
                if yt_m:
                    direct_video_url = f"https://www.youtube.com/embed/{yt_m.group(1)}"
                    break

    if photos:
        return photos[:4], True, direct_video_url
    return [], False, direct_video_url

# Persistent translation and article cache on disk
TRANSLATIONS_FILE = "translations.json"
TRANSLATION_CACHE = {}
if os.path.exists(TRANSLATIONS_FILE):
    try:
        with open(TRANSLATIONS_FILE, "r", encoding="utf-8") as f:
            TRANSLATION_CACHE = json.load(f)
    except Exception:
        pass

def save_translations():
    try:
        with open(TRANSLATIONS_FILE, "w", encoding="utf-8") as f:
            json.dump(TRANSLATION_CACHE, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

# Persistent newsroom video report cache on disk
ARTICLE_VIDEOS_FILE = "article_videos.json"
ARTICLE_VIDEO_CACHE = {}
if os.path.exists(ARTICLE_VIDEOS_FILE):
    try:
        with open(ARTICLE_VIDEOS_FILE, "r", encoding="utf-8") as f:
            ARTICLE_VIDEO_CACHE = json.load(f)
    except Exception:
        pass

def save_article_videos():
    try:
        with open(ARTICLE_VIDEOS_FILE, "w", encoding="utf-8") as f:
            json.dump(ARTICLE_VIDEO_CACHE, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def resolve_article_video(title_en: str, source: str = "") -> str:
    """Resolves authentic YouTube news report video for a specific news headline."""
    if not title_en:
        return ""
    cache_key = title_en.strip().lower()
    if cache_key in ARTICLE_VIDEO_CACHE and ARTICLE_VIDEO_CACHE[cache_key]:
        return ARTICLE_VIDEO_CACHE[cache_key]
        
    clean_title = re.sub(r'[\'\"’“”]', '', title_en)
    if ' - ' in clean_title:
        clean_title = clean_title.split(' - ')[0]
    words = clean_title.split()[:8]
    q = ' '.join(words) + f' {source} news'
    
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    url = f'https://www.youtube.com/results?search_query={urllib.parse.quote(q)}'
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=4) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
            m = re.search(r'"videoId":"([a-zA-Z0-9_-]{11})"', html)
            if m:
                vid = m.group(1)
                embed_url = f'https://www.youtube.com/embed/{vid}'
                ARTICLE_VIDEO_CACHE[cache_key] = embed_url
                save_article_videos()
                return embed_url
    except Exception:
        pass
    return ""

SUMMARY_CACHE = {}
ARTICLES_CACHE = {"timestamp": 0, "data": []}
_CACHE_LOCK = threading.RLock()

# 7-Day (1 Week) News Database & Retention Configuration
BAD_FALLBACK_PATTERNS = [
    "faaz-missile",
    "gettyimages-2287743633",
    "november-5-2026_ki_kat",
    "smoke-rises-over-el-obeid",
    "mgw-federal-unit-1024x768",
    "2026-11-05t114244.189.jpg"
]

NEWS_DB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "news_database.json")
RETENTION_HOURS = 168.0  # Exactly 7 days (1 week)
RETENTION_SECONDS = RETENTION_HOURS * 3600.0  # 604,800 seconds

# ==========================================
# INTELLIGENT NEWS CLUSTER & WIRE DEDUPLICATION
# ==========================================
DEDUP_STOP_WORDS = {
    'news', 'live', 'says', 'update', 'updates', 'said', 'with', 'from', 'that', 'this',
    'after', 'will', 'over', 'more', 'about', 'into', 'amid', 'near', 'report', 'reports',
    'warns', 'urges', 'amidst', 'following', 'under', 'their', 'have', 'been', 'were',
    'could', 'would', 'first', 'second', 'time', 'years', 'month', 'days', 'today', 'the'
}

TRUSTED_SOURCE_PATTERNS = [
    # Global Major Wire & Broadcasting
    r'\breuters\b', r'\bassociated press\b', r'\bap news\b', r'\bap\b',
    r'\bbbc\b', r'\bbbc news\b', r'\bthe guardian\b', r'\bfrance 24\b',
    r'\bdeutsche welle\b', r'\bdw\b', r'\bnew york times\b', r'\bthe new york times\b',
    r'\bwashington post\b', r'\bthe washington post\b', r'\bwall street journal\b', r'\bwsj\b',
    r'\bcnn\b', r'\bcbs news\b', r'\babc news\b', r'\bnbc news\b', r'\bbloomberg\b',
    r'\bfinancial times\b', r'\bal jazeera\b', r'\bthe straits times\b', r'\bstraits times\b',
    r'\bsouth china morning post\b', r'\bscmp\b', r'\btime\b', r'\beuronews\b',
    r'\bpolitico\b', r'\bnpr\b', r'\bpbs\b', r'\bthe diplomat\b',

    # Military & Strategic Intelligence
    r'\bthe war zone\b', r'\btwz\b', r'\bdefense one\b', r'\bdefense news\b',
    r'\bbreaking defense\b', r'\bjanes\b', r'\bnaval news\b', r'\busni news\b',
    r'\binstitute for the study of war\b', r'\bisw\b', r'\batlantic council\b',

    # Regional: Ukraine & Eastern Europe
    r'\bthe kyiv independent\b', r'\bkyiv independent\b', r'\bukrinform\b',
    r'\bkyiv post\b', r'\bradio free europe\b', r'\brfe/rl\b', r'\bthe moscow times\b',
    r'\bmediazona\b',

    # Regional: Middle East
    r'\bthe times of israel\b', r'\btimes of israel\b', r'\bthe jerusalem post\b',
    r'\bjerusalem post\b', r'\bhaaretz\b', r'\bynetnews\b', r'\bynet\b',
    r'\bal-monitor\b', r'\bmiddle east eye\b', r'\bmiddle east monitor\b',
    r'\basharq al-awsat\b', r'\baawsat\b', r'\banadolu\b', r"\bl'orient today\b",
    r'\bthe national\b', r'\biran international\b', r'\barab news\b',

    # Regional: Myanmar & Southeast Asia
    r'\bthe irrawaddy\b', r'\birrawaddy\b', r'\bmyanmar now\b', r'\bdvb english\b',
    r'\bdemocratic voice of burma\b', r'\bmizzima\b', r'\bfrontier myanmar\b',

    # Regional: Thailand
    r'\bbangkok post\b', r'\bthe nation\b', r'\bthe nation thailand\b',
    r'\bthe thaiger\b', r'\bthaipbs\b', r'\bkhaosod\b',

    # Regional: Cambodia National News
    r'\bkhmer times\b', r'\bcamboja\b', r'\bcamboja news\b', r'\bphnom penh post\b',
    r'\bkiripost\b', r'\bcambodianess\b', r'\bfresh news\b', r'\bakp\b',
    r'\bvoa\b', r'\bvoa cambodia\b', r'\brfi\b', r'\beac news\b',

    # Politics, Business, Economy, Tech & Environment
    r'\bcnbc\b', r'\bmarketwatch\b', r'\bforbes\b', r'\bfortune\b', r'\bbarron',
    r'\bbusiness insider\b', r'\bnikkei\b', r'\bchannel newsasia\b', r'\bcna\b',
    r'\bthe hill\b', r'\baxios\b', r'\bforeign policy\b', r'\bforeign affairs\b',
    r'\bthe economist\b', r'\beconomist\b', r'\bnhk\b', r'\bkyodo\b', r'\byonhap\b',
    r'\bars technica\b', r'\btechcrunch\b', r'\bthe verge\b', r'\bwired\b',
    r'\bengadget\b', r'\bzdnet\b', r'\bcnet\b', r'\btechnology review\b',
    r'\bbleepingcomputer\b', r'\bthe hacker news\b', r'\brest of world\b', r'\bventurebeat\b',
    r'\bnature\b', r'\bscientific american\b', r'\bnew scientist\b', r'\bmongabay\b',
    r'\bcarbon brief\b', r'\binside climate news\b', r'\bnoaa\b', r'\bnasa\b',
    r'\bgrist\b', r'\bphys\.org\b', r'\blive science\b',

    # Regional: Sudan & Africa
    r'\bradio dabanga\b', r'\bdabanga sudan\b', r'\bsudan tribune\b',
    r'\ballafrica\b', r'\bafrican arguments\b'
]

TRUSTED_DOMAIN_PATTERNS = [
    r'reuters\.com', r'apnews\.com', r'bbc\.co\.uk', r'bbc\.com', r'theguardian\.com',
    r'france24\.com', r'dw\.com', r'nytimes\.com', r'washingtonpost\.com', r'wsj\.com',
    r'cnn\.com', r'cbsnews\.com', r'abcnews\.go\.com', r'nbcnews\.com', r'bloomberg\.com',
    r'ft\.com', r'aljazeera\.com', r'straitstimes\.com', r'scmp\.com', r'euronews\.com',
    r'politico\.com', r'politico\.eu', r'npr\.org', r'pbs\.org', r'thediplomat\.com',
    r'twz\.com', r'defenseone\.com', r'defensenews\.com', r'breakingdefense\.com',
    r'janes\.com', r'navalnews\.com', r'understandingwar\.org', r'atlanticcouncil\.org',
    r'kyivindependent\.com', r'ukrinform\.net', r'kyivpost\.com', r'rferl\.org',
    r'themoscowtimes\.com', r'zona\.media',
    r'timesofisrael\.com', r'jpost\.com', r'haaretz\.com', r'ynetnews\.com',
    r'al-monitor\.com', r'middleeasteye\.net', r'middleeastmonitor\.com', r'aawsat\.com',
    r'aa\.com\.tr', r'lorientlejour\.com', r'thenationalnews\.com', r'iranintl\.com', r'arabnews\.com',
    r'irrawaddy\.com', r'myanmar-now\.org', r'dvb\.no', r'mizzima\.com', r'frontiermyanmar\.net',
    r'bangkokpost\.com', r'nationthailand\.com', r'thethaiger\.com', r'thaipbsworld\.com', r'khaosodenglish\.com',
    r'khmertimeskh\.com', r'cambojanews\.com', r'phnompenhpost\.com', r'kiripost\.com',
    r'cambodianess\.com', r'freshnewsasia\.com', r'akp\.gov\.kh', r'eacnews\.asia', r'voacambodia\.com',
    r'cnbc\.com', r'marketwatch\.com', r'forbes\.com', r'fortune\.com', r'barrons\.com',
    r'businessinsider\.com', r'nikkei\.com', r'channelnewsasia\.com', r'thehill\.com',
    r'axios\.com', r'foreignpolicy\.com', r'foreignaffairs\.com', r'economist\.com',
    r'nhk\.or\.jp', r'kyodonews\.net', r'yna\.co\.kr',
    r'arstechnica\.com', r'techcrunch\.com', r'theverge\.com', r'wired\.com',
    r'engadget\.com', r'zdnet\.com', r'cnet\.com', r'technologyreview\.com',
    r'bleepingcomputer\.com', r'thehackernews\.com', r'restofworld\.org', r'venturebeat\.com',
    r'nature\.com', r'scientificamerican\.com', r'newscientist\.com', r'mongabay\.com',
    r'carbonbrief\.org', r'insideclimatenews\.org', r'noaa\.gov', r'nasa\.gov',
    r'grist\.org', r'phys\.org', r'livescience\.com',
    r'dabangasudan\.org', r'sudantribune\.com', r'allafrica\.com'
]

BANNED_PATTERNS = [
    r'facebook\.com', r'twitter\.com', r'x\.com', r'reddit\.com', r't\.me', r'youtube\.com',
    r'tiktok\.com', r'instagram\.com', r'pinterest\.com', r'threads\.net',
    r'yahoo\.com', r'msn\.com', r'aol\.com', r'oilprice\.com', r'elciudadano\.com',
    r'dailybeirut\.com', r'tv7israelnews\.com', r'newscord\.org',
    r'thesun\.co\.uk', r'dailymail\.co\.uk', r'mirror\.co\.uk', r'express\.co\.uk',
    r'blogspot\.com', r'wordpress\.com', r'substack\.com'
]

def is_trusted_source(source_name: str, link: str = "") -> bool:
    """Strictly validates that news items originate ONLY from verified, authoritative global/regional journalism."""
    src = (source_name or "").strip().lower()
    lnk = (link or "").strip().lower()

    # 1. Banned blacklisted domains and aggregators
    for bp in BANNED_PATTERNS:
        if re.search(bp, src) or re.search(bp, lnk):
            return False

    # 2. Trusted source name
    for sp in TRUSTED_SOURCE_PATTERNS:
        if re.search(sp, src):
            return True

    # 3. Trusted domain pattern
    for dp in TRUSTED_DOMAIN_PATTERNS:
        if re.search(dp, lnk):
            return True

    return False

AUTHORITY_PRIORITY = [
    "reuters", "associated press", "ap news", "ap", "bbc", "al jazeera", "cnn", "the guardian",
    "france 24", "dw", "the wall street journal", "wsj", "the new york times", "the times of israel",
    "the jerusalem post", "middle east monitor", "anadolu ajansı", "fox 59", "thecanadianpress"
]

def clean_title(title: str) -> str:
    """Removes source attribution suffix (e.g. ' - Fox 59', ' | Reuters') and common noise."""
    if not title:
        return ""
    t = title
    if " - " in t:
        parts = t.rsplit(" - ", 1)
        if len(parts[1].strip()) <= 45:
            t = parts[0].strip()
    if " | " in t:
        parts = t.rsplit(" | ", 1)
        if len(parts[1].strip()) <= 45:
            t = parts[0].strip()
    return t

def normalize_word(w: str) -> str:
    w = w.lower()
    if w in ("programme", "programmes"): return "program"
    if w in ("offering", "offers", "offered"): return "offer"
    if w in ("rewards", "rewarded"): return "reward"
    if w in ("clashes", "clashed", "clashing"): return "clash"
    if w in ("battles", "battling", "battled"): return "battle"
    if w in ("strikes", "striking", "struck"): return "strike"
    if w in ("attacks", "attacking", "attacked"): return "attack"
    if w in ("kills", "killed", "killing"): return "kill"
    if w in ("warns", "warning", "warned"): return "warn"
    if w in ("prepares", "preparing", "prepared"): return "prepare"
    if w in ("questions", "questioning", "questioned"): return "question"
    if w in ("claims", "claiming", "claimed"): return "claim"
    if w.endswith("s") and len(w) > 4:
        w = w[:-1]
    return w

def get_story_tokens(title: str) -> set:
    base = clean_title(title).lower()
    base = re.sub(r'\b(united states|u\.s\.|u\.s)\b', 'us', base)
    words = re.findall(r'[a-zA-Z0-9]+', base)
    tokens = set()
    for w in words:
        if len(w) > 2 and w not in DEDUP_STOP_WORDS:
            tokens.add(normalize_word(w))
    return tokens

def are_similar_stories(a1: dict, a2: dict) -> bool:
    """Determines whether two articles are syndications or duplicate reports of the exact same event."""
    l1 = a1.get("link", "").strip()
    l2 = a2.get("link", "").strip()
    if l1 and l2 and l1 == l2:
        return True

    ct1 = clean_title(a1.get("title_en", "")).lower()
    ct2 = clean_title(a2.get("title_en", "")).lower()
    k1 = re.sub(r'[^a-zA-Z0-9]', '', ct1)
    k2 = re.sub(r'[^a-zA-Z0-9]', '', ct2)
    if k1 and k2 and k1 == k2:
        return True

    kh1 = re.sub(r'\s+', '', a1.get("title_kh", ""))
    kh2 = re.sub(r'\s+', '', a2.get("title_kh", ""))
    if kh1 and kh2 and len(kh1) > 15 and kh1 == kh2:
        return True

    t1 = get_story_tokens(a1.get("title_en", ""))
    t2 = get_story_tokens(a2.get("title_en", ""))
    if len(t1) >= 3 and len(t2) >= 3:
        overlap = t1.intersection(t2)
        union = t1.union(t2)
        jaccard = len(overlap) / len(union) if union else 0
        
        nums1 = set(re.findall(r'\d+', ct1))
        nums2 = set(re.findall(r'\d+', ct2))
        shared_nums = nums1.intersection(nums2)
        
        if shared_nums and len(overlap) >= 3 and jaccard >= 0.28:
            return True

        if jaccard >= 0.42 or len(overlap) >= 5:
            return True

    return False

def get_source_score(article: dict) -> int:
    """Calculates article quality score to select the most authoritative report for syndicated stories."""
    src = (article.get("source") or "").lower()
    score = 10
    for idx, auth in enumerate(AUTHORITY_PRIORITY):
        if auth in src:
            score = 100 - idx
            break
    img = article.get("image", "").strip()
    if img and not any(bad in img.lower() for bad in ["placeholder", "default", "icon"]):
        score += 5
    if len(article.get("summary_kh", "")) > 60:
        score += 2
    cat = (article.get("category") or "").strip()
    if cat and cat != "all":
        score += 1
    if article.get("tier") == "full":
        score += 50
    elif article.get("tier") == "brief":
        score += 10
    if article.get("byline"):
        score += 15
    if article.get("is_breaking_alert"):
        score += 20
    return score

def deduplicate_news_cluster(articles_list: list) -> list:
    """Fast O(N) inverted-index clustering deduplication: keeps only 1 authoritative version of any syndicated story."""
    if not articles_list:
        return []

    sorted_arts = sorted(articles_list, key=lambda a: -float(a.get("timestamp", 0) or 0))
    unique_articles = []
    unique_meta = []  # (link, k_en, kh, tokens, nums, score)
    seen_links = {}
    seen_k = {}
    seen_kh = {}
    token_index = {}

    def _build_meta(art: dict):
        link = (art.get("link") or "").strip()
        ct = clean_title(art.get("title_en") or "").lower()
        k_en = re.sub(r'[^a-zA-Z0-9]', '', ct)
        kh = re.sub(r'\s+', '', art.get("title_kh") or "")
        if len(kh) <= 15:
            kh = ""
        tokens = get_story_tokens(art.get("title_en") or "")
        nums = set(re.findall(r'\d+', ct)) if tokens else set()
        return (link, k_en, kh, tokens, nums, get_source_score(art))

    def _index_at(idx: int, meta: tuple):
        link, k_en, kh, tokens, _, _ = meta
        if link:
            seen_links[link] = idx
        if k_en:
            seen_k[k_en] = idx
        if kh:
            seen_kh[kh] = idx
        for tok in tokens:
            bucket = token_index.get(tok)
            if bucket is None:
                token_index[tok] = {idx}
            else:
                bucket.add(idx)

    def _unindex_at(idx: int, old_meta: tuple):
        link, k_en, kh, tokens, _, _ = old_meta
        if link and seen_links.get(link) == idx:
            seen_links.pop(link, None)
        if k_en and seen_k.get(k_en) == idx:
            seen_k.pop(k_en, None)
        if kh and seen_kh.get(kh) == idx:
            seen_kh.pop(kh, None)
        for tok in tokens:
            bucket = token_index.get(tok)
            if bucket is not None:
                bucket.discard(idx)

    for art in sorted_arts:
        meta = _build_meta(art)
        link, k_en, kh, tokens, nums, score = meta
        found_idx = -1

        if link and link in seen_links:
            found_idx = seen_links[link]
        elif k_en and k_en in seen_k:
            found_idx = seen_k[k_en]
        elif kh and kh in seen_kh:
            found_idx = seen_kh[kh]
        elif len(tokens) >= 3:
            cand_counts = {}
            for tok in tokens:
                bucket = token_index.get(tok)
                if bucket:
                    for idx in bucket:
                        cand_counts[idx] = cand_counts.get(idx, 0) + 1
            for idx in sorted(cand_counts):
                if cand_counts[idx] < 2:
                    continue
                ex_meta = unique_meta[idx]
                ex_tokens = ex_meta[3]
                if len(ex_tokens) < 3:
                    continue
                overlap_cnt = cand_counts[idx]
                union_cnt = len(tokens) + len(ex_tokens) - overlap_cnt
                jaccard = overlap_cnt / union_cnt if union_cnt else 0.0
                if nums and ex_meta[4] and (nums & ex_meta[4]) and overlap_cnt >= 3 and jaccard >= 0.28:
                    found_idx = idx
                    break
                if jaccard >= 0.42 or overlap_cnt >= 5:
                    found_idx = idx
                    break

        if found_idx == -1:
            new_idx = len(unique_articles)
            unique_articles.append(art)
            unique_meta.append(meta)
            _index_at(new_idx, meta)
        else:
            if score > unique_meta[found_idx][5]:
                _unindex_at(found_idx, unique_meta[found_idx])
                unique_articles[found_idx] = art
                unique_meta[found_idx] = meta
                _index_at(found_idx, meta)

    return unique_articles

def load_news_database() -> list:
    """Loads stored news from disk, strictly pruning any items older than 7 days, enforcing unique images, and deduplicating wire stories."""
    if not os.path.exists(NEWS_DB_FILE):
        return []
    try:
        with open(NEWS_DB_FILE, "rb") as f:
            raw = f.read()
        s = raw.decode("utf-8", errors="replace")
        data = json.loads(s, strict=False)
        if isinstance(data, list):
            now_ts = time.time()
            seen_imgs = set()
            valid = []
            for a in data:
                if not isinstance(a, dict): continue
                if (now_ts - a.get("timestamp", 0)) > RETENTION_SECONDS: continue
                if not is_trusted_source(a.get("source", ""), a.get("link", "")): continue
                img = a.get("image", "").strip()
                if not img or any(bad in img.lower() for bad in BAD_FALLBACK_PATTERNS): continue
                if img in seen_imgs: continue
                seen_imgs.add(img)
                valid.append(a)
            valid = deduplicate_news_cluster(valid)
            print(f"[*] Loaded {len(valid)} valid articles with unique images and zero duplicate stories (Purged {len(data) - len(valid)} duplicates or expired).")
            return valid
    except Exception as e:
        print(f"[!] Warning reading news database: {e}", file=sys.stderr)
    return []

def save_news_database(articles: list):
    """Saves valid articles to disk, strictly enforcing 100% unique authentic images, wire deduplication, and 7-day retention."""
    if not articles:
        return
    now_ts = time.time()
    seen_imgs = set()
    valid = []
    for a in articles:
        if not isinstance(a, dict): continue
        if (now_ts - a.get("timestamp", 0)) > RETENTION_SECONDS: continue
        if not is_trusted_source(a.get("source", ""), a.get("link", "")): continue
        img = a.get("image", "").strip()
        if not img or any(bad in img.lower() for bad in BAD_FALLBACK_PATTERNS): continue
        if img in seen_imgs: continue
        seen_imgs.add(img)
        valid.append(a)
    valid = deduplicate_news_cluster(valid)
    try:
        tmp_file = NEWS_DB_FILE + ".tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(valid, f, ensure_ascii=False, indent=2)
        replaced = False
        for _ in range(3):
            try:
                os.replace(tmp_file, NEWS_DB_FILE)
                replaced = True
                break
            except Exception:
                time.sleep(0.1)
        if not replaced:
            with open(NEWS_DB_FILE, "w", encoding="utf-8") as f:
                json.dump(valid, f, ensure_ascii=False, indent=2)
            try:
                if os.path.exists(tmp_file): os.remove(tmp_file)
            except Exception:
                pass
    except Exception as e:
        print(f"[!] Error saving news database: {e}", file=sys.stderr)

# Load existing database immediately on module import
_initial_db = load_news_database()
if _initial_db:
    _max_ts = max(float(a.get("timestamp", 0) or 0) for a in _initial_db)
    with _CACHE_LOCK:
        ARTICLES_CACHE["data"] = _initial_db
        ARTICLES_CACHE["timestamp"] = min(time.time(), _max_ts) if _max_ts > 0 else 0

def refine_journalistic_khmer(text: str) -> str:
    """Polishes machine-translated phrases into natural, elegant journalistic Khmer."""
    # Remove zero-width spaces common in Khmer text segmentation
    text = text.replace('\u200b', '')
    
    replacements = [
        # Naval and Warship military terms
        (r'សម្រាប់\s*អ្នកបំបាំងកាយ\s*ដែល\s*មាន\s*អាវុធ\s*គ្មាន\s*មនុស្ស\s*បើក\s*នាពេលអនាគត', 'សម្រាប់នាវាពិឃាតជំនាន់ថ្មី បំពាក់ប្រព័ន្ធដ្រូន និងបច្ចេកវិទ្យាបំបាំងកាយ'),
        (r'សម្រាប់\s*យន្តហោះ\s*បំបាំងកាយ\s*ដែល\s*មាន\s*អាវុធ\s*គ្មាន\s*មនុស្ស\s*បើក\s*នាពេលអនាគត', 'សម្រាប់នាវាពិឃាតជំនាន់ថ្មី បំពាក់ប្រព័ន្ធដ្រូន និងបច្ចេកវិទ្យាបំបាំងកាយ'),
        (r'សម្រាប់\s*អ្នកបំបាំងកាយ', 'សម្រាប់នាវាពិឃាតបំបាំងកាយ'),
        (r'អ្នកបំបាំងកាយ', 'បច្ចេកវិទ្យាបំបាំងកាយ'),
        (r'ដែលមានអាវុធគ្មានមនុស្សបើក', 'បំពាក់ប្រព័ន្ធដ្រូនប្រយុទ្ធ'),
        (r'អាវុធគ្មានមនុស្សបើក', 'ប្រព័ន្ធដ្រូនយោធា'),
        (r'អ្នកបំផ្លាញ\s*នាពេលអនាគត', 'នាវាពិឃាតជំនាន់អនាគត'),
        (r'អ្នកបំផ្លាញ', 'នាវាពិឃាត'),
        (r'នាវាពិឃាតនាពេលអនាគត', 'នាវាពិឃាតជំនាន់អនាគត'),
        (r'នេះជាគំនិតរបស់\s*Naval Group', 'ក្រុមហ៊ុន Naval Group បង្ហាញប្លង់គំរូ'),
        (r'គំនិតរបស់\s*Naval Group', 'ប្លង់គំរូនាវាចម្បាំងរបស់ក្រុមហ៊ុន Naval Group'),

        # Air & Land Military terms
        (r'បង្ហាញពីទេវកថា\s*នៃ', 'ច្រានចោលការយល់ខុសអំពី'),
        (r'បង្ហាញពីទេវកថា', 'បំបែកការយល់ច្រឡំ'),
        (r'ទេវកថានៃ', 'ការយល់ខុសអំពី'),
        (r'យន្តហោះគ្មានមនុស្សបើកការពារអ៊ុយក្រែន', 'ប្រព័ន្ធដ្រូនការពារដែនអាកាសរបស់អ៊ុយក្រែន'),
        (r'យន្តហោះគ្មានមនុស្សបើក', 'ដ្រូន (Drone)'),
        (r'ជ័យជម្នះរបស់រុស្ស៊ីដែលជៀសមិនរួច', 'ជ័យជម្នះដែលថាមិនអាចជៀសរួចរបស់រុស្ស៊ី'),
        (r'ដែលជៀសមិនរួច', 'ដែលថាមិនអាចជៀសរួច'),
        (r'ក្រុមប្រឹក្សាអាត្លង់ទិក', 'វិទ្យាស្ថាន Atlantic Council'),
        (r'វិទ្យាស្ថានសម្រាប់ការសិក្សាសង្គ្រាម', 'វិទ្យាស្ថានសិក្សាសង្គ្រាម (ISW)'),
        (r'ការអាប់ដេតបន្តផ្ទាល់', 'បច្ចុប្បន្នភាពទាន់ហេតុការណ៍'),
        (r'បាក់ឆ្អឹង', 'ស៊ីសងកម្លាំងយ៉ាងស្រួចស្រាល់'),
        (r'បានចាប់ផ្តើមសង្រ្គាមជាមួយគ្នា', 'បានរួមគ្នាបើកយុទ្ធនាការសង្គ្រាម'),
        (r'មានភាពខុសប្លែកគ្នា', 'មានភាពខ្វែងគំនិតគ្នាខាងយុទ្ធសាស្ត្រ'),
        (r'ដៃខ្ពស់', 'ឧត្តមភាពយោធាលើសមរភូមិ'),
        (r'បម្រាមអាវុធគីមី', 'បម្រាមនៃការប្រើប្រាស់អាវុធគីមី'),
        (r'ការរៀនដោយគ្មានការហូរឈាម', 'ការដកស្រង់បទពិសោធន៍ដោយមិនបាច់បង្ហូរឈាម'),
        (r'ជាប់គាំងលើសមរភូមិ', 'ការជាប់គាំងលើខ្សែត្រៀមសមរភូមិ'),
        (r'ក្នុងទីក្រុង\s*Darfur', 'នៅតំបន់ដាហ្វួរ (Darfur)'),
        (r'Darfur', 'ដាហ្វួរ (Darfur)'),
        (r'Kordofan', 'ខ័រដូហ្វាន (Kordofan)'),
        (r'មី​យ៉ាន់​ម៉ា​?', 'មីយ៉ាន់ម៉ា'),
        (r'មី​យ៉ាន់​ម៉ា', 'មីយ៉ាន់ម៉ា'),
        (r'ស៊ូ​ដង់', 'ស៊ូដង់'),
        (r'រដ្ឋបាល\s*Trump', 'រដ្ឋបាលលោក ត្រាំ (Trump)'),
        (r'រដ្ឋប្រហារ\s*សម្លាប់មនុស្ស', 'រដ្ឋប្រហារយោធាបានសម្លាប់មនុស្ស'),

        # Quotes, Idioms and Journalistic Collocations
        (r"""['"]?ការភ័យខ្លាចដ៏?ធំបំផុតរបស់ខ្ញុំត្រូវបាន([^'"]+)['"]?\s*[:៖]\s*""", r'«អ្វីដែលខ្ញុំខ្លាចបំផុត គឺខ្លាចត្រូវគេ\1»៖ '),
        (r'របៀបដែល\s*(.*?)\s*ត្រូវបានជម្លៀស\s*ដោយ([^\s]+)', r'ដំណើររឿងនៃការជម្លៀស\1 ដោយប្រើ\2'),
        (r'របៀបដែល\s*(.*?)\s*ត្រូវបានជម្លៀស', r'ដំណើររឿងនៃការជម្លៀស\1'),
        (r'ពាណិជ្ជករ\s*([^\s]+)\s*បានស្តីបន្ទោស', r'និងក្រុម \1 បានទម្លាក់កំហុសដាក់គ្នាទៅវិញទៅមក'),
        (r'ពាណិជ្ជកម្មស្តីបន្ទោស', 'ទម្លាក់កំហុសដាក់គ្នា'),
        (r'ការប្រណាំងអាវុធ\s*មជ្ឈមណ្ឌលទិន្នន័យ', 'ការប្រកួតប្រជែងបង្កើតមជ្ឈមណ្ឌលទិន្នន័យ (Data Center)'),
        (r'បានវាយផ្អាក', 'ត្រូវបានផ្អាកជាបណ្តោះអាសន្ន'),
        (r'បានផ្អាក', 'ត្រូវបានផ្អាកមួយរយៈ'),
        (r'រាប់\s*Mediazona\s*បានធ្វើបច្ចុប្បន្នភាព', 'របាយការណ៍ធ្វើបច្ចុប្បន្នភាពរបស់ Mediazona'),
        (r'រុស្ស៊ីចាញ់ក្នុងសង្គ្រាមជាមួយអ៊ុយក្រែន', 'ទិន្នន័យទាហានរុស្ស៊ីដែលបានពលីក្នុងសង្គ្រាមនៅអ៊ុយក្រែន'),
        (r'វាស្តាប់ទៅមិនសមហេតុផលព្រោះវាជា[។\.]?', 'រឿងដែលស្តាប់ទៅហាក់ដូចជាមិនគួរឱ្យជឿ ប៉ុន្តែអាចកើតឡើងពិតប្រាកដ'),
        (r'នៅក្នុងធាតុរបស់គាត់', 'បង្ហាញទឹកព្រះទ័យរីករាយ'),
        (r'គ្មានឆ័ត្រទេ\s*ប៉ុន្តែ', 'ទោះបីគ្មានឆ័ត្របាំងភ្លៀង ក៏នៅតែ'),
        (r'រថក្រោះដុតនៅ', 'នាវាដឹកប្រេងឆេះនៅ'),
        (r'ចំពេលមានការភ័យខ្លាចនៃ', 'ដោយសារការព្រួយបារម្ភពី'),
        (r'ចំពេលមានការភ័យខ្លាច', 'ខណៈកំពុងបារម្ភពី'),
        (r'បង្កើតការភ័យខ្លាច', 'បង្កការព្រួយបារម្ភ'),
        (r'ជំរុញឱ្យមានការភ័យខ្លាច', 'បង្កើនការព្រួយបារម្ភ'),
        (r'បង្កឱ្យមានការភ័យខ្លាច', 'បង្កការព្រួយបារម្ភ'),
        (r'ការភ័យខ្លាចនៃការបែងចែក', 'ការព្រួយបារម្ភពីការបែកបាក់ទឹកដី'),
        (r'ការភ័យខ្លាចបំបែក', 'ការព្រួយបារម្ភពីការបែកបាក់ផ្ទៃក្នុង'),
        (r'ការប្រេះឆារបស់គណបក្សប្រជាជន', "ភាពខ្វែងគំនិតគ្នាក្នុងគណបក្សប្រជាជន (People's Party)"),
        (r'បោសសម្អាតទៅរកជ័យជម្នះ', 'ដណ្តើមបានជ័យជម្នះយ៉ាងភ្លូកទឹកភ្លូកដី'),
        (r'បេសកកម្មមិនអាចទៅរួច', 'បេសកកម្មដ៏លំបាកស្ទើរមិនអាចទៅរួច (Mission Impossible)'),
        (r'សង្រ្គាមយល់ដឹង', 'សង្គ្រាមចិត្តសាស្ត្រ (Cognitive Warfare)'),
        (r'សង្គ្រាមលើអ៊ីរ៉ង់កំពុងដកទ័ពជើងទឹកអាមេរិកចេញពីប៉ាស៊ីហ្វិកខាងលិច', 'ការផ្តោតលើជម្លោះអ៊ីរ៉ង់ កំពុងធ្វើឱ្យកម្លាំងទ័ពជើងទឹកអាមេរិកនៅប៉ាស៊ីហ្វិកខាងលិចថយចុះ'),
        (r'ដាក់ញត្តិ\s*NUG\s*សម្រាប់អត្តសញ្ញាណប័ណ្ណ', 'ដាក់ញត្តិទៅរដ្ឋាភិបាលរួបរួមជាតិ (NUG) ស្នើសុំអត្តសញ្ញាណប័ណ្ណ'),
        (r'អរគុណលោកស្រី\s*Melania Trump\s*សម្រាប់បទឈប់បាញ់', 'ថ្លែងអំណរគុណលោកស្រី Melania Trump ដែលបានជួយសម្របសម្រួលបទឈប់បាញ់'),
        (r'\bHouthis\b', 'ក្រុមហ៊ូធី (Houthis)'),
        (r'\bHezbollah\b', 'ក្រុមហេសបូឡា (Hezbollah)'),
        (r'\bHamas\b', 'ក្រុមហាម៉ាស (Hamas)'),
        (r'\bZelenskyy\b', 'លោក ហ្សេឡេនស្គី (Zelensky)'),
        (r'\bZelensky\b', 'លោក ហ្សេឡេនស្គី (Zelensky)'),
        (r'\bNetanyahu\b', 'លោក ណេតាញ៉ាហ៊ូ (Netanyahu)'),
        (r'លោក\s*Trump', 'លោក ត្រាំ (Trump)'),
        (r'លោក\s*Melania Trump', 'លោកស្រី Melania Trump'),
        (r'ក្រុម\s*ក្រុមហ៊ូធី', 'ក្រុមហ៊ូធី'),
        (r'លោក\s*លោក', 'លោក'),
        (r'ហាមឃាត់ការរាយការណ៍អំពីប្រព័ន្ធផ្សព្វផ្សាយ', 'ហាមឃាត់ការរាយការណ៍ក្នុងប្រព័ន្ធផ្សព្វផ្សាយ'),
        (r'ការរាយការណ៍អំពីប្រព័ន្ធផ្សព្វផ្សាយមួយចំនួន', 'ការរាយការណ៍ប្រភេទមួយចំនួនក្នុងប្រព័ន្ធផ្សព្វផ្សាយ'),
        (r'ហាមឃាត់ប្រព័ន្ធផ្សព្វផ្សាយពីការ', 'ហាមឃាត់ប្រព័ន្ធផ្សព្វផ្សាយមិនឱ្យ'),
        (r'Dmytro Lytvyn', 'លោក Dmytro Lytvyn ទីប្រឹក្សាប្រធានាធិបតី'),
        (r'Vitali Klitschko', 'លោក Vitali Klitschko អភិបាលក្រុងកៀវ'),
    ]
    for pattern, repl in replacements:
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE)
    return text

def translate_to_khmer(text: str) -> str:
    if not text:
        return ""
        
    clean_text = text.strip()
    # Strip trailing " - Source Name" if present (e.g. " - Sudan Tribune")
    if " - " in clean_text:
        parts = clean_text.rsplit(" - ", 1)
        if len(parts[1]) < 35:
            clean_text = parts[0].strip()

    if any("\u1780" <= ch <= "\u17ff" for ch in clean_text):
        return clean_text

    if clean_text in TRANSLATION_CACHE and TRANSLATION_CACHE[clean_text]:
        return TRANSLATION_CACHE[clean_text]
    if text in TRANSLATION_CACHE and TRANSLATION_CACHE[text]:
        return TRANSLATION_CACHE[text]
        
    api_key = os.environ.get("GEMINI_API_KEY")
    if api_key:
        try:
            from google import genai
            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model="gemini-3.8-flash",
                contents=f"Translate this war news headline into natural, accurate journalistic Khmer. Avoid stiff or literal phrasing. Output ONLY the Khmer text:\n{clean_text}"
            )
            if resp.text and resp.text.strip():
                kh = refine_journalistic_khmer(resp.text.strip())
                TRANSLATION_CACHE[clean_text] = kh
                TRANSLATION_CACHE[text] = kh
                save_translations()
                return kh
        except Exception:
            pass

    # Multi-client Google Translate fallback (dict-chrome-ex, webapp, gtx)
    clients = ["dict-chrome-ex", "webapp", "gtx"]
    for c in clients:
        try:
            url = f"https://translate.googleapis.com/translate_a/single?client={c}&sl=en&tl=km&dt=t&q=" + urllib.parse.quote(clean_text)
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                kh = "".join([part[0] for part in data[0] if part[0]])
                if kh.strip():
                    refined = refine_journalistic_khmer(kh.strip())
                    TRANSLATION_CACHE[clean_text] = refined
                    TRANSLATION_CACHE[text] = refined
                    save_translations()
                    return refined
        except Exception:
            continue

    # Fallback to MyMemory API
    try:
        url = f"https://api.mymemory.translated.net/get?q={urllib.parse.quote(clean_text)}&langpair=en|km"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            kh = data.get("responseData", {}).get("translatedText", "")
            if kh and kh.strip() and kh.strip().lower() != clean_text.lower():
                refined = refine_journalistic_khmer(kh.strip())
                TRANSLATION_CACHE[clean_text] = refined
                TRANSLATION_CACHE[text] = refined
                save_translations()
                return refined
    except Exception:
        pass

    # Dictionary fallback for common words if all external APIs fail
    t_low = clean_text.lower()
    fallback_trans = clean_text
    word_map = [
        ("sudanese army advances in darfur and kordofan, senior officer says", "មន្ត្រីជាន់ខ្ពស់បញ្ជាក់៖ កងទ័ពស៊ូដង់បានវាយរុលទៅមុខក្នុងតំបន់ដាហ្វួរ និងខ័រដូហ្វាន"),
        ("the trump administration's shift on myanmar is a disastrous decision", "ការផ្លាស់ប្តូរជំហររបស់រដ្ឋបាល Trump លើប្រទេសមីយ៉ាន់ម៉ា គឺជាការសម្រេចចិត្តដ៏មហន្តរាយ"),
        ("post-coup conflicts kill over 100,000 people in myanmar", "ជម្លោះក្រោយរដ្ឋប្រហារយោធាបានសម្លាប់មនុស្សជាង ១០ ម៉ឺននាក់នៅមីយ៉ាន់ម៉ា"),
        ("sudanese army advances in darfur", "កងទ័ពស៊ូដង់វាយរុលទៅមុខក្នុងតំបន់ដាហ្វួរ"),
        ("senior officer says", "មន្ត្រីជាន់ខ្ពស់យោធាបញ្ជាក់"),
        ("myanmar", "មីយ៉ាន់ម៉ា"),
        ("sudan", "ស៊ូដង់"),
        ("ukraine", "អ៊ុយក្រែន"),
        ("russia", "រុស្ស៊ី"),
    ]
    for en_w, km_w in word_map:
        if en_w in t_low:
            fallback_trans = fallback_trans.replace(en_w, km_w)
    
    return fallback_trans

def generate_khmer_summary(title_en: str, source: str, category_key: str, article_text: str = "", description: str = "", article_url: str = "") -> str:
    """
    Generates a 3-Tier authentic journalistic report in Khmer derived strictly
    from the original news source's content (article_text or RSS/meta description).
    100% faithful to the publisher's actual reporting. Zero legal/paywall boilerplate.
    """
    from media_extractor import _is_clean_text, extract_real_article_media

    cache_key = f"{title_en}|{category_key}"
    if cache_key in SUMMARY_CACHE and SUMMARY_CACHE[cache_key]:
        cached_val = SUMMARY_CACHE[cache_key]
        if not any(bad in cached_val for bad in ['អណ្តូងរ៉ែ', 'ជីកយករ៉ែទិន្នន័យ', 'លុបមាតិកាដោយប្រើមធ្យោបាយស្វ័យប្រវត្តិ', 'ផ្តល់អាជ្ញាប័ណ្ណសិទ្ធិ']):
            return cached_val

    kh_title = translate_to_khmer(title_en)
    
    # 1. Clean description (skip Google News HTML anchor repeats of title)
    clean_desc = ""
    if description:
        d_txt = re.sub(r'<[^>]+>', ' ', description).strip()
        d_txt = re.sub(r'\s+', ' ', d_txt)
        t_clean = re.sub(r'\s+', ' ', (title_en or '')).strip().lower()
        if _is_clean_text(d_txt) and t_clean not in d_txt.lower()[:len(t_clean)+5]:
            clean_desc = d_txt

    # 2. Extract substantive paragraphs from article_text if available
    body_paras = []
    if article_text:
        for p in article_text.split("\n\n"):
            p_clean = p.strip()
            if len(p_clean) > 40 and _is_clean_text(p_clean):
                body_paras.append(p_clean)

    # 3. If neither description nor body_paras is available, fetch article text + meta description
    if (not body_paras or not clean_desc) and article_url:
        try:
            media_info = extract_real_article_media(article_url, title_en, category_key)
            if not body_paras and media_info.get("article_text"):
                for p in media_info["article_text"].split("\n\n"):
                    p_clean = p.strip()
                    if len(p_clean) > 40 and _is_clean_text(p_clean):
                        body_paras.append(p_clean)
            if not clean_desc and media_info.get("description") and _is_clean_text(media_info["description"]):
                clean_desc = media_info["description"].strip()
        except Exception:
            pass

    kh_paras = []

    # TIER 1: When 3 or more substantive paragraphs exist from the original news publisher
    if len(body_paras) >= 3:
        total_p = len(body_paras)
        p_len1 = max(1, total_p // 3)
        p_len2 = max(1, (total_p - p_len1) // 2)

        part1_en = " ".join(body_paras[:p_len1])
        part2_en = " ".join(body_paras[p_len1:p_len1 + p_len2])
        part3_en = " ".join(body_paras[p_len1 + p_len2:])

        kh1 = translate_to_khmer(part1_en)
        lead_kh = f"យោងតាមសេចក្តីរាយការណ៍ផ្ទាល់ពី {source} ជុំវិញ «{kh_title}»៖ {kh1}"
        kh_paras.append(lead_kh)

        kh2 = translate_to_khmer(part2_en)
        if kh2:
            kh_paras.append(kh2)

        kh3 = translate_to_khmer(part3_en)
        if kh3:
            kh_paras.append(kh3)

    # TIER 2: When only 1 or 2 paragraphs or meta/RSS description exist (Quick Brief)
    elif body_paras or clean_desc:
        brief_en = " ".join(body_paras) if body_paras else clean_desc
        kh_brief = translate_to_khmer(brief_en)
        lead_kh = f"យោងតាមសេចក្តីរាយការណ៍បឋមពី {source} ជុំវិញ «{kh_title}»៖ {kh_brief}"
        kh_paras.append(lead_kh)

    # TIER 3: When no body or description is available
    else:
        return ""

    summary = "\n\n".join(kh_paras)
    SUMMARY_CACHE[cache_key] = summary
    return summary

def fetch_category_news(category_key: str, count: int = 12):
    cat = CONFLICT_CATEGORIES.get(category_key, CONFLICT_CATEGORIES["all"])
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    
    items = []
    seen_titles = set()
    now_utc = datetime.datetime.now(timezone.utc)
    max_age_hours = 168.0  # Allow up to 7 days for This Week archive (168 hours)

    from media_extractor import extract_real_article_media

    # 1. First fetch from direct major feeds providing authentic original photos (BBC, TWZ, NYT, Khmer Times, CNBC, etc.)
    direct_sources = DIRECT_CATEGORY_FEEDS.get(category_key, [])
    direct_added = 0
    for feed_url, source_name, filter_fn in direct_sources:
        feed_added = 0
        feed_meta_fetches = 0
        try:
            req = urllib.request.Request(feed_url, headers=headers)
            with urllib.request.urlopen(req, timeout=6) as resp:
                root = ET.fromstring(resp.read())
                for el in root.findall(".//item"):
                    title = el.findtext("title", default="").strip()
                    if not title or title.lower() in seen_titles:
                        continue
                    if not filter_fn(title):
                        continue
                        
                    pub_date = el.findtext("pubDate", default="").strip()
                    pub_dt = parse_rfc_date(pub_date)
                    age_hours = (now_utc - pub_dt).total_seconds() / 3600.0
                    
                    if age_hours > max_age_hours:
                        continue
                        
                    link = el.findtext("link", default="").strip()
                    desc = el.findtext("description", default="").strip()
                    media_info = {}
                    real_photos, is_real, direct_video = extract_all_real_photos_from_item(el)
                    if not real_photos and link and feed_meta_fetches < 3:
                        feed_meta_fetches += 1
                        media_info = extract_real_article_media(link, title)
                        m_imgs = media_info.get("images") or ([media_info.get("image")] if media_info.get("image") else [])
                        real_photos = [u for u in m_imgs if u and not any(bad in u.lower() for bad in BAD_FALLBACK_PATTERNS)]
                        if not direct_video and media_info.get("video_url"):
                            direct_video = media_info.get("video_url")
                        if media_info.get("real_url"):
                            link = media_info.get("real_url")
                    if not real_photos:
                        continue
                        
                    kh_title = translate_to_khmer(title)
                    kh_summary = generate_khmer_summary(title, source_name, category_key, article_text=media_info.get("article_text", ""), description=media_info.get("description", "") or desc, article_url=link)
                    is_nuclear = bool(category_key == "nuclear" or any(k in title.lower() for k in ['nuclear', 'atomic', 'radiation', 'uranium', 'plutonium', 'warhead', 'icbm', 'nuke']))
                    
                    video_url = direct_video or ARTICLE_VIDEO_CACHE.get(title.strip().lower(), "")
                    has_video = bool(video_url)

                    tier = "full" if len(kh_summary.split("\n\n")) >= 3 else ("brief" if kh_summary else "headline")
                    seen_titles.add(title.lower())
                    items.append({
                        "title_en": title,
                        "title_kh": kh_title,
                        "summary_kh": kh_summary,
                        "tier": tier,
                        "byline": media_info.get("byline", ""),
                        "published_time": media_info.get("published_time", ""),
                        "link": link,
                        "source": source_name,
                        "pubDate": pub_date,
                        "pubDate_kh": format_khmer_relative_date(pub_dt),
                        "pubDate_full_kh": format_khmer_full_date(pub_dt),
                        "timestamp": pub_dt.timestamp(),
                        "image": real_photos[0],
                        "images": real_photos,
                        "is_real_image": True,
                        "video_url": video_url,
                        "has_video": has_video,
                        "category": category_key,
                        "category_kh": cat["title_kh"],
                        "category_flag": cat.get("flag_url", ""),
                        "is_nuclear": is_nuclear,
                        "weekday_kh": KH_DAYS[pub_dt.astimezone(timezone(timedelta(hours=7))).weekday()]
                    })
                    feed_added += 1
                    direct_added += 1
                    if feed_added >= 4:
                        break
            if direct_added >= 12:
                break
        except Exception as e:
            print(f"[!] Direct feed error for {source_name}: {e}", file=sys.stderr)

    # 2. Fetch from Google News RSS for live, breaking news from the past hours
    try:
        from media_extractor import extract_real_article_media
        encoded = urllib.parse.quote(cat["query"])
        feed_url = f"https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"
        req = urllib.request.Request(feed_url, headers=headers)
        with urllib.request.urlopen(req, timeout=7) as resp:
            root = ET.fromstring(resp.read())
            gnews_raw = []
            for el in root.findall(".//item"):
                title = el.findtext("title", default="").strip()
                if not title or title.lower() in seen_titles:
                    continue
                    
                pub_date = el.findtext("pubDate", default="").strip()
                pub_dt = parse_rfc_date(pub_date)
                age_hours = (now_utc - pub_dt).total_seconds() / 3600.0
                
                # Skip stale articles older than max allowed age
                if age_hours > max_age_hours:
                    continue

                link = el.findtext("link", default="").strip()
                desc = el.findtext("description", default="").strip()
                source = el.findtext("source", default="International News").strip()
                
                if " - " in title:
                    parts = title.rsplit(" - ", 1)
                    if len(parts[1].strip()) <= 45:
                        if source == "International News" or not source:
                            source = parts[1].strip()
                        title = parts[0].strip()

                if not is_trusted_source(source, link):
                    continue

                seen_titles.add(title.lower())
                gnews_raw.append({
                    "title": title,
                    "source": source,
                    "link": link,
                    "description": desc,
                    "pub_date": pub_date,
                    "pub_dt": pub_dt
                })
                if len(gnews_raw) >= max(count - len(items) + 2, 6):
                    break

            def process_gnews(cand):
                try:
                    media_info = extract_real_article_media(cand["link"], cand["title"], category_key)
                    img = media_info.get("image")
                    imgs = media_info.get("images") or ([img] if img else [])
                    if not img or not imgs or any(bad in str(img).lower() for bad in ["faaz-missile", "placeholder", "blank", "pixel"]):
                        # Strictly skip candidate without authentic publisher photography
                        return None

                    real_link = media_info.get("real_url") or cand["link"]
                    if not is_trusted_source(cand["source"], real_link):
                        return None
                    kh_title = translate_to_khmer(cand["title"])
                    kh_summary = generate_khmer_summary(cand["title"], cand["source"], category_key, article_text=media_info.get("article_text", ""), description=media_info.get("description", "") or cand.get("description", ""), article_url=real_link)
                    is_nuclear = bool(category_key == "nuclear" or any(k in cand["title"].lower() for k in ['nuclear', 'atomic', 'radiation', 'uranium', 'plutonium', 'warhead', 'icbm', 'nuke']))
                    
                    v_url = media_info.get("video_url") or ARTICLE_VIDEO_CACHE.get(cand["title"].strip().lower(), "")
                    has_v = bool(v_url)
                    pub_dt = cand["pub_dt"]

                    tier = "full" if len(kh_summary.split("\n\n")) >= 3 else ("brief" if kh_summary else "headline")
                    return {
                        "title_en": cand["title"],
                        "title_kh": kh_title,
                        "summary_kh": kh_summary,
                        "tier": tier,
                        "byline": media_info.get("byline", ""),
                        "published_time": media_info.get("published_time", ""),
                        "link": media_info.get("real_url") or cand["link"],
                        "source": cand["source"],
                        "pubDate": cand["pub_date"],
                        "pubDate_kh": format_khmer_relative_date(pub_dt),
                        "pubDate_full_kh": format_khmer_full_date(pub_dt),
                        "timestamp": pub_dt.timestamp(),
                        "image": img,
                        "images": imgs,
                        "is_real_image": True,
                        "video_url": v_url,
                        "has_video": has_v,
                        "category": category_key,
                        "category_kh": cat["title_kh"],
                        "category_flag": cat.get("flag_url", ""),
                        "is_nuclear": is_nuclear,
                        "weekday_kh": KH_DAYS[pub_dt.astimezone(timezone(timedelta(hours=7))).weekday()]
                    }
                except Exception as e:
                    print(f"[!] process_gnews error: {e}", file=sys.stderr)
                    return None

            if gnews_raw:
                is_render = bool(os.environ.get("RENDER"))
                max_subworkers = min(len(gnews_raw), 2) if is_render else min(len(gnews_raw), 6)
                with concurrent.futures.ThreadPoolExecutor(max_workers=max_subworkers) as pool:
                    gnews_resolved = [r for r in pool.map(process_gnews, gnews_raw) if r is not None]
                    items.extend(gnews_resolved)

    except Exception as e:
        print(f"[!] Error fetching {category_key} from Google News: {e}", file=sys.stderr)
        
    # Sort strictly newest first (highest timestamp to lowest)
    items.sort(key=lambda x: x.get("timestamp", 0), reverse=True)
    return items

_NEWS_SCRAPE_LOCK = threading.Lock()
_IS_NEWS_SCRAPING = False
_CAT_LAST_SCRAPE = {}
with _CACHE_LOCK:
    for _a in (ARTICLES_CACHE.get("data") or []):
        _c = _a.get("category")
        _t = float(_a.get("timestamp", 0) or 0)
        if _c and _t > _CAT_LAST_SCRAPE.get(_c, 0):
            _CAT_LAST_SCRAPE[_c] = _t
    if ARTICLES_CACHE.get("timestamp", 0):
        _CAT_LAST_SCRAPE["all"] = float(ARTICLES_CACHE["timestamp"])

def _execute_full_news_scrape(target_category: str = "all") -> list:
    """Performs full background scraping pipeline, merges with alerts, enforces 7-day retention, and updates ARTICLES_CACHE and news_database.json."""
    now = time.time()
    is_render = bool(os.environ.get("RENDER"))
    all_articles = []
    if target_category == "security":
        cats_to_fetch = ["security", "ukraine", "middle_east", "thailand", "nuclear", "myanmar", "sudan"]
    elif target_category != "all" and target_category in CONFLICT_CATEGORIES:
        cats_to_fetch = [target_category]
    else:
        cats_to_fetch = [
            "all", "national", "politics", "economy", "security", "tech", "environment",
            "ukraine", "middle_east", "thailand", "nuclear", "myanmar", "sudan"
        ]
    
    # On Render, limit category worker concurrency to 2 to stay well within 512MB RAM
    worker_count = min(2, len(cats_to_fetch)) if is_render else min(5, len(cats_to_fetch))
    fetch_limit = 8 if is_render else 10
    with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as executor:
        future_to_cat = {executor.submit(fetch_category_news, k, fetch_limit): k for k in cats_to_fetch}
        for future in concurrent.futures.as_completed(future_to_cat):
            cat_k = future_to_cat[future]
            try:
                res_items = future.result()
                _CAT_LAST_SCRAPE[cat_k] = time.time()
                if res_items:
                    all_articles.extend(res_items)
                    # Progressive cache merge so visitors immediately see fresh today news within seconds of wake-up
                    with _CACHE_LOCK:
                        existing_snap = list(ARTICLES_CACHE.get("data", []) or [])
                    prog_pool = deduplicate_news_cluster(res_items + existing_snap)
                    prog_pool.sort(key=lambda x: float(x.get("timestamp", 0)), reverse=True)
                    with _CACHE_LOCK:
                        ARTICLES_CACHE["data"] = prog_pool
            except Exception as e:
                print(f"[!] Worker error ({cat_k}): {e}", file=sys.stderr)
        
    if target_category != "all":
        with _CACHE_LOCK:
            existing_others = [a for a in (ARTICLES_CACHE.get("data", []) or []) if a.get("category") != target_category]
        all_articles.extend(existing_others)

    # Merge newly scraped articles with existing historical articles so no past stories are dropped
    with _CACHE_LOCK:
        existing_historical = list(ARTICLES_CACHE.get("data", []) or [])
    if not existing_historical:
        existing_historical = load_news_database()
    combined_pool = all_articles + (existing_historical if isinstance(existing_historical, list) else [])
    
    # Strictly deduplicate across all categories using intelligent news cluster deduplication
    deduped = deduplicate_news_cluster(combined_pool)

    # Inject breaking war alerts from alert_watcher so that ANY article popping in notifications is guaranteed on the page
    try:
        hot_alerts = alert_watcher.get_recent_alerts(limit=35)
        seen_links = set(a.get("link", "").strip() for a in deduped if a.get("link"))
        seen_titles = set(re.sub(r'[^a-zA-Z0-9]', '', a.get("title_en", "").lower()) for a in deduped if a.get("title_en"))
        for al in hot_alerts:
            t_low = (al.get("title_en", "") + " " + al.get("title_kh", "")).lower()
            if al.get("is_test") or "actively monitoring" in t_low or "alert system online" in t_low or al.get("source") == "Sothea Hot News Desk" or "localhost:5000" in al.get("link", ""):
                continue

            l_key = al.get("link", "").strip()
            t_key = re.sub(r'[^a-zA-Z0-9]', '', al.get("title_en", "").lower())
            if (l_key and l_key in seen_links) or (t_key and t_key in seen_titles):
                continue
                
            t_low = (al.get("title_en", "") + " " + al.get("title_kh", "")).lower()
            cat_key = "middle_east" if any(k in t_low for k in ["iran", "israel", "gaza", "lebanon", "middle east", "yemen", "houthi", "hormuz", "iraq", "syria"]) else \
                      "ukraine" if any(k in t_low for k in ["ukraine", "russia", "kyiv", "moscow", "kursk", "zelensky", "putin", "nato"]) else \
                      "sudan" if any(k in t_low for k in ["sudan", "khartoum", "darfur", "rsf"]) else \
                      "myanmar" if any(k in t_low for k in ["myanmar", "burma", "junta", "tatmadaw"]) else \
                      "thailand" if any(k in t_low for k in ["thailand", "bangkok", "thai"]) else \
                      "nuclear" if al.get("is_nuclear") else "ukraine"

            cat_info = CONFLICT_CATEGORIES.get(cat_key, CONFLICT_CATEGORIES["all"])

            # Determine timestamp
            ts_val = time.time()
            pub_date_str = al.get("pubDate", "")
            if pub_date_str:
                try:
                    dt_p = parse_rfc_date(pub_date_str)
                    ts_val = dt_p.timestamp()
                except Exception:
                    ts_val = time.time()
            elif al.get("timestamp"):
                try:
                    dt_p = datetime.datetime.strptime(al["timestamp"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=7)))
                    ts_val = dt_p.timestamp()
                except Exception:
                    ts_val = time.time()

            pub_dt_obj = datetime.datetime.fromtimestamp(ts_val, tz=timezone.utc)

            from media_extractor import extract_real_article_media

            orig_link = al.get("link", "")
            media_info = extract_real_article_media(orig_link, al.get("title_en", ""))

            alert_img = media_info.get("image") or al.get("image")
            alert_images = media_info.get("images") or al.get("images") or []
            alert_has_video = media_info.get("has_video", False)
            alert_video_url = media_info.get("video_url", "")
            real_link = media_info.get("real_url") or orig_link

            if not alert_img or any(bad in str(alert_img).lower() for bad in ["faaz-missile", "avenger-counter-drone", "three-brits-rescued", "next-gen-tanker"]):
                continue

            if not alert_images:
                alert_images = [alert_img] if alert_img else []

            existing_summary = al.get("summary_kh", "").strip()
            paras = [p.strip() for p in existing_summary.split("\n\n") if p.strip()]
            canned_phrases = [
                "កងកម្លាំងនៃភាគីទាំងសងខាងកំពុងប្រឈមមុខដាក់គ្នាយ៉ាងស្វិតស្វាញ",
                "ភាពតានតឹងបានកើនឡើងដល់កម្រិតប្រកាសអាសន្នខ្ពស់",
                "ប្រតិបត្តិការវាយប្រហារតាមដែនអាកាស និងការបាញ់មីស៊ីលឆ្លងដែនបានបន្តរង្គោះរង្គើតំបន់ទាំងមូល",
                "វិបត្តិសង្គ្រាមស៊ីវិលនៅស៊ូដង់ពាក់ព័ន្ធនឹង",
                "ស្ថានការណ៍ជម្លោះប្រដាប់អាវុធនៅមីយ៉ាន់ម៉ាពាក់ព័ន្ធនឹង",
                "ព្រឹត្តិការណ៍សំខាន់នៅប្រទេសថៃ និងតំបន់ព្រំដែនជុំវិញ",
                "ការវិវត្តយោធាជើងទឹកដ៏មានឥទ្ធិពល",
                "នៅលើសមរភូមិជាក់ស្តែង ការប៉ះទង្គិចគ្នា និងការប្រឈមមុខដាក់គ្នាបានបន្តបង្កើតសម្ពាធ",
                "កំពុងស្ថិតក្រោមការយកចិត្តទុកដាក់ និងតាមដានយ៉ាងដិតដល់",
                "ត្រូវបានចុះផ្សាយជាផ្លូវការដោយ",
                "អណ្តូងរ៉ែ",
                "ជីកយករ៉ែទិន្នន័យ",
                "លុបមាតិកាដោយប្រើមធ្យោបាយស្វ័យប្រវត្តិ",
                "ផ្តល់អាជ្ញាប័ណ្ណសិទ្ធិ"
            ]
            is_canned = any(phrase in existing_summary for phrase in canned_phrases)
            if len(paras) < 3 or is_canned:
                full_summary = generate_khmer_summary(
                    al.get("title_en", ""), 
                    al.get("source", "Breaking News Alert"), 
                    cat_key, 
                    article_text=media_info.get("article_text", ""), 
                    description=media_info.get("description", "") or al.get("description", ""), 
                    article_url=real_link
                )
            else:
                full_summary = existing_summary

            alert_tier = "full" if len(full_summary.split("\n\n")) >= 3 else ("brief" if full_summary else "headline")
            alert_card = {
                "title_en": al.get("title_en", ""),
                "title_kh": al.get("title_kh", ""),
                "summary_kh": full_summary,
                "tier": alert_tier,
                "byline": media_info.get("byline", "") or al.get("byline", ""),
                "published_time": media_info.get("published_time", "") or al.get("published_time", ""),
                "link": real_link,
                "source": al.get("source", "Breaking News Alert"),
                "pubDate": pub_date_str or al.get("timestamp", ""),
                "pubDate_kh": format_khmer_relative_date(pub_dt_obj),
                "pubDate_full_kh": format_khmer_full_date(pub_dt_obj),
                "timestamp": ts_val,
                "image": alert_img,
                "images": alert_images if alert_images else ([alert_img] if alert_img else []),
                "is_real_image": True if alert_img and not alert_img.startswith("data:image/svg") else False,
                "video_url": alert_video_url,
                "has_video": alert_has_video,
                "category": cat_key,
                "category_kh": cat_info["title_kh"],
                "category_flag": cat_info.get("flag_url", ""),
                "is_nuclear": bool(al.get("is_nuclear")),
                "is_breaking_alert": True,
                "weekday_kh": KH_DAYS[pub_dt_obj.astimezone(timezone(timedelta(hours=7))).weekday()]
            }
            if l_key: seen_links.add(l_key)
            if t_key: seen_titles.add(t_key)
            deduped.append(alert_card)
    except Exception as e:
        print(f"[!] Error merging alerts into news cache: {e}", file=sys.stderr)

    # Strictly enforce 7-day retention policy (168 hours = 604,800 seconds)
    retention_cutoff = now - RETENTION_SECONDS
    valid_articles = []
    for a in deduped:
        try:
            ts = float(a.get("timestamp", 0))
        except (ValueError, TypeError):
            ts = now
        a["timestamp"] = ts
        if ts >= retention_cutoff:
            valid_articles.append(a)
    deduped = valid_articles

    # Run cluster deduplication across articles and injected breaking alerts
    deduped = deduplicate_news_cluster(deduped)

    # STRICT GUARANTEE: Never allow duplicate images across articles!
    seen_images = set()
    unique_articles = []
    for a in deduped:
        img_url = a.get("image", "").strip()
        if not img_url or any(bad in img_url.lower() for bad in BAD_FALLBACK_PATTERNS):
            continue
        if img_url in seen_images:
            continue
        seen_images.add(img_url)
        unique_articles.append(a)
    deduped = unique_articles

    # Strictly prioritize breaking alerts, then sort newest first
    deduped.sort(key=lambda x: float(x.get("timestamp", 0)), reverse=True)

    if deduped:
        done_ts = time.time()
        with _CACHE_LOCK:
            ARTICLES_CACHE["data"] = deduped
            ARTICLES_CACHE["timestamp"] = done_ts
        _CAT_LAST_SCRAPE[target_category] = done_ts
        if target_category == "all":
            for k_cat in CONFLICT_CATEGORIES:
                _CAT_LAST_SCRAPE[k_cat] = done_ts
        save_news_database(deduped)
    return deduped

def trigger_background_news_refresh(target_category: str = "all") -> bool:
    """Triggers non-blocking background feed scraper thread to keep cache fresh without freezing visitor requests."""
    global _IS_NEWS_SCRAPING
    with _NEWS_SCRAPE_LOCK:
        if _IS_NEWS_SCRAPING:
            return False
        _IS_NEWS_SCRAPING = True

    def _worker():
        global _IS_NEWS_SCRAPING
        try:
            _execute_full_news_scrape(target_category)
        except Exception as e:
            print(f"[!] Background news refresh error: {e}", file=sys.stderr)
        finally:
            with _NEWS_SCRAPE_LOCK:
                _IS_NEWS_SCRAPING = False

    t = threading.Thread(target=_worker, daemon=True, name="BackgroundNewsRefresher")
    t.start()
    return True

def get_all_cached_news(force_refresh: bool = False, target_category: str = "all") -> list:
    """
    STALE-WHILE-REVALIDATE High Performance Cache:
    1. Returns instantly (<10ms) whenever cached articles exist.
    2. Never blocks mobile, tablet, or web clients with 60-second synchronous web scrapes.
    3. Triggers background updates automatically when cache exceeds 180 seconds or upon force_refresh.
    """
    now = time.time()
    with _CACHE_LOCK:
        cached = list(ARTICLES_CACHE.get("data") or [])
        cache_ts = float(ARTICLES_CACHE.get("timestamp", 0) or 0)
    
    # 1. Memory Cache Hit: Return immediately!
    if cached and len(cached) > 0:
        cache_age = now - cache_ts
        cat_age = now - _CAT_LAST_SCRAPE.get(target_category, 0)
        day_cutoff = now - 86400
        needs_today_fill = False
        if cat_age > 45:
            if target_category == "all":
                recent_total = sum(1 for a in cached if float(a.get("timestamp", 0)) >= day_cutoff)
                if recent_total < 5:
                    needs_today_fill = True
            elif target_category == "security":
                sec_set = {"security", "ukraine", "middle_east", "sudan", "myanmar", "nuclear", "thailand"}
                recent_in_cat = sum(1 for a in cached if a.get("category") in sec_set and float(a.get("timestamp", 0)) >= day_cutoff)
                if recent_in_cat < 3:
                    needs_today_fill = True
            else:
                recent_in_cat = sum(1 for a in cached if a.get("category") == target_category and float(a.get("timestamp", 0)) >= day_cutoff)
                if recent_in_cat < 3:
                    needs_today_fill = True
        if force_refresh or cache_age > 180 or (target_category != "all" and cat_age > 180) or needs_today_fill:
            trigger_background_news_refresh(target_category)
        return cached

    # 2. Disk Database Hit: Load from news_database.json and return immediately!
    disk_db = load_news_database()
    if disk_db and len(disk_db) > 0:
        max_ts = max(float(a.get("timestamp", 0) or 0) for a in disk_db)
        with _CACHE_LOCK:
            ARTICLES_CACHE["data"] = disk_db
            ARTICLES_CACHE["timestamp"] = min(now, max_ts) if max_ts > 0 else 0
        trigger_background_news_refresh(target_category)
        return disk_db

    # 3. Cold Fallback: Only on absolute first boot with zero historical data
    return _execute_full_news_scrape(target_category)

FALLBACK_NEWS_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450" width="100%" height="100%"><rect width="800" height="450" fill="#0f172a"/><circle cx="400" cy="200" r="48" fill="#ef4444" opacity="0.2"/><path d="M400 170v60M370 200h60" stroke="#ef4444" stroke-width="4" stroke-linecap="round"/><text x="400" y="290" fill="#94a3b8" font-family="system-ui,sans-serif" font-size="18" font-weight="600" text-anchor="middle">Sothea Hot News</text></svg>"""

@app.route("/api/image-proxy")
def image_proxy():
    """Proxies and caches remote images to bypass mobile ISP/carrier blocks, Cloudflare WAF, and hotlink restrictions."""
    raw_url = request.args.get("url", "").strip()
    if not raw_url or not (raw_url.startswith("http://") or raw_url.startswith("https://")):
        return Response("Invalid URL", status=400)
    
    cache_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".image_cache")
    os.makedirs(cache_dir, exist_ok=True)
    url_hash = hashlib.md5(raw_url.encode("utf-8")).hexdigest()
    cached_file = os.path.join(cache_dir, url_hash)
    meta_file = cached_file + ".meta"
    
    if os.path.exists(cached_file) and os.path.exists(meta_file):
        try:
            with open(meta_file, "r", encoding="utf-8") as f:
                content_type = f.read().strip() or "image/jpeg"
            with open(cached_file, "rb") as f:
                img_data = f.read()
            return Response(img_data, mimetype=content_type, headers={"Cache-Control": "public, max-age=86400"})
        except Exception:
            pass

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
    }
    try:
        req = urllib.request.Request(raw_url, headers=headers)
        with urllib.request.urlopen(req, timeout=7) as resp:
            img_data = resp.read()
            content_type = resp.headers.get("content-type", "image/jpeg")
            
        try:
            with open(cached_file, "wb") as f:
                f.write(img_data)
            with open(meta_file, "w", encoding="utf-8") as f:
                f.write(content_type)
        except Exception:
            pass
            
        return Response(img_data, mimetype=content_type, headers={"Cache-Control": "public, max-age=86400"})
    except Exception as e:
        print(f"[!] Image proxy fallback for {raw_url[:60]}: {e}", file=sys.stderr)
        return Response(FALLBACK_NEWS_SVG, mimetype="image/svg+xml")

def _resolve_speech_article(link: str = "", title: str = "", title_kh: str = "", summary_kh: str = "", source: str = ""):
    """Finds the best full-text article dict from cache/disk or constructs one from client payload."""
    article = None
    if link or title:
        with _CACHE_LOCK:
            all_articles = list(ARTICLES_CACHE.get("data", []) or [])
        for a in all_articles:
            if link and a.get("link", "").strip() == link:
                article = a
                break
            if title and (a.get("title_en", "").strip().lower() == title.lower() or a.get("title_kh", "").strip() == title):
                article = a
                break
        if not article:
            disk_db = load_news_database()
            for a in disk_db:
                if link and a.get("link", "").strip() == link:
                    article = a
                    break
                if title and (a.get("title_en", "").strip().lower() == title.lower() or a.get("title_kh", "").strip() == title):
                    article = a
                    break

    # If client sent a richer/fuller summary_kh (or worker cache didn't have the article yet), prefer it
    if summary_kh or title_kh:
        if not article:
            article = {
                "link": link,
                "title_en": title,
                "title_kh": title_kh or title,
                "summary_kh": summary_kh,
                "source": source or "International Media",
            }
        elif len(summary_kh.strip()) > len((article.get("summary_kh") or "").strip()):
            article = dict(article)
            article["summary_kh"] = summary_kh
            if title_kh:
                article["title_kh"] = title_kh
            if source:
                article["source"] = source
    return article


@app.route("/api/news-speech/prepare", methods=["POST"])
def api_news_speech_prepare():
    """Generates full Khmer report MP3 and returns its playable URL + estimated real duration."""
    payload = request.get_json(silent=True) or {}
    link = (payload.get("link") or "").strip()
    title = (payload.get("title") or "").strip()
    title_kh = (payload.get("title_kh") or "").strip()
    summary_kh = (payload.get("summary_kh") or "").strip()
    source = (payload.get("source") or "").strip()
    voice = "piseth"

    article = _resolve_speech_article(link, title, title_kh, summary_kh, source)
    import tts_service
    if article:
        info = tts_service.get_article_audio_info(article, voice=voice)
    elif summary_kh or title_kh or title:
        info = tts_service.generate_khmer_audio_info(summary_kh or title_kh or title, voice=voice)
    else:
        return jsonify({"status": "error", "message": "Missing article content"}), 400

    audio_path = info.get("path", "")
    actual_voice = info.get("actual_voice", voice)
    if not audio_path or not os.path.exists(audio_path):
        return jsonify({"status": "error", "message": "Failed to synthesize Khmer audio"}), 500

    fname = os.path.basename(audio_path)
    sz = os.path.getsize(audio_path)
    # Edge TTS Piseth is 48kbps (6000 B/s)
    bps = 6000.0
    dur_est = round(sz / bps, 1)
    return jsonify({
        "status": "success",
        "audio_url": f"/api/news-speech/file/{urllib.parse.quote(fname)}",
        "actual_voice": actual_voice,
        "duration_seconds": dur_est,
        "size_bytes": sz,
    })


@app.route("/api/news-speech/file/<path:filename>", methods=["GET"])
def api_news_speech_file(filename: str):
    """Serves a prepared cached MP3 file safely with HTTP Range support."""
    import tts_service
    safe_name = os.path.basename(filename or "")
    if not safe_name.endswith(".mp3"):
        return Response("Invalid audio file", status=400)
    target_path = os.path.join(tts_service.AUDIO_CACHE_DIR, safe_name)
    if not os.path.exists(target_path):
        return Response("Audio file not found", status=404)
    return send_file(target_path, mimetype="audio/mpeg", conditional=True, max_age=86400)


@app.route("/api/news-speech", methods=["GET", "POST"])
def api_news_speech():
    """Serves high-quality natural Khmer spoken audio for any news report using Microsoft Deep Neural Male Voice (Piseth)."""
    link = request.values.get("link", "").strip()
    title = request.values.get("title", "").strip()
    title_kh = request.values.get("title_kh", "").strip()
    summary_kh = request.values.get("summary_kh", "").strip()
    source = request.values.get("source", "").strip()
    text = request.values.get("text", "").strip()
    voice = "piseth"

    article = _resolve_speech_article(link, title, title_kh, summary_kh, source)

    import tts_service
    if article:
        audio_path = tts_service.get_article_audio_path(article, voice=voice)
    elif text:
        audio_path = tts_service.generate_khmer_audio(text, voice=voice)
    else:
        return Response("Missing article reference or text", status=400)

    if not audio_path or not os.path.exists(audio_path):
        return Response("Failed to generate speech audio", status=500)

    return send_file(audio_path, mimetype="audio/mpeg", conditional=True, max_age=86400)

@app.route("/", strict_slashes=False)
@app.route("/admin", strict_slashes=False)
@app.route("/sothea-admin", strict_slashes=False)
@app.route("/portal", strict_slashes=False)
@app.route("/secret-admin", strict_slashes=False)
def index():
    return render_template("index.html")

def _compute_news_version(articles: list) -> str:
    if not articles:
        return "0_0"
    top_ts = max(float(a.get("timestamp", 0) or 0) for a in articles[:50])
    return f"{int(top_ts)}_{len(articles)}"


def _compact_article_payload(art: dict) -> dict:
    """Keeps all fields needed by the UI while trimming oversized duplicate image lists."""
    out = dict(art)
    imgs = out.get("images")
    if isinstance(imgs, list) and len(imgs) > 4:
        out["images"] = imgs[:4]
    return out


@app.route("/api/news-version")
def api_news_version():
    """Ultra-light (<120 bytes) version check so tabs don't re-download megabytes when idle."""
    with _CACHE_LOCK:
        cached = list(ARTICLES_CACHE.get("data") or [])
    if not cached:
        cached = get_all_cached_news(force_refresh=False, target_category="all")
    version = _compute_news_version(cached)
    return jsonify({
        "status": "success",
        "version": version,
        "count": len(cached),
        "is_scraping": bool(_IS_NEWS_SCRAPING),
    })


@app.route("/api/news")
def api_news():
    category = request.args.get("category", "all")
    refresh = request.args.get("refresh", "false").lower() == "true"
    limit = request.args.get("limit", 240, type=int)
    if limit <= 0:
        limit = 240
    limit = min(limit, 600)

    articles = get_all_cached_news(force_refresh=refresh, target_category=category)
    
    if category != "all":
        if category == "security":
            sec_cats = {"security", "ukraine", "middle_east", "sudan", "myanmar", "nuclear", "thailand"}
            filtered = [a for a in articles if a.get("category") in sec_cats]
        else:
            filtered = [a for a in articles if a.get("category") == category]
    else:
        filtered = articles
        
    # Extra safety clustering deduplication before sending JSON
    deduped = deduplicate_news_cluster(filtered)
    deduped.sort(key=lambda a: (1 if a.get("is_breaking_alert") else 0, float(a.get("timestamp", 0) or 0)), reverse=True)
    final_articles = [_compact_article_payload(a) for a in deduped[:limit]]
    version = _compute_news_version(final_articles)
    global_version = _compute_news_version(articles)
    etag = f'"{category}_{version}"'

    if not refresh and request.headers.get("If-None-Match") == etag:
        resp_304 = Response(status=304)
        resp_304.headers["ETag"] = etag
        return resp_304

    resp = jsonify({
        "status": "success",
        "version": version,
        "global_version": global_version,
        "count": len(final_articles),
        "total_available": len(deduped),
        "is_scraping": bool(_IS_NEWS_SCRAPING),
        "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "articles": final_articles
    })
    resp.headers["ETag"] = etag
    return resp

@app.route("/api/article-video")
def api_article_video():
    """Returns or dynamically resolves specific newsroom YouTube video report for an article."""
    title = request.args.get("title", "").strip()
    source = request.args.get("source", "").strip()
    if not title:
        return jsonify({"status": "error", "message": "Title is required"}), 400
    video_url = resolve_article_video(title, source)
    return jsonify({
        "status": "success",
        "video_url": video_url,
        "has_video": bool(video_url),
        "source": source
    })

@app.route("/api/videos")
def api_videos():
    return jsonify({
        "status": "success",
        "videos": LIVE_STREAMS
    })

@app.route("/api/alerts")
def api_alerts():
    limit = request.args.get("limit", 30, type=int)
    alerts = alert_watcher.get_recent_alerts(limit=limit)
    
    # Also integrate top breaking news from the live news cache
    with _CACHE_LOCK:
        cached_articles = list(ARTICLES_CACHE.get("data", []) or [])
    seen_links = set(a.get("link", "").strip() for a in alerts if a.get("link"))
    seen_titles = set(re.sub(r'[^a-zA-Z0-9\u1780-\u17ff]', '', (a.get("title_en") or a.get("title_kh") or "").lower()) for a in alerts)
    
    for art in cached_articles:
        link = art.get("link", "").strip()
        t_en = art.get("title_en", "")
        t_kh = art.get("title_kh", "")
        t_key = re.sub(r'[^a-zA-Z0-9\u1780-\u17ff]', '', (t_en or t_kh).lower())
        
        if (link and link in seen_links) or (t_key and t_key in seen_titles):
            continue
            
        dt_str = art.get("pubDate_kh") or (datetime.datetime.fromtimestamp(art.get("timestamp", time.time())).strftime("%Y-%m-%d %H:%M:%S") if art.get("timestamp") else "ទើបចេញផ្សាយ")
        alerts.append({
            "timestamp": dt_str,
            "title_kh": t_kh or t_en,
            "summary_kh": (art.get("summary_kh") or "").split("\n\n")[0],
            "title_en": t_en,
            "source": art.get("source", "International News"),
            "pubDate": art.get("pubDate", ""),
            "link": link,
            "category": art.get("category", "war"),
            "is_nuclear": art.get("is_nuclear", False),
            "is_thai": art.get("category") == "thailand",
            "image": art.get("image", "")
        })
        if link:
            seen_links.add(link)
        if t_key:
            seen_titles.add(t_key)
            
        if len(alerts) >= limit + 10:
            break
            
    final_alerts = alerts[:limit]
    return jsonify({
        "status": "success",
        "count": len(final_alerts),
        "alerts": final_alerts
    })

@app.route("/api/test-alert", methods=["GET", "POST"])
def api_test_alert():
    """Trigger an on-demand real test notification on desktop and web."""
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    test_item = {
        "title": "តេស្តប្រព័ន្ធជូនដំណឹងបន្ទាន់៖ ប្រព័ន្ធដំណើរការល្អ និងកំពុងតាមដាន ២៤/៧",
        "link": "https://news.google.com",
        "source": "Sothea Hot News Desk",
        "pubDate": datetime.datetime.now().strftime("%a, %d %b %Y %H:%M:%S GMT")
    }
    alert_watcher.trigger_alert(test_item, is_test=True)
    return jsonify({
        "status": "success",
        "message": "Desktop Toast and Web Notification triggered!",
        "alert": test_item
    })

@app.route("/api/network-info")
def api_network_info():
    ip = get_local_wifi_ip()
    port = int(os.environ.get("PORT", 5000))
    t_url = tunnel_manager.get_tunnel_url()
    domain_url = f"http://sotheahotnews.com:{port}"
    return jsonify({
        "status": "success",
        "domain": "sotheahotnews.com",
        "domain_url": domain_url,
        "local_ip": ip,
        "port": port,
        "wifi_url": domain_url,
        "raw_ip_url": f"http://{ip}:{port}",
        "tunnel_url": t_url,
        "best_url": t_url if t_url else domain_url
    })

@app.route("/api/market-glance")
def api_market_glance():
    """Returns live cached market rates (Phnom Penh weather, USD/KHR, Gold, Brent Oil)."""
    refresh = request.args.get("refresh", "false").lower() == "true"
    data = market_service.get_market_data(force_refresh=refresh)
    return jsonify(data)


# ==========================================
# File Uploads, Admin & Bug Report Endpoints
# ==========================================

@app.route("/uploads/<path:filename>")
def serve_uploads(filename):
    """Serves user-uploaded logos and banner images directly with self-healing fallback."""
    target = os.path.join(admin_service.UPLOAD_DIR, filename)
    if not os.path.exists(target):
        admin_service.ensure_logo_file()
    return send_from_directory(admin_service.UPLOAD_DIR, filename)

@app.route("/api/report-bug", methods=["POST"])
def api_report_bug():
    """Public endpoint for visitors to submit bug reports and feedback."""
    data = request.get_json(force=True, silent=True) or {}
    if not data.get("description") and not data.get("title"):
        return jsonify({"status": "error", "message": "សូមបញ្ចូលការពិពណ៌នាបញ្ហា (Description is required)"}), 400
    try:
        bug = admin_service.add_bug_report(data)
        return jsonify({
            "status": "success",
            "message": "អរគុណសម្រាប់ការរាយការណ៍! ក្រុមការងារនឹងពិនិត្យមើលភ្លាមៗ។",
            "bug": bug
        })
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

def is_admin_authenticated():
    return session.get("is_admin") is True

def is_owner():
    if not is_admin_authenticated():
        return False
    user = session.get("admin_user") or {}
    return user.get("role") == "owner" or str(user.get("username", "")).lower() == "sothea"

@app.route("/api/admin/login", methods=["POST"])
def api_admin_login():
    """Authenticates admin account (Sothea, Khmera, or any added admin) and stores session."""
    data = request.get_json(force=True, silent=True) or {}
    username = data.get("username", "").strip()
    password = data.get("password", "")
    admin_user = admin_service.authenticate_admin(username, password)
    if admin_user:
        session["is_admin"] = True
        session["admin_user"] = admin_user
        return jsonify({
            "status": "success",
            "message": f"ចូលគណនី Admin ({admin_user['display_name']}) ជោគជ័យ",
            "admin": admin_user
        })
    return jsonify({"status": "error", "message": "ឈ្មោះគណនី ឬពាក្យសម្ងាត់មិនត្រឹមត្រូវ (Invalid username or password)"}), 401

@app.route("/api/admin/reset-password", methods=["POST"])
def api_admin_reset_password():
    """Resets admin password using master recovery key."""
    data = request.get_json(force=True, silent=True) or {}
    username = data.get("username", "").strip()
    recovery_key = data.get("recovery_key", "").strip()
    new_password = data.get("new_password", "").strip()
    if not username:
        return jsonify({"status": "error", "message": "សូមបញ្ចូលឈ្មោះគណនី (Username required)"}), 400
    if not recovery_key:
        return jsonify({"status": "error", "message": "សូមបញ្ចូលលេខកូដសង្គ្រោះ Master Recovery Key"}), 400
    if not new_password or len(new_password) < 4:
        return jsonify({"status": "error", "message": "ពាក្យសម្ងាត់ថ្មីត្រូវមានយ៉ាងតិច ៤ តួអក្សរ"}), 400
        
    ok, msg = admin_service.reset_admin_password_with_recovery_key(username, recovery_key, new_password)
    if ok:
        return jsonify({"status": "success", "message": msg})
    return jsonify({"status": "error", "message": msg}), 400

@app.route("/api/admin/logout", methods=["POST"])
def api_admin_logout():
    """Logs out admin."""
    session.pop("is_admin", None)
    session.pop("admin_user", None)
    return jsonify({"status": "success", "message": "ចាកចេញជោគជ័យ"})

@app.route("/api/admin/check-auth")
def api_admin_check_auth():
    """Checks whether current session is admin."""
    authed = is_admin_authenticated()
    return jsonify({
        "status": "success",
        "is_authenticated": authed,
        "admin": session.get("admin_user", {"username": "sothea", "display_name": "Sothea", "role": "owner"}) if authed else None,
        "summary": admin_service.get_admin_summary() if authed else {}
    })

@app.route("/api/settings")
def api_public_settings():
    """Returns public settings for logo, branding, and active ads."""
    return jsonify({
        "status": "success",
        "settings": admin_service.get_public_settings()
    })

@app.route("/api/admin/settings", methods=["GET", "POST"])
def api_admin_settings():
    """Gets or updates site settings (admin only)."""
    if not is_admin_authenticated():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if request.method == "POST":
        data = request.get_json(force=True, silent=True) or {}
        updated = admin_service.update_site_settings(data)
        return jsonify({"status": "success", "message": "បានរក្សាទុកការកំណត់ជោគជ័យ", "settings": updated})
    settings_data = admin_service.get_admin_settings_safe()
    owner_flag = is_owner()
    if not owner_flag:
        # Hide admin accounts list completely from non-owners
        settings_data.pop("admin_accounts", None)
    return jsonify({
        "status": "success",
        "settings": settings_data,
        "admin": session.get("admin_user", {"username": "sothea", "display_name": "Sothea", "role": "owner"}),
        "is_owner": owner_flag
    })

@app.route("/api/admin/change-password", methods=["POST"])
def api_admin_change_password():
    """Changes password for the active or specified admin account."""
    if not is_admin_authenticated():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    data = request.get_json(force=True, silent=True) or {}
    new_pw = data.get("new_password", "").strip()
    current_admin = session.get("admin_user") or {}
    current_username = str(current_admin.get("username", "")).lower()
    is_curr_owner = current_admin.get("role") == "owner" or current_username == "sothea"
    target_username = (data.get("username") or current_username).strip()
    if not is_curr_owner and target_username.lower() != current_username:
        return jsonify({"status": "error", "message": "លោកអ្នកអាចប្តូរបានតែពាក្យសម្ងាត់ផ្ទាល់ខ្លួនប៉ុណ្ណោះ (You can only change your own password)"}), 403
    if not new_pw or len(new_pw) < 4:
        return jsonify({"status": "error", "message": "ពាក្យសម្ងាត់ត្រូវមានយ៉ាងតិច ៤ តួអក្សរ"}), 400
    if admin_service.change_admin_password(new_pw, username=target_username):
        return jsonify({"status": "success", "message": f"បានប្ដូរពាក្យសម្ងាត់សម្រាប់គណនី {target_username} ដោយជោគជ័យ"})
    return jsonify({"status": "error", "message": "បរាជ័យក្នុងការប្ដូរពាក្យសម្ងាត់"}), 500

@app.route("/api/admin/accounts", methods=["GET", "POST"])
def api_admin_accounts():
    """Lists or creates admin accounts (Founder / Owner only)."""
    if not is_admin_authenticated():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if not is_owner():
        return jsonify({"status": "error", "message": "មានតែ Founder / Owner (Sothea) ប៉ុណ្ណោះដែលអាចមើល ឬគ្រប់គ្រងគណនី Admin បាន"}), 403
    if request.method == "POST":
        data = request.get_json(force=True, silent=True) or {}
        role = data.get("role", "admin")
        if role not in ("admin", "editor", "moderator"):
            role = "admin"
        ok, msg = admin_service.add_admin_account(
            username=data.get("username", ""),
            password=data.get("password", ""),
            display_name=data.get("display_name", ""),
            role=role
        )
        if ok:
            return jsonify({"status": "success", "message": msg, "accounts": admin_service.get_safe_admin_accounts()})
        return jsonify({"status": "error", "message": msg}), 400
    return jsonify({"status": "success", "accounts": admin_service.get_safe_admin_accounts()})

@app.route("/api/admin/accounts/<username>/role", methods=["POST"])
def api_admin_update_role(username):
    """Updates role for an admin account (Founder / Owner only)."""
    if not is_admin_authenticated():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if not is_owner():
        return jsonify({"status": "error", "message": "មានតែ Founder / Owner (Sothea) ប៉ុណ្ណោះដែលអាចផ្លាស់ប្ដូរសិទ្ធិគណនីបាន"}), 403
    data = request.get_json(force=True, silent=True) or {}
    new_role = data.get("role", "").strip()
    ok, msg = admin_service.update_admin_role(username, new_role)
    if ok:
        return jsonify({"status": "success", "message": msg, "accounts": admin_service.get_safe_admin_accounts()})
    return jsonify({"status": "error", "message": msg}), 400

@app.route("/api/admin/accounts/<username>", methods=["DELETE"])
def api_admin_delete_account(username):
    """Deletes a helper admin account (Founder / Owner only)."""
    if not is_admin_authenticated():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if not is_owner():
        return jsonify({"status": "error", "message": "មានតែ Founder / Owner (Sothea) ប៉ុណ្ណោះដែលអាចលុបគណនី Admin បាន"}), 403
    ok, msg = admin_service.delete_admin_account(username)
    if ok:
        return jsonify({"status": "success", "message": msg, "accounts": admin_service.get_safe_admin_accounts()})
    return jsonify({"status": "error", "message": msg}), 400

@app.route("/api/admin/upload-image", methods=["POST"])
def api_admin_upload_image():
    """Uploads custom logo or ad banner image directly."""
    if not is_admin_authenticated():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if "image" not in request.files:
        return jsonify({"status": "error", "message": "សូមជ្រើសរើសរូបភាពដើម្បី Upload"}), 400
    file = request.files["image"]
    upload_type = request.form.get("type", "banner")
    try:
        url = admin_service.save_uploaded_image(file, upload_type=upload_type)
        return jsonify({
            "status": "success",
            "message": "បាន Upload រូបភាពជោគជ័យ",
            "url": url
        })
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

@app.route("/api/admin/bugs", methods=["GET"])
def api_admin_get_bugs():
    """Retrieves all bug reports (admin only)."""
    if not is_admin_authenticated():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    bugs = admin_service.load_bugs()
    return jsonify({
        "status": "success",
        "count": len(bugs),
        "bugs": bugs,
        "summary": admin_service.get_admin_summary()
    })

@app.route("/api/admin/bugs/<bug_id>/status", methods=["POST"])
def api_admin_update_bug_status(bug_id):
    """Updates bug report status and optional admin note."""
    if not is_admin_authenticated():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    data = request.get_json(force=True, silent=True) or {}
    new_status = data.get("status", "investigating")
    admin_notes = data.get("admin_notes")
    if admin_service.update_bug_status(bug_id, new_status, admin_notes):
        return jsonify({"status": "success", "message": "បានកែប្រែស្ថានភាពជោគជ័យ"})
    return jsonify({"status": "error", "message": "រកមិនឃើញរបាយការណ៍នេះឡើយ"}), 404

@app.route("/api/admin/bugs/<bug_id>", methods=["DELETE"])
def api_admin_delete_bug(bug_id):
    """Deletes a bug report."""
    if not is_admin_authenticated():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if admin_service.delete_bug_report(bug_id):
        return jsonify({"status": "success", "message": "បានលុបរបាយការណ៍រួចរាល់"})
    return jsonify({"status": "error", "message": "រកមិនឃើញរបាយការណ៍នេះឡើយ"}), 404

@app.route("/api/admin/clear-cache", methods=["POST"])
def api_admin_clear_cache():
    """Forces cache refresh (admin only)."""
    if not is_admin_authenticated():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    with _CACHE_LOCK:
        ARTICLES_CACHE["timestamp"] = 0
    threading.Thread(target=get_all_cached_news, kwargs={"force_refresh": True}, daemon=True).start()
    return jsonify({"status": "success", "message": "បានសម្អាត Cache និងកំពុងទាញយកព័ត៌មានថ្មី..."})

def on_alert_received(alert_record):
    """Instant synchronization: called whenever alert_watcher triggers a breaking notification."""
    try:
        t_en = alert_record.get('title_en', '')
        print(f"[★] Instant Notification Sync: {t_en[:60]}")
        with _CACHE_LOCK:
            ARTICLES_CACHE["timestamp"] = 0
        # Re-fetch immediately in background thread so ARTICLES_CACHE is fresh with the new alert
        threading.Thread(target=get_all_cached_news, kwargs={"force_refresh": True}, daemon=True).start()
    except Exception as e:
        print(f"[!] Error in on_alert_received hook: {e}", file=sys.stderr)

try:
    alert_watcher.add_alert_listener(on_alert_received)
except Exception:
    pass


def pre_warm_top_articles_audio(limit: int = 3):
    """Pre-generates audio speech for top articles gently with pauses to avoid CPU/network spikes."""
    try:
        articles = ARTICLES_CACHE.get("data", [])
        if not articles:
            return
        import tts_service
        count = 0
        for a in articles[:limit]:
            try:
                p = tts_service.get_article_audio_path(a, voice="piseth")
                if p:
                    count += 1
                time.sleep(1.5)
            except Exception:
                pass
        if count > 0:
            print(f"[*] Pre-warmed speech audio for {count} top articles! Ready for instant playback.")
    except Exception as e:
        print(f"[!] Audio pre-warming exception: {e}", file=sys.stderr)

def continuous_news_updater_worker(interval_seconds: int = 180):
    """Runs in background continuously even when browser is closed.
    Scrapes fresh news, translates, summarizes, downloads media, and enforces strict 7-day retention."""
    global _IS_NEWS_SCRAPING
    is_render = bool(os.environ.get("RENDER"))
    print(f"[*] Continuous Background News Updater started (Interval: {interval_seconds}s, Retention: 7 days, Render: {is_render})!")
    
    # Do NOT block port-binding or spike CPU on container boot.
    # Delay initial refresh by 90s on Render, 45s locally so Gunicorn binds port 5000/10000 and passes health check instantly!
    time.sleep(90 if is_render else 45)

    while True:
        try:
            acquired = False
            with _NEWS_SCRAPE_LOCK:
                if not _IS_NEWS_SCRAPING:
                    _IS_NEWS_SCRAPING = True
                    acquired = True
            if acquired:
                try:
                    now_str = datetime.datetime.now().strftime("%H:%M:%S")
                    print(f"[{now_str}] [Continuous Background News Engine] Scraping feeds & updating 7-day news database...")
                    _execute_full_news_scrape(target_category="all")
                finally:
                    with _NEWS_SCRAPE_LOCK:
                        _IS_NEWS_SCRAPING = False
                # Gentle top-articles audio pre-warming (disabled on Render so TTS doesn't burn bandwidth unrequested)
                prewarm_limit = 0 if is_render else 4
                if prewarm_limit > 0:
                    threading.Thread(target=pre_warm_top_articles_audio, kwargs={"limit": prewarm_limit}, daemon=True, name="AudioPreWarmer").start()
                try:
                    alert_watcher.prune_expired_alerts(max_age_days=7)
                except Exception:
                    pass
            else:
                print("[*] Skipping scheduled background scrape because a scrape is already active.")
        except Exception as e:
            print(f"[!] Background news updater exception: {e}", file=sys.stderr)
        time.sleep(interval_seconds)

_workers_started = False
def init_background_workers():
    global _workers_started
    if not _workers_started:
        _workers_started = True
        try:
            is_render = bool(os.environ.get("RENDER"))
            watcher_interval = 900 if is_render else 300
            updater_interval = 900 if is_render else 180
            
            alert_watcher.start_background_watcher_thread(interval_seconds=watcher_interval)
            threading.Thread(target=continuous_news_updater_worker, kwargs={"interval_seconds": updater_interval}, daemon=True, name="ContinuousNewsUpdater").start()
            
            # YouTube streams & Cloudflare tunnel only run locally, NEVER on Render
            if not is_render:
                threading.Thread(target=auto_refresh_live_streams_worker, daemon=True, name="LiveStreamAutoRefresher").start()
                tunnel_manager.start_tunnel_in_background(port=int(os.environ.get("PORT", 5000)))
        except Exception as e:
            print(f"[!] Warning starting background workers: {e}", file=sys.stderr)

# Auto-start background tasks both under local python and under Gunicorn on Render
init_background_workers()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    wifi_ip = get_local_wifi_ip()
    print("=" * 65)
    print("  SOTHEA HOT NEWS - Web Portal & Notification Watcher")
    print(f"  * លើកុំព្យូទ័រផ្ទាល់ (Local PC):   http://127.0.0.1:{port}")
    print(f"  * លើទូរស័ព្ទដៃតាម Wifi (Mobile): http://{wifi_ip}:{port}")
    print("=" * 65)
    while True:
        try:
            app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
        except KeyboardInterrupt:
            print("[*] Web portal stopped by user.")
            break
        except Exception as e:
            print(f"[!] Server exception caught: {e}", file=sys.stderr)
            time.sleep(2)
