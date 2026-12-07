import os
import re
import hashlib
import asyncio
import logging
import urllib.request
import urllib.parse
import concurrent.futures

logger = logging.getLogger("tts_service")

AUDIO_CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".audio_cache")
os.makedirs(AUDIO_CACHE_DIR, exist_ok=True)

# Deep Neural Khmer Voice (Microsoft Azure Deep Neural Male News Anchor)
VOICES = {
    "piseth": "km-KH-PisethNeural",    # Male News Anchor (លោក ពិសិដ្ឋ - សំឡេងបុរសរណ្តំ ពិរោះ)
}
DEFAULT_VOICE = "piseth"

# Major Khmer conjunctions where authentic TV news presenters take natural breathing micro-pauses
KHMER_TRANSITIONS = [
    "ខណៈដែល", "ទន្ទឹមនឹងនេះ", "ប៉ុន្តែ", "ដោយសារតែ", "ដោយសារ",
    "ដើម្បី", "ព្រមទាំង", "លើសពីនេះ", "យ៉ាងណាមិញ", "ជាមួយគ្នានេះ",
    "បើតាមការបញ្ជាក់", "យោងតាមសេចក្តីរាយការណ៍", "យោងតាម"
]

# Natural Khmer phonetic names for major news outlets so TTS never opens in raw English
SOURCE_KHMER_NAMES = [
    ("bbc news", "ប៊ីប៊ីស៊ី"),
    ("bbc", "ប៊ីប៊ីស៊ី"),
    ("reuters", "រ៉យទ័រ"),
    ("associated press", "អេភី"),
    ("ap news", "អេភី"),
    ("the guardian", "ដឹ ហ្គាឌាន"),
    ("new york times", "ញូវយ៉កថាមស៍"),
    ("washington post", "វ៉ាស៊ីនតោនប៉ុស្តិ៍"),
    ("wall street journal", "វ៉លស្ទ្រីតជើណល"),
    ("france 24", "បារាំង ២៤"),
    ("al jazeera", "អាល់ចាហ្ស៊ីរ៉ា"),
    ("deutsche welle", "ឌីដាប់ប៊ែលយូ"),
    ("dw.com", "ឌីដាប់ប៊ែលយូ"),
    ("dw", "ឌីដាប់ប៊ែលយូ"),
    ("cnn", "ស៊ីអិនអិន"),
    ("cnbc", "ស៊ីអិនប៊ីស៊ី"),
    ("abc news", "អេប៊ីស៊ី"),
    ("nbc news", "អិនប៊ីស៊ី"),
    ("cbs news", "ស៊ីប៊ីអេស"),
    ("bloomberg", "ប្ល៊ូមប៊ឺក"),
    ("financial times", "ហ្វាយនែនសលថាមស៍"),
    ("euronews", "អឺរ៉ូញូវស៍"),
    ("politico", "ប៉ូលីទីកូ"),
    ("npr", "អិនភីអា"),
    ("the diplomat", "ដឹ ឌីប្លូម៉ាត"),
    ("khmer times", "ខ្មែរថាមស៍"),
    ("camboja news", "ខេមបូចា"),
    ("camboja", "ខេមបូចា"),
    ("phnom penh post", "ភ្នំពេញប៉ុស្តិ៍"),
    ("kiripost", "គិរីប៉ុស្តិ៍"),
    ("cambodianess", "ខេមបូឌាណេស"),
    ("the war zone", "ដឹ វ៉ហ្សូន"),
    ("defense one", "ឌីហ្វែនស៍វ៉ាន់"),
    ("defense news", "ឌីហ្វែនស៍ញូវស៍"),
    ("times of israel", "ថាមស៍ អហ្វ អ៊ីស្រាអែល"),
    ("jerusalem post", "យេរូសាឡិមប៉ុស្តិ៍"),
    ("middle east eye", "មីដលអ៊ីសអាយ"),
    ("al-monitor", "អាល់ម៉ូនីទ័រ"),
    ("anadolu", "អាណាដូលូ"),
    ("asharq al-awsat", "អាសាក អាល់អៅសាត"),
    ("kyiv independent", "គៀវ អ៊ីនឌីផែនដិន"),
    ("irrawaddy", "អ៊ីរ៉ាវ៉ាឌី"),
    ("myanmar now", "មីយ៉ាន់ម៉ាណៅ"),
    ("dvb english", "ឌីវីប៊ី"),
    ("the thaiger", "ដឹ ថៃហ្គឺ"),
    ("bangkok post", "បាងកកប៉ុស្តិ៍"),
    ("thai pbs", "ថៃភីប៊ីអេស"),
    ("dabanga", "វិទ្យុដាបាងហ្គា"),
    ("ars technica", "អាស តិចនីកា"),
    ("techcrunch", "តិចក្រាន់ឆ៍"),
    ("the verge", "ដឹ វើច"),
    ("wired", "វ៉ាយអឺដ"),
    ("grist", "ហ្គ្រីស"),
    ("nature", "ណេឈ័រ"),
]


