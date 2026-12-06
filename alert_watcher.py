#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
War News Alert Watcher (ប្រព័ន្ធជូនដំណឹងព័ត៌មានសង្គ្រាមទាន់ហេតុការណ៍)
- Automatically monitors global war and conflict news feeds
- Detects hot/breaking war developments
- Caches seen articles to avoid duplicate alerts
- Alerts locally (sound/terminal) and logs to alerts/
- Sends instant notifications to Telegram and/or Discord if configured
"""

import os
import sys
import time
import json
import base64
import hashlib
import datetime
import subprocess
import threading
import re
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Set
def is_trusted_source(source_name: str, link: str = "") -> bool:
    """Lazy evaluation to avoid circular import with app.py"""
    try:
        import app
        if hasattr(app, "is_trusted_source"):
            return app.is_trusted_source(source_name, link)
    except Exception:
        pass
    return True

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        import winsound
    except ImportError:
        winsound = None
else:
    winsound = None

# Automatically load .env file if present
def load_dotenv(env_path: str = ".env"):
    if os.path.exists(env_path):
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        k = k.strip()
                        v = v.strip().strip('"').strip("'")
                        if k and k not in os.environ:
                            os.environ[k] = v
        except Exception as e:
            print(f"[!] Warning reading .env: {e}", file=sys.stderr)

load_dotenv()

CACHE_FILE = "seen_articles.json"
ALERTS_DIR = "alerts"
os.makedirs(ALERTS_DIR, exist_ok=True)

IN_MEMORY_ALERTS: List[Dict[str, Any]] = []

def load_recent_alerts_from_disk(limit: int = 30) -> List[Dict[str, Any]]:
    """Loads recent alerts from the latest markdown files in alerts/ directory."""
    alerts = []
    if not os.path.exists(ALERTS_DIR):
        return alerts
    
    files = sorted([f for f in os.listdir(ALERTS_DIR) if f.startswith("alerts_") and f.endswith(".md")], reverse=True)
    if not files:
        return alerts
        
    for fname in files[:2]:
        date_prefix = f"{fname[7:11]}-{fname[11:13]}-{fname[13:15]}" if len(fname) >= 18 and fname[7:15].isdigit() else ""
        fpath = os.path.join(ALERTS_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
                blocks = content.split("### 🚨 ")
                for b in reversed(blocks):
                    b = b.strip()
                    if not b:
                        continue
                    lines = b.splitlines()
                    header = lines[0].strip()
                    timestamp = ""
                    title_kh = header
                    if header.startswith("[") and "]" in header:
                        raw_ts = header[1:header.index("]")]
                        timestamp = f"{date_prefix} {raw_ts}" if date_prefix and len(raw_ts) == 8 and " " not in raw_ts else raw_ts
                        title_kh = header[header.index("]") + 1:].strip()
                    
                    summary_kh = ""
                    title_en = ""
                    source = "News Source"
                    pub_date = ""
                    link = ""
                    
                    for line in lines[1:]:
                        line = line.strip()
                        if line.startswith("- **អត្ថបទសង្ខេប:**"):
                            summary_kh = line.replace("- **អត្ថបទសង្ខេប:**", "").strip()
                            canned_phrases = [
                                'កងកម្លាំងនៃភាគីទាំងសងខាងកំពុងប្រឈមមុខដាក់គ្នាយ៉ាងស្វិតស្វាញ',
                                'ភាពតានតឹងបានកើនឡើងដល់កម្រិតប្រកាសអាសន្នខ្ពស់',
                                'ប្រតិបត្តិការវាយប្រហារតាមដែនអាកាស និងការបាញ់មីស៊ីលឆ្លងដែនបានបន្តរង្គោះរង្គើតំបន់ទាំងមូល',
                                'វិបត្តិសង្គ្រាមស៊ីវិលនៅស៊ូដង់ពាក់ព័ន្ធនឹង',
                                'ស្ថានការណ៍ជម្លោះប្រដាប់អាវុធនៅមីយ៉ាន់ម៉ាពាក់ព័ន្ធនឹង',
                                'ព្រឹត្តិការណ៍សំខាន់នៅប្រទេសថៃ និងតំបន់ព្រំដែនជុំវិញ',
                                'ការវិវត្តយោធាជើងទឹកដ៏មានឥទ្ធិពល',
                                'នៅលើសមរភូមិជាក់ស្តែង ការប៉ះទង្គិចគ្នា និងការប្រឈមមុខដាក់គ្នាបានបន្តបង្កើតសម្ពាធ',
                                'កំពុងស្ថិតក្រោមការយកចិត្តទុកដាក់ និងតាមដានយ៉ាងដិតដល់',
                                'ត្រូវបានចុះផ្សាយជាផ្លូវការដោយ',
                                'អណ្តូងរ៉ែ',
                                'ជីកយករ៉ែទិន្នន័យ',
                                'លុបមាតិកាដោយប្រើមធ្យោបាយស្វ័យប្រវត្តិ',
                                'ផ្តល់អាជ្ញាប័ណ្ណសិទ្ធិ'
                            ]
                            if any(p in summary_kh for p in canned_phrases):
                                summary_kh = ""
                        elif line.startswith("- **ចំណងជើងដើម:**"):
                            title_en = line.replace("- **ចំណងជើងដើម:**", "").strip()
                        elif line.startswith("- **ប្រភព:**"):
                            m = re.search(r'\[(.*?)\]\((.*?)\)', line)
                            if m:
                                source = m.group(1)
                                if not link:
                                    link = m.group(2)
                        elif line.startswith("- **កាលបរិច្ឆេទ:**"):
                            pub_date = line.replace("- **កាលបរិច្ឆេទ:**", "").strip().strip("`")
                        elif line.startswith("- **Link:**"):
                            m = re.search(r'\((.*?)\)', line)
                            if m:
                                link = m.group(1)
                    
                    t_lower = (title_en or title_kh).lower()
                    is_nuke = any(k in t_lower for k in ['nuclear', 'atomic', 'uranium', 'plutonium', 'warhead', 'icbm'])
                    is_thai = any(k in t_lower for k in ['thailand', 'bangkok', 'thai'])
                    
                    alerts.append({
                        "timestamp": timestamp,
                        "title_kh": title_kh,
                        "summary_kh": summary_kh,
                        "title_en": title_en or title_kh,
                        "source": source,
                        "pubDate": pub_date,
                        "link": link,
                        "category": "nuclear" if is_nuke else ("thailand" if is_thai else "war"),
                        "is_nuclear": is_nuke,
                        "is_thai": is_thai
                    })
                    if len(alerts) >= limit:
                        break
        except Exception as e:
            print(f"[!] Error reading alert file {fname}: {e}", file=sys.stderr)
        if len(alerts) >= limit:
            break
            
    return alerts

def prune_expired_alerts(max_age_days: int = 7):
    """Purges alert files and in-memory alerts older than 7 days (1 week)."""
    global IN_MEMORY_ALERTS
    now = datetime.datetime.now()
    cutoff_ts = now.timestamp() - (max_age_days * 86400)
    
    # 1. Prune memory alerts
    IN_MEMORY_ALERTS = [
        a for a in IN_MEMORY_ALERTS 
        if a.get("timestamp", 0) >= cutoff_ts
    ]
    
    # 2. Prune old markdown files from alerts/
    if os.path.exists(ALERTS_DIR):
        for fname in os.listdir(ALERTS_DIR):
            if fname.startswith("alerts_") and fname.endswith(".md"):
                date_str = fname[7:-3]
                try:
                    file_date = datetime.datetime.strptime(date_str, "%Y%m%d")
                    if (now - file_date).total_seconds() > (max_age_days * 86400):
                        fpath = os.path.join(ALERTS_DIR, fname)
                        os.remove(fpath)
                        print(f"[*] Purged alert archive older than 7 days: {fname}")
                except Exception:
                    pass

def get_recent_alerts(limit: int = 30) -> List[Dict[str, Any]]:
    global IN_MEMORY_ALERTS
    disk_alerts = load_recent_alerts_from_disk(limit=limit * 2)
    
    now_ts = time.time()
    cutoff_ts = now_ts - (7 * 86400)  # Strictly 7-day retention (1 week)

    seen = set()
    merged = []
    # Merge latest in-memory and disk alerts deduplicated by link and title
    for a in IN_MEMORY_ALERTS + disk_alerts:
        link_key = a.get("link", "").strip()
        title_key = re.sub(r'[^a-zA-Z0-9ក-៿]', '', (a.get("title_en") or a.get("title_kh") or "").lower())
        uid = link_key or title_key
        if uid and uid not in seen:
            seen.add(uid)
            # Ensure timestamp is a valid float and strictly <= 7 days old
            ts_raw = a.get("timestamp", 0)
            ts = 0.0
            try:
                ts = float(ts_raw)
            except (ValueError, TypeError):
                p_str = a.get("pubDate") or str(ts_raw)
                try:
                    ts = parse_rfc_date(p_str).timestamp()
                except Exception:
                    ts = now_ts
            a["timestamp"] = ts
            if ts >= cutoff_ts:
                merged.append(a)
            
    return merged[:limit]


# High priority hot/breaking keywords
HOT_KEYWORDS = [
    "breaking", "urgent", "strike", "strikes", "attack", "attacks",
    "missile", "missiles", "drone", "drones", "explosion", "explosions",
    "killed", "casualties", "offensive", "bombed", "bombing", "invade",
    "invasion", "ceasefire", "nuclear", "atomic", "uranium", "plutonium",
    "warhead", "icbm", "radiation", "nuke", "war", "combat", "clashes",
    "evacuate", "emergency", "air defense", "intercepted", "artillery",
    "thailand", "bangkok", "thai military", "thai border", "cambodia border",
    "airstrikes", "trapped", "rubble", "fighting", "military", "army",
    "myanmar", "sudan", "gaza", "lebanon", "russia", "ukraine", "iran", "syria"
]

FEED_QUERIES = [
    "war Ukraine Russia strikes drone when:12h",
    "Israel Gaza Lebanon Iran war military when:12h",
    "nuclear weapon threat Iran Russia North Korea when:1d",
    "Thailand politics border military when:1d",
    "Sudan war clashes RSF SAF when:1d",
    "Myanmar civil war airstrikes fighting when:1d",
    "breaking war conflict global military when:12h"
]

DIRECT_LIVE_FEEDS = [
    ("https://feeds.bbci.co.uk/news/world/rss.xml", "BBC News"),
    ("https://rss.nytimes.com/services/xml/rss/nyt/World.xml", "New York Times"),
    ("https://www.theguardian.com/world/rss", "The Guardian"),
]

def load_seen_cache() -> Set[str]:
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return set(data)
        except Exception:
            return set()
    return set()

def save_seen_cache(seen: Set[str]):
    try:
        recent_hashes = list(seen)[-5000:]
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(recent_hashes, f)
    except Exception as e:
        print(f"[!] Error saving seen cache: {e}", file=sys.stderr)

def get_article_id(item: Dict[str, str]) -> str:
    unique_str = f"{item.get('title', '')}|{item.get('link', '')}"
    return hashlib.sha256(unique_str.encode("utf-8")).hexdigest()

def is_hot_news(title: str) -> bool:
    title_lower = title.lower()
    # Exclude civilian wildlife/health/sports noise
    if any(bad in title_lower for bad in ["bear attack", "tiger", "shark", "wildlife", "animal attack", "ebola", "sports", "football", "soccer", "kfc", "restaurant"]):
        return False

    war_regions = ["ukraine", "russia", "kyiv", "moscow", "israel", "gaza", "lebanon", "iran", "tehran", "syria", "sudan", "myanmar", "thailand", "cambodia", "taiwan", "china", "korea", "yemen", "houthi", "nato", "pentagon", "darfur", "kordofan", "belgorod", "zaporizhia"]
    conflict_terms = ["strike", "strikes", "attack", "attacks", "missile", "missiles", "drone", "drones", "explosion", "bomb", "bombed", "bombing", "nuclear", "warhead", "atomic", "icbm", "ceasefire", "truce", "military", "army", "clashes", "offensive", "artillery", "airstrike", "airstrikes", "war", "frontline"]
    
    has_region = any(r in title_lower for r in war_regions)
    has_conflict = any(c in title_lower for c in conflict_terms)
    
    if has_region and has_conflict:
        return True
    if any(k in title_lower for k in ["nuclear strike", "nuclear weapon", "world war", "air raid", "drone attack", "missile strike", "war crime", "bodycam", "airstrike"]):
        return True
        
    return False

def fetch_feed_items(query: str, max_items: int = 6) -> List[Dict[str, str]]:
    encoded_query = urllib.parse.quote(query)
    feed_url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-US&gl=US&ceid=US:en"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    items = []
    try:
        req = urllib.request.Request(feed_url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            root = ET.fromstring(resp.read())
            for item in root.findall(".//item")[:max_items]:
                title = item.findtext("title", default="").strip()
                link = item.findtext("link", default="").strip()
                pub_date = item.findtext("pubDate", default="").strip()
                source_tag = item.find("source")
                source_name = source_tag.text.strip() if source_tag is not None and source_tag.text else "News Source"
                
                if " - " in title:
                    parts = title.rsplit(" - ", 1)
                    if len(parts[1].strip()) <= 45:
                        if source_name == "News Source" or not source_name:
                            source_name = parts[1].strip()
                        title = parts[0].strip()

                if not is_trusted_source(source_name, link):
                    continue

                items.append({
                    "title": title,
                    "link": link,
                    "source": source_name,
                    "pubDate": pub_date
                })
    except Exception as e:
        print(f"[!] Feed fetch error for '{query}': {e}", file=sys.stderr)
    return items

def refine_journalistic_khmer(text: str) -> str:
    """Polishes machine-translated phrases into natural, elegant journalistic Khmer."""
    import re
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
    ]
    for pattern, repl in replacements:
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE)
    return text

def translate_to_khmer(text: str) -> str:
    """Translates a headline into Khmer using Gemini (if key present) or fast web translation."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if api_key:
        try:
            from google import genai
            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model="gemini-3.8-flash",
                contents=f"Translate this war news headline into natural, accurate Khmer. Output only the translated Khmer sentence without any notes or explanations:\n{text}"
            )
            if resp.text and resp.text.strip():
                return refine_journalistic_khmer(resp.text.strip())
        except Exception:
            pass

    # Multi-client translation fallback
    clients = ["dict-chrome-ex", "webapp", "gtx"]
    for c in clients:
        try:
            url = f'https://translate.googleapis.com/translate_a/single?client={c}&sl=en&tl=km&dt=t&q=' + urllib.parse.quote(text)
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'})
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                translated = ''.join([part[0] for part in data[0] if part[0]])
                if translated.strip():
                    return refine_journalistic_khmer(translated.strip())
        except Exception:
            continue

    # Fallback to MyMemory
    try:
        url = f"https://api.mymemory.translated.net/get?q={urllib.parse.quote(text)}&langpair=en|km"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            translated = data.get("responseData", {}).get("translatedText", "")
            if translated and translated.strip() and translated.strip().lower() != text.lower():
                return refine_journalistic_khmer(translated.strip())
    except Exception:
        pass

    return text

