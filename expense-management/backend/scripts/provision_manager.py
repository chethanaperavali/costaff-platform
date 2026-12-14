from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from supabase import create_client
from supabase_auth.errors import AuthApiError


load_dotenv(Path(__file__).resolve().parents[1] / ".env")

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
APP_PUBLIC_URL = os.getenv("APP_PUBLIC_URL", "http://localhost:3000").rstrip("/")
EMAIL = "chethanaperavali38@gmail.com"
FULL_NAME = "Chethana Peravali"


def extract_action_link(generated: object) -> str | None:
    if isinstance(generated, dict):
        properties = generated.get("properties", {})
        if isinstance(properties, dict):
            return properties.get("action_link")
        return generated.get("action_link")
    properties = getattr(generated, "properties", None)
    if isinstance(properties, dict):
        return properties.get("action_link")
    return getattr(generated, "action_link", None)


def extract_user(generated: object) -> object:
    if isinstance(generated, dict):
        properties = generated.get("properties", {})
        user = generated.get("user")
        if user is None and isinstance(properties, dict):
            user = properties.get("user")
        return user
    user = getattr(generated, "user", None)
    if user is None:
        properties = getattr(generated, "properties", None)
        user = getattr(properties, "user", None)
    return user


def main() -> int:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        print("Configure SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in backend/.env.", file=sys.stderr)
        return 1

    client = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
    try:
        generated = client.auth.admin.generate_link(
            {
                "type": "invite",
                "email": EMAIL,
                "options": {"redirect_to": f"{APP_PUBLIC_URL}/account-setup"},
            }
        )
    except AuthApiError as exc:
        if exc.code not in ("email_exists", "user_already_exists"):
            print(f"Could not create the manager invite: {exc.message}", file=sys.stderr)
            return 1
        try:
            generated = client.auth.admin.generate_link(
                {
                    "type": "recovery",
                    "email": EMAIL,
                    "options": {
                        "redirect_to": f"{APP_PUBLIC_URL}/account-setup?flow=recovery"
                    },
                }
            )
        except AuthApiError as recovery_error:
            print(
                f"Could not create a password recovery link: {recovery_error.message}",
                file=sys.stderr,
            )
            return 1
    user = extract_user(generated)
    if user is None:
        print("Supabase did not return a user for the manager invite.", file=sys.stderr)
        return 1

    user_id = str(getattr(user, "id", None) if hasattr(user, "id") else user["id"])
    profile = {
        "user_id": user_id,
        "employee_id": user_id,
        "email": EMAIL,
        "full_name": FULL_NAME,
        "role": "manager",
        "department": "Management",
        "superior_id": None,
        "manager_id": None,
        "account_status": "active",
    }
    client.table("employee_hierarchy").upsert(
        {
            "employee_id": user_id,
            "employee_name": FULL_NAME,
            "employee_email": EMAIL,
            "employee_role": "manager",
            "superior_id": None,
            "manager_id": None,
            "department": "Management",
            "account_status": "active",
        }
    ).execute()
    client.table("user_profiles").upsert(profile, on_conflict="user_id").execute()

    action_link = extract_action_link(generated)
    if not action_link:
        print("The account is active, but Supabase did not return an account setup link.", file=sys.stderr)
        return 1
    print(f"Manager account is active for {EMAIL}.")
    print("Send this one-time account setup/password reset link privately:")
    print(action_link)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
