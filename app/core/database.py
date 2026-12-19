"""KAIZEN database connection."""

from supabase import create_client

from app.core.config import SUPABASE_KEY, SUPABASE_URL


if not SUPABASE_URL or not SUPABASE_KEY:
    raise ValueError("SUPABASE_URL or SUPABASE_KEY missing in .env")


supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