def has_khmer_chars(text: str) -> bool:
    return any("\u1780" <= ch <= "\u17ff" for ch in (text or ""))


def localize_source_name(source: str) -> str:
    """Converts English media names into natural Khmer pronunciation for pure-Khmer speech."""
    raw = (source or "").strip()
    if not raw:
        return "សារព័ត៌មានអន្តរជាតិ"
    if has_khmer_chars(raw):
        return raw
    low = raw.lower()
    for key, km_name in SOURCE_KHMER_NAMES:
        if key in low:
            return km_name
    return "សារព័ត៌មានអន្តរជាតិ"


def clean_text_for_speech(text: str) -> str:
    """Cleans Markdown, HTML, URLs, English parenthetical glosses, and excess punctuation for pure Khmer speech."""
    if not text:
        return ""
    # Strip URLs and HTML tags
    t = re.sub(r"https?://\S+", " ", text)
    t = re.sub(r"<[^>]+>", " ", t)
    # Remove English-only parenthetical glosses like "(Netanyahu)", "(Drone)", "(ISW)", "(ICT)"
    t = re.sub(r"\(\s*[A-Za-z0-9\s\-.,&/'\u2019+:;!?]+\s*\)", " ", t)
    # Replace English publisher names that appear inside Khmer summary templates
    for en_key, km_val in SOURCE_KHMER_NAMES:
        t = re.sub(rf"(?<![A-Za-z]){re.escape(en_key)}(?![A-Za-z])", km_val, t, flags=re.IGNORECASE)
    # Strip markdown symbols and quotation/bracket noise
    t = re.sub(r"[*_#`\[\]]", " ", t)
    t = re.sub(r"""[(){}\u00ab\u00bb"'\u201c\u201d\u2019]""", " ", t)
    # Normalize multiple whitespace
    t = re.sub(r"\s+", " ", t).strip()
    return t


def polish_khmer_for_prosody(text: str) -> str:
    """
    Polishes Khmer text for natural Deep Neural prosody, emotional phrasing,
    and realistic news-anchor breathing pauses.
    """
    clean = clean_text_for_speech(text)
    if not clean:
        return ""

    # Ensure natural breathing pauses after Khmer full-stops and punctuation
    clean = re.sub(r"([។៖!?])", r"\1 ", clean)

    # Add subtle breathing space before major conjunctions/transitions if not already spaced
    for trans in KHMER_TRANSITIONS:
        pattern = re.compile(rf"([^\s។៖,])({re.escape(trans)})")
        clean = pattern.sub(r"\1 \2", clean)

    # Clean up duplicated spaces
    clean = re.sub(r"\s{2,}", " ", clean).strip()
    return clean


