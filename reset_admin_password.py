"""
CLI utility to reset admin passwords offline without needing the web UI.
Usage:
    python reset_admin_password.py
    python reset_admin_password.py --user sothea --pass myNewPassword
"""
import sys
import argparse
import admin_service
import sync_upload_folder

def main():
    parser = argparse.ArgumentParser(description="Reset SotheaHotNews admin password")
    parser.add_argument("--user", "-u", default="sothea", help="Username of admin to reset (default: sothea)")
    parser.add_argument("--password", "-p", default="", help="New password (will prompt if omitted)")
    args = parser.parse_args()

    username = args.user.strip()
    password = args.password.strip()

    if not password:
        print("=" * 60)
        print("  SOTHEA HOT NEWS - ADMIN PASSWORD RESET UTILITY")
        print("=" * 60)
        print(f"Target Admin Account: {username}")
        password = input("Enter new password (at least 4 chars): ").strip()

    if len(password) < 4:
        print("[!] Error: Password must be at least 4 characters long.")
        sys.exit(1)

    ok = admin_service.change_admin_password(password, username)
    if ok:
        print(f"[✓] Success: Password for admin '{username}' has been updated successfully!")
        print("[*] Synchronizing to D:\\SotheaHotNews_Upload...")
        sync_upload_folder.sync_folders()
        print("[✓] Complete! You can now run 'push_to_github.bat' or upload D:\\SotheaHotNews_Upload to deploy.")
    else:
        print(f"[!] Failed to update password for '{username}'.")
        sys.exit(1)

if __name__ == "__main__":
    main()