SUMMARY_CACHE = {}

def generate_khmer_summary(title_en: str, source: str, category_key: str = "", article_text: str = "", description: str = "", article_url: str = "") -> str:
    """
    Generates a 3-Tier authentic journalistic report in Khmer derived strictly
    from the original news source's content (article_text or RSS/meta description).
    - Tier 1 (>=3 paragraphs): Full 3-part narrative report
    - Tier 2 (1-2 paragraphs or description): Single faithful Quick Brief
    - Tier 3 (no body): Returns empty string (Headline Only)
    Zero canned filler or paywall/legal boilerplate.
    """
    from media_extractor import _is_clean_text, extract_real_article_media

    cache_key = f"{title_en}|{category_key}"
    if cache_key in SUMMARY_CACHE and SUMMARY_CACHE[cache_key]:
        cached_val = SUMMARY_CACHE[cache_key]
        if not any(bad in cached_val for bad in ['អណ្តូងរ៉ែ', 'ជីកយករ៉ែទិន្នន័យ', 'លុបមាតិកាដោយប្រើមធ្យោបាយស្វ័យប្រវត្តិ', 'ផ្តល់អាជ្ញាប័ណ្ណសិទ្ធិ']):
            return cached_val

    kh_title = translate_to_khmer(title_en)
    
    # 1. Clean description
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

    # 3. Fetch article text + meta description if missing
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

    # TIER 1: Full 3-part narrative report when >=3 substantive paragraphs exist
    if len(body_paras) >= 3:
        total_p = len(body_paras)
        p_len1 = max(1, total_p // 3)
        p_len2 = max(1, (total_p - p_len1) // 2)

        part1_en = " ".join(body_paras[:p_len1])
        part2_en = " ".join(body_paras[p_len1:p_len1 + p_len2])
        part3_en = " ".join(body_paras[p_len1 + p_len2:])

        kh1 = translate_to_khmer(part1_en)
        kh_paras.append(f"យោងតាមសេចក្តីរាយការណ៍ផ្ទាល់ពី {source} ជុំវិញ «{kh_title}»៖ {kh1}")

        kh2 = translate_to_khmer(part2_en)
        if kh2:
            kh_paras.append(kh2)

        kh3 = translate_to_khmer(part3_en)
        if kh3:
            kh_paras.append(kh3)

    # TIER 2: Quick Brief when 1-2 paragraphs or description exist
    elif body_paras or clean_desc:
        brief_en = " ".join(body_paras) if body_paras else clean_desc
        kh_brief = translate_to_khmer(brief_en)
        kh_paras.append(f"យោងតាមសេចក្តីរាយការណ៍បឋមពី {source} ជុំវិញ «{kh_title}»៖ {kh_brief}")

    # TIER 3: Headline Only
    else:
        return ""

    summary = "\n\n".join(kh_paras)
    SUMMARY_CACHE[cache_key] = summary
    return summary

def send_telegram_alert(item: Dict[str, str], khmer_title: str, khmer_summary: str = ""):
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not bot_token or not chat_id:
        return
        
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    summary_part = f"\n📝 *សេចក្តីសង្ខេប:* {khmer_summary}\n" if khmer_summary else ""
    text = (
        f"🚨 *[ដំណឹងសង្គ្រាមទាន់ហេតុការណ៍]*\n\n"
        f"🇰🇭 *ចំណងជើង:* {khmer_title}\n"
        f"{summary_part}"
        f"🇬🇧 *ដើម:* {item['title']}\n"
        f"🏢 *ប្រភព:* {item['source']}\n"
        f"⏰ *កាលបរិច្ឆេទ:* {item['pubDate']}\n"
        f"🔗 *Link:* [ចុចអានព័ត៌មានលម្អិត]({item['link']})"
    )
    
    payload = json.dumps({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "Markdown",
        "disable_web_page_preview": False
    }).encode("utf-8")
    
    try:
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            pass
    except Exception as e:
        print(f"[!] Telegram send error: {e}", file=sys.stderr)

def send_discord_alert(item: Dict[str, str], khmer_title: str, khmer_summary: str = ""):
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not webhook_url:
        return
        
    summary_part = f"\n📝 **សេចក្តីសង្ខេប:** {khmer_summary}\n" if khmer_summary else ""
    content = (
        f"🚨 **[ដំណឹងសង្គ្រាមទាន់ហេតុការណ៍ - HOT WAR ALERT]**\n"
        f"🇰🇭 **ចំណងជើងខ្មែរ:** {khmer_title}\n"
        f"{summary_part}"
        f"🇬🇧 **English:** {item['title']}\n"
        f"🏢 **Source:** {item['source']}\n"
        f"⏰ **Time:** {item['pubDate']}\n"
        f"🔗 **Link:** {item['link']}"
    )
    
    payload = json.dumps({"content": content}).encode("utf-8")
    try:
        req = urllib.request.Request(webhook_url, data=payload, headers={
            "Content-Type": "application/json",
            "User-Agent": "WarNewsNotifier/1.0"
        })
        with urllib.request.urlopen(req, timeout=8) as resp:
            pass
    except Exception as e:
        print(f"[!] Discord send error: {e}", file=sys.stderr)

ALERT_LISTENERS = []

def add_alert_listener(listener):
    """Register a callback that receives every newly triggered hot alert record immediately."""
    if listener not in ALERT_LISTENERS:
        ALERT_LISTENERS.append(listener)

def notify_alert_listeners(record: Dict[str, Any]):
    """Notify all registered listeners about a new breaking alert."""
    for l in list(ALERT_LISTENERS):
        try:
            l(record)
        except Exception as e:
            print(f"[!] Error in alert listener: {e}", file=sys.stderr)

def show_windows_toast(title: str, body: str, article_url: str = "", web_url: str = "http://127.0.0.1:5000"):
    """Pops up a native Windows Toast notification banner in Khmer with TWO buttons: Web Portal and Original Source."""
    if sys.platform != "win32":
        return
    script_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "notify.ps1")
    if not os.path.exists(script_path):
        return
    try:
        web_button_text = "🌐 ចូលវែបសាយ (Web Portal)"
        article_button_text = "🔗 ប្រភពដើម (Source)"
        title_b64 = base64.b64encode(title.encode('utf-8')).decode('ascii')
        body_b64 = base64.b64encode(body.encode('utf-8')).decode('ascii')
        url_b64 = base64.b64encode((article_url or "https://news.google.com").encode('utf-8')).decode('ascii')
        btn_b64 = base64.b64encode(article_button_text.encode('utf-8')).decode('ascii')
        web_url_b64 = base64.b64encode((web_url or "http://127.0.0.1:5000").encode('utf-8')).decode('ascii')
        web_btn_b64 = base64.b64encode(web_button_text.encode('utf-8')).decode('ascii')
        subprocess.Popen(
            [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", script_path,
                "-TitleB64", title_b64,
                "-BodyB64", body_b64,
                "-UrlB64", url_b64,
                "-ButtonB64", btn_b64,
                "-WebUrlB64", web_url_b64,
                "-WebButtonB64", web_btn_b64
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
    except Exception as e:
        print(f"[!] Toast notification error: {e}", file=sys.stderr)

def trigger_alert(item: Dict[str, str], is_test: bool = False):
    """Emit sound, pop up Windows Toast in Khmer with clickable link, print banner, send to Telegram/Discord, and log to file."""
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    khmer_title = translate_to_khmer(item['title'])

    # Extract authentic media, full article text, byline, and video directly from source first
    article_text = ""
    meta_desc = ""
    try:
        from media_extractor import extract_real_article_media
        media_info = extract_real_article_media(item.get('link', ''), item.get('title', ''))
        if media_info.get('image'):
            item['image'] = media_info['image']
            item['images'] = media_info['images']
        if media_info.get('real_url'):
            item['real_link'] = media_info['real_url']
        item['has_video'] = media_info.get('has_video', False)
        item['video_url'] = media_info.get('video_url', '')
        item['byline'] = media_info.get('byline', '')
        item['published_time'] = media_info.get('published_time', '')
        article_text = media_info.get('article_text', '')
        meta_desc = media_info.get('description', '')
    except Exception:
        pass

    khmer_summary = generate_khmer_summary(
        item['title'], 
        item['source'], 
        category_key="", 
        article_text=article_text,
        description=meta_desc or item.get('description', ''), 
        article_url=item.get('real_link') or item.get('link', '')
    )

    t_lower = item['title'].lower()
    is_nuke = any(k in t_lower for k in ['nuclear', 'atomic', 'uranium', 'plutonium', 'warhead', 'icbm'])
    is_thai = any(k in t_lower for k in ['thailand', 'bangkok', 'thai'])
    
    if is_test:
        category_header = "🔔 [សាកល្បងប្រព័ន្ធជូនដំណឹង - TEST ALERT]"
        toast_prefix = "🔔 តេស្តជូនដំណឹង"
    elif is_nuke:
        category_header = "☢️ [សន្តិសុខនុយក្លេអ៊ែរ - NUCLEAR ALERT]"
        toast_prefix = "☢️ អាសន្ននុយក្លេអ៊ែរ"
    elif is_thai:
        category_header = "🇹🇭 [ព័ត៌មានក្នុងស្រុកថៃ - THAILAND NEWS]"
        toast_prefix = "🇹🇭 ព័ត៌មានថៃ"
    else:
        category_header = "🚨 [ដំណឹងសង្គ្រាមទាន់ហេតុការណ៍ - HOT WAR ALERT]"
        toast_prefix = "🚨 ដំណឹងសង្គ្រាម"

    banner = f"""
================================================================================
{category_header} - {timestamp}
================================================================================
🇰🇭 ចំណងជើងខ្មែរ : {khmer_title}
📝 អត្ថបទសង្ខេប : {khmer_summary}
🇬🇧 English Title: {item['title']}
🏢 ប្រភព (Source): {item['source']}
⏰ កាលបរិច្ឆេទ    : {item['pubDate']}
🔗 តំណភ្ជាប់ Link : {item['link']}
================================================================================
"""
    print(banner)
    
    # Sound notification on Windows
    if winsound:
        try:
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception:
            pass

    # Visual Windows Desktop Toast Notification in Khmer with Clickable Link
    toast_title = f"{toast_prefix}: {item['source']}"
    toast_body = f"{khmer_title}\n{khmer_summary}"
    show_windows_toast(toast_title, toast_body, item.get('real_link') or item.get('link', ''))
            
    # Send online notifications with Khmer translation and summary (Skip if test)
    if not is_test:
        send_telegram_alert(item, khmer_title, khmer_summary)
        send_discord_alert(item, khmer_title, khmer_summary)

    # In-memory alert store for Web UI API
    alert_tier = "full" if len(khmer_summary.split("\n\n")) >= 3 else ("brief" if khmer_summary else "headline")
    alert_record = {
        "timestamp": timestamp,
        "title_kh": khmer_title,
        "summary_kh": khmer_summary,
        "tier": alert_tier,
        "byline": item.get('byline', ''),
        "published_time": item.get('published_time', ''),
        "title_en": item['title'],
        "source": item['source'],
        "pubDate": item['pubDate'],
        "link": item.get('real_link') or item.get('link', ''),
        "category": "nuclear" if is_nuke else ("thailand" if is_thai else "war"),
        "is_nuclear": is_nuke,
        "is_thai": is_thai,
        "image": item.get('image', ''),
        "images": item.get('images', []),
        "has_video": item.get('has_video', False),
        "video_url": item.get('video_url', ''),
        "is_test": is_test
    }
    
    # Only store in memory if NOT test, to avoid polluting news grid
    if not is_test:
        IN_MEMORY_ALERTS.insert(0, alert_record)
        if len(IN_MEMORY_ALERTS) > 100:
            IN_MEMORY_ALERTS.pop()
                
        # Append to alert log
        today_str = datetime.datetime.now().strftime("%Y%m%d")
        log_file = os.path.join(ALERTS_DIR, f"alerts_{today_str}.md")
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"\n### 🚨 [{timestamp}] {khmer_title}\n")
            f.write(f"- **អត្ថបទសង្ខេប:** {khmer_summary}\n")
            f.write(f"- **ចំណងជើងដើម:** {item['title']}\n")
            f.write(f"- **ប្រភព:** [{item['source']}]({item['link']})\n")
            f.write(f"- **កាលបរិច្ឆេទ:** `{item['pubDate']}`\n")
            f.write(f"- **Link:** [អានព័ត៌មានលម្អិត]({item['link']})\n")

        # Invalidate articles cache in app.py so the website serves the new hot alert immediately!
        try:
            main_mod = sys.modules.get('__main__')
            if main_mod and hasattr(main_mod, "ARTICLES_CACHE"):
                main_mod.ARTICLES_CACHE["timestamp"] = 0
            import app
            if hasattr(app, "ARTICLES_CACHE"):
                app.ARTICLES_CACHE["timestamp"] = 0
        except Exception:
            pass

        # Instantly notify all registered listeners (e.g. app.py news cache)
        notify_alert_listeners(alert_record)

def check_for_hot_news(seen_set: Set[str]) -> int:
    """Scan all queries and live feeds, triggering alerts for new hot items."""
    new_alerts_count = 0
    all_incoming = []
    
    # 1. Direct real-time international RSS feeds
    for feed_url, source_name in DIRECT_LIVE_FEEDS:
        try:
            req = urllib.request.Request(feed_url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                root = ET.fromstring(resp.read())
                for item in root.findall(".//item")[:6]:
                    title = item.findtext("title", default="").strip()
                    link = item.findtext("link", default="").strip()
                    pub_date = item.findtext("pubDate", default="").strip()
                    if title and is_hot_news(title):
                        img_url = ""
                        for child in item:
                            t = child.tag.lower()
                            if any(k in t for k in ["thumbnail", "content", "enclosure"]):
                                u = child.attrib.get("url")
                                if u and any(ext in u.lower() for ext in [".jpg", ".jpeg", ".png", ".webp", "ichef.bbci", "guim.co.uk", "static01.nyt"]):
                                    img_url = u
                                    break
                        if not img_url:
                            desc = item.findtext("description", "")
                            m_img = re.search(r'<img[^>]+src=[\'"]([^\'"]+)[\'"]', desc, re.I)
                            if m_img:
                                img_url = m_img.group(1)

                        all_incoming.append({
                            "title": title,
                            "link": link,
                            "source": source_name,
                            "pubDate": pub_date,
                            "image": img_url,
                            "images": [img_url] if img_url else []
                        })
        except Exception:
            pass
            
    # 2. Fresh Google News queries (with time windows like when:12h)
    for query in FEED_QUERIES:
        items = fetch_feed_items(query, max_items=5)
        for item in items:
            if is_hot_news(item['title']):
                all_incoming.append(item)
                
    # Deduplicate and alert
    for item in all_incoming:
        if not is_trusted_source(item.get("source", ""), item.get("link", "")):
            continue
        item_id = get_article_id(item)
        if item_id not in seen_set:
            seen_set.add(item_id)
            trigger_alert(item)
            new_alerts_count += 1
            # Small pause so desktop toasts don't flood on top of each other
            time.sleep(1)
                
    save_seen_cache(seen_set)
    return new_alerts_count

def run_loop(interval_seconds: int = 900): # Default 15 minutes (900s)
    print(f"[*] War News Alert Watcher is active!")
    print(f"[*] Checking feeds every {interval_seconds} seconds ({interval_seconds//60} mins).")
    
    tg_status = "ENABLED" if os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID") else "DISABLED (Set in .env)"
    dc_status = "ENABLED" if os.environ.get("DISCORD_WEBHOOK_URL") else "DISABLED (Set in .env)"
    print(f"[*] Telegram Notifications : {tg_status}")
    print(f"[*] Discord Webhook Alert  : {dc_status}")
    print("[*] Press Ctrl+C to stop.\n")
    
    seen_set = load_seen_cache()
    
    # First run seed
    if not seen_set:
        print("[*] Initializing baseline cache...")
        for query in FEED_QUERIES:
            for item in fetch_feed_items(query, max_items=10):
                seen_set.add(get_article_id(item))
        save_seen_cache(seen_set)
        print(f"[✓] Baseline initialized with {len(seen_set)} existing articles. Now monitoring for NEW updates!\n")
    
    while True:
        try:
            print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Scanning feeds for breaking war news...")
            count = check_for_hot_news(seen_set)
            if count == 0:
                print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] No new hot war alerts found in this cycle.")
            else:
                print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] 🚨 {count} new breaking war alert(s) dispatched!")
            time.sleep(interval_seconds)
        except KeyboardInterrupt:
            print("\n[*] Watcher stopped by user.")
            break
        except Exception as e:
            print(f"[!] Error in monitoring cycle: {e}", file=sys.stderr)
            time.sleep(30)

def start_background_watcher_thread(interval_seconds: int = 300) -> threading.Thread:
    """Spawns the alert watcher loop in a background daemon thread so Flask and Watcher run concurrently in one process."""
    def _worker():
        time.sleep(60 if os.environ.get("RENDER") else 25)  # Wait so web server finishes binding and passes initial health checks
        run_loop(interval_seconds=interval_seconds)

    t = threading.Thread(target=_worker, daemon=True, name="WarNewsAlertWatcherThread")
    t.start()
    print(f"[*] War News Desktop Notification Watcher started in background thread (Interval: {interval_seconds//60} mins)!")
    return t

if __name__ == "__main__":
    if "--once" in sys.argv:
        seen_set = load_seen_cache()
        count = check_for_hot_news(seen_set)
        print(f"[*] Single scan complete. {count} new alerts dispatched.")
        sys.exit(0)
        
    interval = 900 # 15 minutes default
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        interval = int(sys.argv[1])
    run_loop(interval)