def chunk_khmer_text(text: str, target_size: int = 450) -> list:
    """
    Splits long Khmer text into coherent sentence chunks so TTS engines
    handle them rapidly without latency or buffer truncation.
    """
    clean = polish_khmer_for_prosody(text)
    if not clean:
        return []

    # Pair each sentence with its trailing delimiter so punctuation never becomes an orphan mini-chunk
    raw_parts = re.split(r"([។\n]+)", clean)
    sentences = []
    i = 0
    while i < len(raw_parts):
        seg = raw_parts[i]
        delim = raw_parts[i + 1] if i + 1 < len(raw_parts) else ""
        combined = (seg + delim)
        if combined.strip():
            sentences.append(combined)
        i += 2

    chunks = []
    curr = ""

    for s in sentences:
        if len(curr) + len(s) <= target_size:
            curr += s
        else:
            if curr.strip():
                c_clean = re.sub(r"^[។៖, ]+", "", curr).strip()
                if c_clean:
                    chunks.append(c_clean)
            if len(s) > target_size:
                parts = re.split(r"([ ,]+)", s)
                sub = ""
                for p in parts:
                    if len(sub) + len(p) <= target_size:
                        sub += p
                    else:
                        sub_clean = re.sub(r"^[។៖, ]+", "", sub).strip()
                        if sub_clean:
                            chunks.append(sub_clean)
                        sub = p
                sub_clean = re.sub(r"^[។៖, ]+", "", sub).strip()
                if sub_clean:
                    chunks.append(sub_clean)
                curr = ""
            else:
                curr = s

    if curr.strip():
        c_clean = re.sub(r"^[។៖, ]+", "", curr).strip()
        if c_clean:
            chunks.append(c_clean)

    return chunks


def prune_audio_cache(max_mb: float = 60.0):
    """Keeps .audio_cache bounded so Render Free Tier ephemeral disk never overflows."""
    try:
        files = []
        total_bytes = 0
        for fname in os.listdir(AUDIO_CACHE_DIR):
            if not fname.endswith(".mp3"):
                continue
            fpath = os.path.join(AUDIO_CACHE_DIR, fname)
            try:
                st = os.stat(fpath)
                total_bytes += st.st_size
                files.append((st.st_mtime, st.st_size, fpath))
            except Exception:
                pass
        limit_bytes = int(max_mb * 1024 * 1024)
        if total_bytes <= limit_bytes:
            return
        files.sort(key=lambda x: x[0])  # oldest first
        for _, fsize, fpath in files:
            if total_bytes <= limit_bytes:
                break
            try:
                os.remove(fpath)
                total_bytes -= fsize
            except Exception:
                pass
    except Exception:
        pass


