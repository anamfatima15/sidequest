"""Learning-material links that are built by code, never by the AI, so they cannot be invented."""
from urllib.parse import quote_plus


def search_links(skill, session_title):
    """Search URLs (not specific videos): the app can't verify individual videos, but a search
    link always works."""
    q = quote_plus(f"{skill} {session_title} tutorial".strip()[:150])
    return [("Search YouTube for video tutorials", f"https://www.youtube.com/results?search_query={q}"),
            ("Search the web for written guides", f"https://www.google.com/search?q={q}")]
