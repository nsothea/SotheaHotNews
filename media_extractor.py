import os
import json
import re
import ssl
import urllib.parse
import requests
from bs4 import BeautifulSoup
import googlenewsdecoder

CACHE_FILE = "article_metadata_cache.json"
METADATA_CACHE = {}

if os.path.exists(CACHE_FILE):
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            METADATA_CACHE = json.load(f)
    except Exception:
        METADATA_CACHE = {}

def save_cache():
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(METADATA_CACHE, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

# Persistent newsroom video report cache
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
        r = requests.get(url, headers=headers, timeout=4)
        if r.status_code == 200:
            m = re.search(r'"videoId":"([a-zA-Z0-9_-]{11})"', r.text)
            if m:
                vid = m.group(1)
                embed_url = f'https://www.youtube.com/embed/{vid}'
                ARTICLE_VIDEO_CACHE[cache_key] = embed_url
                save_article_videos()
                return embed_url
    except Exception:
        pass
    return ""

# User-Agents for robust extraction:
# Social crawler user-agents (Facebook, Twitter) are whitelisted by virtually all major news publishers
# to allow reading og:image and article metadata without 403 Forbidden.
CRAWLER_HEADERS = [
    {
        'User-Agent': 'facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9'
    },
    {
        'User-Agent': 'Twitterbot/1.0',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9'
    },
    {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9'
    }
]

BAD_TEXT_TOKENS = [
    'cookie', 'subscribe', 'subscription', 'all rights reserved', 'advertisement', 'sign up',
    'newsletter', 'privacy policy', 'terms of service', 'read more:', 'follow us on',
    'to view this video please enable javascript', 'to play this audio please enable javascript',
    'consider upgrading to a web browser', 'supports html5 video',
    "editor's note: this is a developing story",
    'data mine', 'scrape the content', 'automated means', 'prior written permission',
    'prohibited uses include', 'prohibited without', 'rights licensing', 'content packages',
    'verify access', 'reader mode', 'already a subscriber', 'log in to continue',
    'create a free account', 'please enable js', 'disable any ad blocker',
    'you have been blocked', 'access denied'
]

def _is_clean_text(t: str) -> bool:
    if not t or len(t.strip()) < 25:
        return False
    low = t.lower()
    return not any(bad in low for bad in BAD_TEXT_TOKENS)

def extract_real_article_media(url: str, title: str = "", category_hint: str = "", force: bool = False) -> dict:
    """
    Decodes Google News redirect if needed, fetches the original article webpage
    using social crawler headers, and extracts authentic og:image, embedded video,
    full narrative article text, meta description, byline, and publication date.
    """
    if not url:
        return {'real_url': '', 'image': None, 'images': [], 'has_video': False, 'video_url': None, 'article_text': '', 'description': '', 'byline': '', 'published_time': ''}

    cache_key = url.strip()
    if not force and cache_key in METADATA_CACHE:
        cached = METADATA_CACHE[cache_key]
        img = cached.get('image')
        c_txt = cached.get('article_text', '')
        c_desc = cached.get('description', '')
        txt_ok = bool(c_txt) and _is_clean_text(c_txt)
        desc_ok = bool(c_desc) and _is_clean_text(c_desc)
        # Only use cache if not polluted by paywall/legal boilerplate and has usable text/description
        if img and 'Faaz-missile' not in img and 'twz.com' not in img and (txt_ok or desc_ok):
            return cached

    real_url = url
    if "news.google.com" in url:
        try:
            decoded = googlenewsdecoder.gnewsdecoder(url)
            if decoded.get("success") and decoded.get("decoded_url"):
                real_url = decoded["decoded_url"]
        except Exception:
            pass

    result = {
        'real_url': real_url,
        'image': None,
        'images': [],
        'has_video': False,
        'video_url': None
    }

    # Fetch publisher webpage with smart user-agents
    html = ""
    for headers in CRAWLER_HEADERS:
        try:
            resp = requests.get(real_url, headers=headers, timeout=6.0, verify=False)
            if resp.status_code == 200 and resp.text:
                html = resp.text[:400000]
                break
        except Exception:
            pass

    if html:
        soup = BeautifulSoup(html, 'html.parser')

        # 1. Authentic og:image or twitter:image
        found_images = []
        for prop in ['og:image', 'og:image:url', 'og:image:secure_url', 'twitter:image', 'twitter:image:src']:
            tag = soup.find('meta', attrs={'property': prop}) or soup.find('meta', attrs={'name': prop})
            if tag and tag.get('content'):
                img_cand = tag.get('content').strip()
                if img_cand.startswith('//'):
                    img_cand = 'https:' + img_cand
                elif img_cand.startswith('/'):
                    parsed = urllib.parse.urlparse(real_url)
                    img_cand = f"{parsed.scheme}://{parsed.netloc}{img_cand}"
                
                # Filter out useless logos, icons, avatars
                bad_tokens = ['logo', 'icon', 'avatar', 'placeholder', 'blank', 'transparent', 'pixel', 'advertisement', 'tracking']
                if img_cand not in found_images and not any(bad in img_cand.lower() for bad in bad_tokens):
                    found_images.append(img_cand)

        # Look for in-article lead/hero img tag if og:image was missing
        if not found_images:
            for img in soup.find_all('img'):
                src = img.get('src') or img.get('data-src') or ''
                src = src.strip()
                if src and any(src.lower().endswith(ext) or ext in src.lower() for ext in ['.jpg', '.jpeg', '.webp', '.png']):
                    bad_tokens = ['logo', 'icon', 'author', 'avatar', 'share', 'button']
                    if not any(bad in src.lower() for bad in bad_tokens):
                        if src.startswith('//'):
                            src = 'https:' + src
                        elif src.startswith('/'):
                            parsed = urllib.parse.urlparse(real_url)
                            src = f"{parsed.scheme}://{parsed.netloc}{src}"
                        found_images.append(src)
                        break

        if found_images:
            result['image'] = found_images[0]
            result['images'] = found_images

        # 2. Check for authentic video in original story
        og_video = soup.find('meta', attrs={'property': 'og:video'}) or soup.find('meta', attrs={'property': 'og:video:url'})
        if og_video and og_video.get('content'):
            v_url = og_video.get('content').strip()
            result['has_video'] = True
            result['video_url'] = v_url
        else:
            for ifr in soup.find_all('iframe'):
                src = ifr.get('src', '')
                yt_match = re.search(r'(?:youtube\.com/(?:embed/|watch\?v=)|youtu\.be/)([a-zA-Z0-9_-]{11})', src)
                if yt_match:
                    result['has_video'] = True
                    result['video_url'] = f"https://www.youtube.com/embed/{yt_match.group(1)}"
                    break

        # 3. Extract authentic in-depth article body text, byline, and published date
        byline_cand = ""
        date_cand = ""

        # 1. HTML elements with agency detection (e.g. Dmytro Hubenko with AFP, dpa)
        b_el = soup.find(class_=re.compile(r'byline|author-link|author-name|article__byline|story-byline|post-author', re.I))
        if b_el:
            parent_txt = b_el.parent.get_text(' ', strip=True) if b_el.parent else ''
            if parent_txt and len(parent_txt) < 80 and any(w in parent_txt.lower() for w in ['afp', 'dpa', 'reuters', 'ap', 'with ']):
                byline_cand = parent_txt
            else:
                byline_cand = b_el.get_text(strip=True)

        # 2. Schema.org JSON-LD (most reliable across major publishers)
        for s_tag in soup.find_all('script', type='application/ld+json'):
            try:
                js = json.loads(s_tag.string or '')
                items = js if isinstance(js, list) else [js]
                for it in items:
                    if not isinstance(it, dict): continue
                    if not byline_cand:
                        auth = it.get('author')
                        if isinstance(auth, list) and auth:
                            names = [a.get('name') for a in auth if isinstance(a, dict) and a.get('name')]
                            if names: byline_cand = ', '.join(names)
                        elif isinstance(auth, dict) and auth.get('name'):
                            byline_cand = auth.get('name')
                        elif isinstance(auth, str):
                            byline_cand = auth
                    if not date_cand:
                        dp = it.get('datePublished') or it.get('dateCreated')
                        if dp and isinstance(dp, str):
                            date_cand = dp
            except Exception:
                pass

        if not byline_cand:
            m_auth = soup.find('meta', attrs={'name': 'author'}) or soup.find('meta', attrs={'property': 'article:author'}) or soup.find('meta', attrs={'name': 'byl'})
            if m_auth and m_auth.get('content'):
                byline_cand = m_auth.get('content').strip()

        if not date_cand:
            m_time = soup.find('meta', attrs={'property': 'article:published_time'}) or soup.find('meta', attrs={'name': 'publish-date'}) or soup.find('meta', attrs={'name': 'date'})
            if m_time and m_time.get('content'):
                date_cand = m_time.get('content').strip()
            if not date_cand:
                t_el = soup.find('time')
                if t_el:
                    date_cand = t_el.get('datetime') or t_el.get_text(strip=True)

        if byline_cand:
            byline_cand = re.sub(r'^(by|written by|author:)\s*', '', byline_cand, flags=re.I).strip()
            byline_cand = re.sub(r'\s+', ' ', byline_cand)
            result['byline'] = byline_cand

        if date_cand:
            result['published_time'] = date_cand.strip()

        # Extract authentic meta description (critical fallback for paywalled sites like NYT/WSJ/FT)
        for d_prop in ['og:description', 'twitter:description', 'description']:
            d_tag = soup.find('meta', attrs={'property': d_prop}) or soup.find('meta', attrs={'name': d_prop})
            if d_tag and d_tag.get('content'):
                d_txt = re.sub(r'\s+', ' ', d_tag.get('content')).strip()
                if _is_clean_text(d_txt):
                    result['description'] = d_txt
                    break

        # Extract authentic narrative paragraphs (up to 15), strictly filtering paywall/bot-gate text
        extracted_paras = []
        article_elem = soup.find('article') or soup.find(class_=re.compile(r'article-body|story-body|entry-content|post-content|main-content|story-content', re.I)) or soup
        for p in article_elem.find_all('p'):
            t = p.get_text(strip=True)
            if len(t) > 40 and _is_clean_text(t):
                extracted_paras.append(t)
                if len(extracted_paras) >= 15:
                    break
        if extracted_paras:
            result['article_text'] = "\n\n".join(extracted_paras)

    # If authentic news report video not embedded, resolve via YouTube
    if not result['video_url'] and title:
        try:
            v = resolve_article_video(title, "")
            if v:
                result['has_video'] = True
                result['video_url'] = v
        except Exception:
            pass

    # Save to cache only if a real authentic image was extracted
    if result.get('image'):
        METADATA_CACHE[cache_key] = result
        save_cache()

    return result