def _generate_edge_neural_tts(chunks: list, voice_id: str, output_path: str, rate: str = "-3%") -> bool:
    """Generates MP3 concurrently using Microsoft Edge Deep Neural Male Khmer Voice (Piseth)."""
    try:
        import time as _t
        import edge_tts

        deadline = _t.monotonic() + 55.0

        async def _synth_text(txt: str, max_attempts: int = 3) -> bytes:
            for attempt in range(max_attempts):
                if _t.monotonic() > deadline:
                    return b""
                try:
                    if attempt > 0:
                        await asyncio.sleep(0.3 * attempt)
                    c = edge_tts.Communicate(txt, voice_id, rate=rate, pitch="+0Hz")
                    buf = bytearray()

                    async def _collect():
                        async for msg in c.stream():
                            if msg["type"] == "audio":
                                buf.extend(msg["data"])

                    await asyncio.wait_for(_collect(), timeout=22.0)
                    if len(buf) > 500:
                        return bytes(buf)
                except Exception as exc:
                    logger.debug(f"[TTS] Edge attempt {attempt} failed: {exc}")
            return b""

        async def _synth_chunk_with_split(idx: int, chunk_text: str, sem: asyncio.Semaphore):
            async with sem:
                data = await _synth_text(chunk_text, max_attempts=3)
                if not data and len(chunk_text) > 220 and _t.monotonic() < deadline:
                    # Sub-split failed chunk cleanly in half and retry each half
                    sub_chunks = chunk_khmer_text(chunk_text, target_size=max(180, len(chunk_text) // 2))
                    if len(sub_chunks) > 1:
                        sub_parts = []
                        for sc in sub_chunks:
                            sd = await _synth_text(sc, max_attempts=2)
                            if not sd:
                                sub_parts = []
                                break
                            sub_parts.append(sd)
                        if sub_parts:
                            data = b"".join(sub_parts)
                return idx, data

        async def _run():
            sem = asyncio.Semaphore(3)
            results = await asyncio.gather(
                *(_synth_chunk_with_split(i, chunk_text, sem) for i, chunk_text in enumerate(chunks))
            )
            results.sort(key=lambda x: x[0])
            parts = [data for _, data in results]
            if not parts or any(not d for d in parts):
                return False

            combined_mp3 = b"".join(parts)
            if len(combined_mp3) > 1000:
                tmp_out = output_path + ".tmp"
                with open(tmp_out, "wb") as f:
                    f.write(combined_mp3)
                os.replace(tmp_out, output_path)
                prune_audio_cache(60.0)
                return True
            return False

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(_run())
        finally:
            loop.close()
    except Exception as e:
        logger.warning(f"[TTS] Edge Neural TTS error: {e}")
        return False


def generate_khmer_audio_info(text: str, cache_key: str = "", voice: str = "piseth", rate: str = "-3%") -> dict:
    """
    Generates natural Khmer news speech audio exclusively using the Microsoft Azure
    Deep Neural Male News Anchor voice (km-KH-PisethNeural) without female voice fallbacks.
    """
    # Keep Khmer chunks at <=700 chars (~2,100 UTF-8 bytes) so Microsoft SSML 4KB limit never drops or stalls
    chunks = chunk_khmer_text(text, target_size=700)
    if not chunks:
        return {"path": "", "actual_voice": ""}

    voice_id = VOICES[DEFAULT_VOICE]
    voice_tag = DEFAULT_VOICE

    base_key = f"{voice_tag}_{cache_key or ' '.join(chunks)}_{rate}"
    edge_hash = hashlib.md5(f"v5_edge_{base_key}".encode("utf-8")).hexdigest()
    edge_path = os.path.join(AUDIO_CACHE_DIR, f"{voice_tag}_{edge_hash}.mp3")

    if os.path.exists(edge_path) and os.path.getsize(edge_path) > 2000:
        return {"path": edge_path, "actual_voice": voice_tag}

    success = _generate_edge_neural_tts(chunks, voice_id, edge_path, rate=rate)
    if success and os.path.exists(edge_path) and os.path.getsize(edge_path) > 2000:
        return {"path": edge_path, "actual_voice": voice_tag}

    return {"path": "", "actual_voice": ""}


def generate_khmer_audio(text: str, cache_key: str = "", voice: str = "piseth", rate: str = "-3%") -> str:
    return generate_khmer_audio_info(text, cache_key=cache_key, voice=voice, rate=rate).get("path", "")


def build_article_speech_script(article: dict) -> str:
    """Constructs full pure-Khmer broadcast script for an article without truncating."""
    if not article:
        return ""

    source_km = localize_source_name(article.get("source", ""))
    raw_title_kh = (article.get("title_kh") or "").strip()
    summary_kh = (article.get("summary_kh") or "").strip()

    clean_summary = clean_text_for_speech(summary_kh)
    clean_title_km = clean_text_for_speech(raw_title_kh)

    if not clean_summary and clean_title_km:
        clean_summary = clean_title_km

    if clean_title_km and clean_title_km[:35] not in clean_summary[:250]:
        if clean_summary.startswith("យោងតាមសេចក្តីរាយការណ៍") or clean_summary.startswith("សេចក្តីរាយការណ៍"):
            script = clean_summary
        else:
            script = f"ព័ត៌មានពី {source_km}៖ {clean_title_km}។ {clean_summary}"
    else:
        script = clean_summary

    if not script or not has_khmer_chars(script):
        script = f"ព័ត៌មានទាន់ហេតុការណ៍ពី {source_km}។"

    return script


def get_article_audio_info(article: dict, voice: str = "piseth") -> dict:
    """Returns {'path': str, 'actual_voice': str} for the full in-depth Khmer news report script."""
    script = build_article_speech_script(article)
    if not script:
        return {"path": "", "actual_voice": ""}

    script_hash = hashlib.md5(script.encode("utf-8")).hexdigest()[:12]
    link_or_title = (article.get("link") or article.get("title_en") or "")
    cache_id = f"v5_{link_or_title}_{script_hash}"
    return generate_khmer_audio_info(script, cache_key=cache_id, voice=voice, rate="-3%")


def get_article_audio_path(article: dict, voice: str = "piseth") -> str:
    """Returns cached MP3 path for the full in-depth Khmer news report script."""
    return get_article_audio_info(article, voice=voice).get("path", "")
