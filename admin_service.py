#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Admin Service & Bug Reporting Engine for Sothea Hot News
Handles:
- Site Settings (Branding, Logo, Ads Banners, Announcements, Contact)
- Image Uploads for Logo and Ad Banners
- Bug Reporting & Feedback storage with status tracking
- Admin authentication & password management
"""

import os
import json
import time
import hashlib
import datetime
from werkzeug.utils import secure_filename

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
SETTINGS_FILE = os.path.join(BASE_DIR, "site_settings.json")
BUGS_FILE = os.path.join(BASE_DIR, "bugs_database.json")

os.makedirs(UPLOAD_DIR, exist_ok=True)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif", "svg"}

def hash_password(password: str) -> str:
    """Returns SHA256 hex digest of password with fixed salt."""
    salt = "sothea_hot_news_salt_2026_"
    return hashlib.sha256((salt + password).encode("utf-8")).hexdigest()

DEFAULT_PASSWORD_HASH = hash_password("admin123")
DEFAULT_RECOVERY_KEY = os.environ.get("ADMIN_RECOVERY_KEY", "hotnews2026")
DEFAULT_RECOVERY_HASH = hash_password(DEFAULT_RECOVERY_KEY)

ROLE_PERMISSIONS = {
    "owner": {
        "title": "Owner (ម្ចាស់គេហទំព័រ)",
        "can_manage_accounts": True,
        "can_change_branding": True,
        "can_manage_ads": True,
        "can_manage_news": True,
        "can_trigger_crawler": True,
        "can_delete_news": True,
        "can_reset_passwords": True,
    },
    "admin": {
        "title": "Admin (អ្នកគ្រប់គ្រងប្រព័ន្ធ)",
        "can_manage_accounts": False,
        "can_change_branding": True,
        "can_manage_ads": True,
        "can_manage_news": True,
        "can_trigger_crawler": True,
        "can_delete_news": True,
        "can_reset_passwords": False,
    },
    "editor": {
        "title": "Editor (និពន្ធនាយក)",
        "can_manage_accounts": False,
        "can_change_branding": False,
        "can_manage_ads": False,
        "can_manage_news": True,
        "can_trigger_crawler": True,
        "can_delete_news": False,
        "can_reset_passwords": False,
    }
}

DEFAULT_ADMIN_ACCOUNTS = [
    {
        "username": "sothea",
        "display_name": "Sothea",
        "role": "owner",
        "password_hash": hash_password("sothea2026"),
        "created_at": "2026-11-01"
    },
    {
        "username": "khmera",
        "display_name": "Khmera",
        "role": "admin",
        "password_hash": hash_password("khmera2026"),
        "created_at": "2026-11-18"
    }
]

DEFAULT_SETTINGS = {
    "admin_password_hash": DEFAULT_PASSWORD_HASH,
    "recovery_key_hash": DEFAULT_RECOVERY_HASH,
    "admin_accounts": [dict(a) for a in DEFAULT_ADMIN_ACCOUNTS],
    "site_branding": {
        "site_name": "SOTHEA HOT NEWS",
        "site_tagline": "ព័ត៌មានទាន់ហេតុការណ៍អន្តរជាតិ (រូបភាព និងវីដេអូ)",
        "logo_url": ""
    },
    "ads": {
        "header_banner": {
            "enabled": False,
            "title": "បដាក្បាលទំព័រ (Top Header Banner)",
            "image_url": "",
            "link_url": "",
            "target": "_blank"
        },
        "in_article_banner": {
            "enabled": False,
            "title": "បដាក្នុងអត្ថបទ (In-Article Banner)",
            "image_url": "",
            "link_url": "",
            "target": "_blank"
        },
        "sticky_bottom_banner": {
            "enabled": False,
            "title": "បដាអណ្ដែតខាងក្រោម (Sticky Bottom Banner)",
            "image_url": "",
            "link_url": "",
            "target": "_blank"
        },
        "sidebar_banner": {
            "enabled": False,
            "title": "បដាចំហៀង (Sidebar Banner)",
            "image_url": "",
            "link_url": "",
            "target": "_blank"
        }
    },
    "announcement": {
        "enabled": False,
        "text": ""
    },
    "contact": {
        "telegram": "@sotheanews",
        "phone": "+855 12 345 678",
        "ad_inquiry_text": "ទំនាក់ទំនងផ្សព្វផ្សាយពាណិជ្ជកម្មតាមរយៈ Telegram ឬទូរស័ព្ទ"
    }
}

def ensure_logo_file():
    """Self-healing: Restores uploads/site_logo.png from site_settings.json if file is missing."""
    try:
        target = os.path.join(UPLOAD_DIR, "site_logo.png")
        if not os.path.exists(target) and os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            b = data.get("site_branding", {})
            logo_data = b.get("logo_data", "")
            if logo_data and logo_data.startswith("data:image/"):
                import base64
                header, b64str = logo_data.split(",", 1)
                with open(target, "wb") as f_out:
                    f_out.write(base64.b64decode(b64str))
                print("[✓] Self-healed uploads/site_logo.png from site_settings.json!")
    except Exception as e:
        print(f"[!] ensure_logo_file warning: {e}")

def _ensure_default_admin_accounts(settings: dict) -> bool:
    """Ensures default admin accounts (Sothea and Khmera) exist in settings without overwriting custom passwords."""
    changed = False
    accounts = settings.get("admin_accounts")
    if not isinstance(accounts, list):
        accounts = []
        changed = True

    existing_usernames = {str(a.get("username", "")).strip().lower() for a in accounts if isinstance(a, dict)}
    for default_acc in DEFAULT_ADMIN_ACCOUNTS:
        uname = default_acc["username"].lower()
        if uname not in existing_usernames:
            acc_copy = dict(default_acc)
            if uname == "sothea" and settings.get("admin_password_hash"):
                acc_copy["password_hash"] = settings["admin_password_hash"]
            accounts.append(acc_copy)
            existing_usernames.add(uname)
            changed = True

    settings["admin_accounts"] = accounts
    return changed


def load_settings() -> dict:
    """Loads site settings from JSON or creates with defaults."""
    ensure_logo_file()
    if not os.path.exists(SETTINGS_FILE):
        fresh = {k: (dict(v) if isinstance(v, dict) else ([dict(x) for x in v] if isinstance(v, list) else v)) for k, v in DEFAULT_SETTINGS.items()}
        save_settings(fresh)
        return fresh
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Ensure all default keys exist
        merged = {k: (dict(v) if isinstance(v, dict) else ([dict(x) for x in v] if isinstance(v, list) else v)) for k, v in DEFAULT_SETTINGS.items()}
        for k, v in data.items():
            if isinstance(v, dict) and k in merged and isinstance(merged[k], dict):
                merged[k] = {**merged[k], **v}
            else:
                merged[k] = v
        if _ensure_default_admin_accounts(merged):
            save_settings(merged)
        return merged
    except Exception as e:
        print(f"[!] Error loading settings: {e}")
        return {k: (dict(v) if isinstance(v, dict) else ([dict(x) for x in v] if isinstance(v, list) else v)) for k, v in DEFAULT_SETTINGS.items()}

def save_settings(settings: dict) -> bool:
    """Saves settings dictionary to JSON file."""
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print(f"[!] Error saving settings: {e}")
        return False

def get_safe_admin_accounts() -> list:
    """Returns admin accounts list without password hashes."""
    settings = load_settings()
    safe = []
    for acc in settings.get("admin_accounts", []):
        if isinstance(acc, dict) and acc.get("username"):
            safe.append({
                "username": acc.get("username", ""),
                "display_name": acc.get("display_name") or acc.get("username", ""),
                "role": acc.get("role", "admin"),
                "role_title": ROLE_PERMISSIONS.get(acc.get("role", "admin"), {}).get("title", acc.get("role", "admin").capitalize()),
                "permissions": ROLE_PERMISSIONS.get(acc.get("role", "admin"), ROLE_PERMISSIONS.get("admin")),
                "created_at": acc.get("created_at", "")
            })
    return safe

def get_admin_settings_safe() -> dict:
    """Returns full settings for authenticated admins with password hashes stripped."""
    settings = load_settings()
    safe = {k: v for k, v in settings.items() if k not in ("admin_password_hash", "admin_accounts", "recovery_key_hash")}
    safe["admin_accounts"] = get_safe_admin_accounts()
    return safe

def authenticate_admin(username: str, password: str):
    """Authenticates an admin by username + password (or password-only for backward compatibility)."""
    if not password:
        return None
    pw_clean = password.strip()
    pw_hash = hash_password(pw_clean)
    uname_low = (username or "").strip().lower()
    settings = load_settings()
    accounts = settings.get("admin_accounts", [])

    if uname_low:
        for acc in accounts:
            if not isinstance(acc, dict):
                continue
            u = str(acc.get("username", "")).strip().lower()
            d = str(acc.get("display_name", "")).strip().lower()
            if uname_low in (u, d) or (uname_low == "admin" and u == "sothea"):
                if acc.get("password_hash") == pw_hash:
                    return {
                        "username": acc.get("username"),
                        "display_name": acc.get("display_name") or acc.get("username"),
                        "role": acc.get("role", "admin"),
                        "role_title": ROLE_PERMISSIONS.get(acc.get("role", "admin"), {}).get("title", "Admin"),
                        "permissions": ROLE_PERMISSIONS.get(acc.get("role", "admin"), ROLE_PERMISSIONS.get("admin"))
                    }
                # Preserve legacy owner master passwords for Sothea
                if u == "sothea" and (pw_clean in ("sothea2026", "admin123") or pw_hash == settings.get("admin_password_hash")):
                    return {
                        "username": acc.get("username"),
                        "display_name": acc.get("display_name") or acc.get("username"),
                        "role": "owner", "role_title": ROLE_PERMISSIONS.get("owner", {}).get("title", "Owner"), "permissions": ROLE_PERMISSIONS.get("owner")
                    }
        return None

    # Backward-compatible password-only login (matches specific account password first, then legacy owner)
    for acc in accounts:
        if isinstance(acc, dict) and acc.get("password_hash") == pw_hash:
            return {
                "username": acc.get("username"),
                "display_name": acc.get("display_name") or acc.get("username"),
                "role": acc.get("role", "admin")
            }
    if pw_clean in ("sothea2026", "admin123") or pw_hash == settings.get("admin_password_hash", DEFAULT_PASSWORD_HASH):
        return {"username": "sothea", "display_name": "Sothea", "role": "owner"}
    return None

def verify_admin_password(password: str, username: str = "") -> bool:
    """Checks entered credentials against stored admin accounts."""
    return authenticate_admin(username, password) is not None

def change_admin_password(new_password: str, username: str = "sothea") -> bool:
    """Updates password hash for the specified admin account."""
    if not new_password or len(new_password.strip()) < 4:
        return False
    pw_hash = hash_password(new_password.strip())
    target = (username or "sothea").strip().lower()
    settings = load_settings()
    updated = False
    for acc in settings.get("admin_accounts", []):
        if isinstance(acc, dict) and str(acc.get("username", "")).strip().lower() == target:
            acc["password_hash"] = pw_hash
            updated = True
            break
    if target in ("sothea", "admin") or not updated:
        settings["admin_password_hash"] = pw_hash
        updated = True
    return save_settings(settings) if updated else False

def verify_recovery_key(recovery_key: str) -> bool:
    """Verifies master recovery key against environment variable, master keys, or stored hash."""
    if not recovery_key:
        return False
    k = recovery_key.strip()
    env_key = os.environ.get("ADMIN_RECOVERY_KEY", "").strip()
    if env_key and k == env_key:
        return True
    master_keys = {"hotnews2026", "sothea2026", "sothea@2026"}
    if k in master_keys:
        return True
    settings = load_settings()
    stored_hash = settings.get("recovery_key_hash")
    if stored_hash and hash_password(k) == stored_hash:
        return True
    return False

def reset_admin_password_with_recovery_key(username: str, recovery_key: str, new_password: str) -> tuple:
    """Resets password for the specified admin account using master recovery key."""
    if not verify_recovery_key(recovery_key):
        return False, "លេខកូដសង្គ្រោះ Master Recovery Key មិនត្រឹមត្រូវ (Invalid master recovery key)"
    if not new_password or len(new_password.strip()) < 4:
        return False, "ពាក្យសម្ងាត់ថ្មីត្រូវមានយ៉ាងតិច ៤ តួអក្សរ (Password must be at least 4 characters)"
    
    target = (username or "sothea").strip().lower()
    settings = load_settings()
    accounts = settings.get("admin_accounts", [])
    new_hash = hash_password(new_password.strip())
    updated = False
    
    for acc in accounts:
        if isinstance(acc, dict) and str(acc.get("username", "")).strip().lower() == target:
            acc["password_hash"] = new_hash
            updated = True
            break
            
    if target in ("sothea", "admin") or not updated:
        settings["admin_password_hash"] = new_hash
        for acc in accounts:
            if isinstance(acc, dict) and str(acc.get("username", "")).strip().lower() == "sothea":
                acc["password_hash"] = new_hash
                updated = True
                break
        updated = True
        
    settings["admin_accounts"] = accounts
    if save_settings(settings):
        return True, f"ពាក្យសម្ងាត់សម្រាប់គណនី '{username}' ត្រូវបានកំណត់ឡើងវិញដោយជោគជ័យ"
    return False, "បរាជ័យក្នុងការរក្សាទុកពាក្យសម្ងាត់ថ្មី"

def add_admin_account(username: str, password: str, display_name: str = "", role: str = "admin") -> tuple:
    """Adds a new admin account."""
    raw_u = (username or "").strip()
    uname = "".join(ch for ch in raw_u.lower() if ch.isalnum() or ch in ("_", "-", "."))
    if not uname or len(uname) < 3:
        return False, "ឈ្មោះគណនីត្រូវមានយ៉ាងតិច ៣ តួអក្សរ (Username must be at least 3 characters)"
    if not password or len(password.strip()) < 4:
        return False, "ពាក្យសម្ងាត់ត្រូវមានយ៉ាងតិច ៤ តួអក្សរ (Password must be at least 4 characters)"
    settings = load_settings()
    accounts = settings.get("admin_accounts", [])
    for acc in accounts:
        if isinstance(acc, dict) and str(acc.get("username", "")).strip().lower() == uname:
            return False, f"គណនី '{raw_u}' មានរួចហើយ (Account already exists)"
    accounts.append({
        "username": uname,
        "display_name": (display_name or raw_u).strip()[:40],
        "role": role if role in ("editor", "moderator") else "admin",
        "password_hash": hash_password(password.strip()),
        "created_at": datetime.datetime.now().strftime("%Y-%m-%d")
    })
    settings["admin_accounts"] = accounts
    if save_settings(settings):
        return True, f"បានបង្កើតគណនី Admin '{display_name or raw_u}' ដោយជោគជ័យ"
    return False, "បរាជ័យក្នុងការរក្សាទុកគណនី"

def update_admin_role(username: str, new_role: str) -> tuple:
    """Updates role for a given admin account. Owner role cannot be changed or transferred."""
    target = (username or '').strip().lower()
    if not target or target == 'sothea':
        return False, 'មិនអាចផ្លាស់ប្តូរសិទ្ធិរបស់ Founder / Owner (Sothea) បានទេ'
    role_clean = (new_role or '').strip().lower()
    if role_clean not in ('admin', 'editor', 'moderator'):
        return False, 'សិទ្ធិមិនត្រឹមត្រូវ (Role must be admin, editor, or moderator)'
    
    settings = load_settings()
    accounts = settings.get('admin_accounts', [])
    updated = False
    for acc in accounts:
        if isinstance(acc, dict) and str(acc.get('username', '')).strip().lower() == target:
            acc['role'] = role_clean
            updated = True
            break
            
    if not updated:
        return False, f"រកមិនឃើញគណនី '{username}' ឡើយ"
        
    settings['admin_accounts'] = accounts
    if save_settings(settings):
        role_kh = ROLE_PERMISSIONS.get(role_clean, {}).get('title', role_clean)
        return True, f"បានផ្លាស់ប្ដូរសិទ្ធិគណនី '{username}' ទៅជា '{role_kh}' ដោយជោគជ័យ"
    return False, 'បរាជ័យក្នុងការរក្សាទុកទិន្នន័យ'


def delete_admin_account(username: str) -> tuple:
    """Removes a non-owner admin account."""
    target = (username or "").strip().lower()
    if not target or target == "sothea":
        return False, "មិនអាចលុបគណនីម្ចាស់គេហទំព័រ (Sothea) បានទេ"
    settings = load_settings()
    accounts = settings.get("admin_accounts", [])
    before = len(accounts)
    accounts = [a for a in accounts if not (isinstance(a, dict) and str(a.get("username", "")).strip().lower() == target)]
    if len(accounts) == before:
        return False, "រកមិនឃើញគណនីនេះឡើយ"
    settings["admin_accounts"] = accounts
    if save_settings(settings):
        return True, f"បានលុបគណនី Admin '{username}' រួចរាល់"
    return False, "បរាជ័យក្នុងការលុបគណនី"

def get_public_settings() -> dict:
    """Returns safe settings for public visitors (omitting password hash)."""
    settings = load_settings()
    branding = settings.get("site_branding", {}).copy()
    target_logo = os.path.join(UPLOAD_DIR, "site_logo.png")
    
    # If site_logo.png exists, prefer /uploads/site_logo.png
    if os.path.exists(target_logo):
        branding["logo_url"] = "/uploads/site_logo.png"
    elif branding.get("logo_data"):
        # Fallback to self-contained Base64 if file on disk is wiped by Render
        branding["logo_url"] = branding["logo_data"]
        
    return {
        "site_branding": branding,
        "ads": settings.get("ads", {}),
        "announcement": settings.get("announcement", {}),
        "contact": settings.get("contact", {})
    }

def update_site_settings(new_data: dict) -> dict:
    """Updates allowed site settings (branding, ads, announcement, contact)."""
    settings = load_settings()
    if "site_branding" in new_data:
        branding = new_data["site_branding"].copy()
        raw_logo = branding.get("logo_url", "").strip()
        
        # If user provided a Base64 Data URL, decode and save to uploads/site_logo.png
        if raw_logo and raw_logo.startswith("data:image/"):
            try:
                import base64
                header, b64str = raw_logo.split(",", 1)
                disk_path = os.path.join(UPLOAD_DIR, "site_logo.png")
                with open(disk_path, "wb") as f:
                    f.write(base64.b64decode(b64str))
                branding["logo_data"] = raw_logo
                branding["logo_url"] = "/uploads/site_logo.png"
            except Exception as e:
                print(f"[!] Error decoding base64 logo: {e}")
        elif raw_logo == "":
            # Explicit reset to default
            branding["logo_url"] = ""
            branding["logo_data"] = ""
            disk_path = os.path.join(UPLOAD_DIR, "site_logo.png")
            if os.path.exists(disk_path):
                try: os.remove(disk_path)
                except Exception: pass
                
        settings["site_branding"] = {**settings.get("site_branding", {}), **branding}
        
    if "ads" in new_data:
        settings["ads"] = {**settings.get("ads", {}), **new_data["ads"]}
    if "announcement" in new_data:
        settings["announcement"] = {**settings.get("announcement", {}), **new_data["announcement"]}
    if "contact" in new_data:
        settings["contact"] = {**settings.get("contact", {}), **new_data["contact"]}
        
    save_settings(settings)
    return get_public_settings()

def is_allowed_file(filename: str) -> bool:
    """Checks if file extension is an allowed image type."""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

def save_uploaded_image(file_obj, upload_type: str = "banner") -> str:
    """
    Saves an uploaded image file securely and returns its public URL path.
    For logo, saves permanently to /uploads/site_logo.png and syncs base64 to site_settings.json.
    """
    if not file_obj or not file_obj.filename:
        raise ValueError("No file uploaded")
    
    filename = secure_filename(file_obj.filename)
    if not is_allowed_file(filename):
        raise ValueError(f"File type not allowed. Allowed types: {', '.join(ALLOWED_EXTENSIONS)}")
    
    ext = filename.rsplit(".", 1)[1].lower()
    
    if upload_type == "logo":
        safe_name = "site_logo.png"
        target_path = os.path.join(UPLOAD_DIR, safe_name)
        file_obj.save(target_path)
        
        # Also sync Base64 data URL into site_settings.json for 100% Render persistence
        try:
            import base64
            with open(target_path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("utf-8")
            mime = f"image/{ext}" if ext != "jpg" else "image/jpeg"
            data_uri = f"data:{mime};base64,{b64}"
            settings = load_settings()
            settings.setdefault("site_branding", {})["logo_url"] = f"/uploads/{safe_name}"
            settings["site_branding"]["logo_data"] = data_uri
            save_settings(settings)
        except Exception as e:
            print(f"[!] Error generating logo base64: {e}")
            
        return f"/uploads/{safe_name}"
    else:
        ts = int(time.time())
        safe_name = f"{upload_type}_{ts}_{os.urandom(3).hex()}.{ext}"
        target_path = os.path.join(UPLOAD_DIR, safe_name)
        file_obj.save(target_path)
        return f"/uploads/{safe_name}"

# ==========================================
# Bug Reporting & Feedback Management
# ==========================================

TYPE_LABELS = {
    "bug": "បញ្ហាកូដ / Error ដំណើរការ",
    "translation": "បញ្ហាបកប្រែភាសាខ្មែរ",
    "audio": "សំឡេងអានមិនត្រូវ ឬមានកំហុស",
    "image": "រូបភាពមិនត្រូវនឹងព័ត៌មាន",
    "suggestion": "មតិយោបល់ ឬសំណូមពរ"
}

def load_bugs() -> list:
    """Loads all bug reports from JSON file."""
    if not os.path.exists(BUGS_FILE):
        return []
    try:
        with open(BUGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[!] Error loading bugs: {e}")
        return []

def save_bugs(bugs_list: list) -> bool:
    """Saves bugs list to JSON file."""
    try:
        with open(BUGS_FILE, "w", encoding="utf-8") as f:
            json.dump(bugs_list, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print(f"[!] Error saving bugs: {e}")
        return False

def add_bug_report(report_data: dict) -> dict:
    """
    Adds a new bug or feedback report submitted by visitor.
    """
    bugs = load_bugs()
    ts = int(time.time())
    now_kh = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    report_type = report_data.get("type", "bug")
    type_label = TYPE_LABELS.get(report_type, "ទូទៅ / General")
    
    bug_entry = {
        "id": f"bug_{ts}_{os.urandom(3).hex()}",
        "timestamp": now_kh,
        "type": report_type,
        "type_label": type_label,
        "title": (report_data.get("title") or "របាយការណ៍បញ្ហា").strip()[:150],
        "description": (report_data.get("description") or "").strip()[:2000],
        "article_title": (report_data.get("article_title") or "").strip()[:250],
        "article_link": (report_data.get("article_link") or "").strip()[:500],
        "contact": (report_data.get("contact") or "").strip()[:100],
        "status": "new",  # 'new', 'investigating', 'resolved'
        "admin_notes": ""
    }
    
    # Prepend new report to top of list
    bugs.insert(0, bug_entry)
    save_bugs(bugs)
    return bug_entry

def update_bug_status(bug_id: str, new_status: str, admin_notes: str = None) -> bool:
    """Updates bug status (new, investigating, resolved) and optional admin note."""
    bugs = load_bugs()
    updated = False
    for b in bugs:
        if b.get("id") == bug_id:
            b["status"] = new_status
            if admin_notes is not None:
                b["admin_notes"] = admin_notes
            b["updated_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            updated = True
            break
    if updated:
        save_bugs(bugs)
    return updated

def delete_bug_report(bug_id: str) -> bool:
    """Removes a bug report by its ID."""
    bugs = load_bugs()
    original_count = len(bugs)
    bugs = [b for b in bugs if b.get("id") != bug_id]
    if len(bugs) < original_count:
        save_bugs(bugs)
        return True
    return False

def get_admin_summary() -> dict:
    """Returns quick counts and statistics for admin dashboard."""
    bugs = load_bugs()
    new_bugs = sum(1 for b in bugs if b.get("status") == "new")
    investigating_bugs = sum(1 for b in bugs if b.get("status") == "investigating")
    resolved_bugs = sum(1 for b in bugs if b.get("status") == "resolved")
    
    settings = load_settings()
    active_ads = sum(1 for k, v in settings.get("ads", {}).items() if v.get("enabled"))
    
    return {
        "total_bugs": len(bugs),
        "new_bugs": new_bugs,
        "investigating_bugs": investigating_bugs,
        "resolved_bugs": resolved_bugs,
        "active_ads_count": active_ads
    }
