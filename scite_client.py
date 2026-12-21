import requests
import streamlit as st

BASE_URL = "https://api.scite.ai"


def _get_headers():
    """Return Bearer auth headers if SCITE_API_KEY is configured in Streamlit secrets."""
    try:
        key = st.secrets.get("SCITE_API_KEY", "").strip()
    except Exception:
        key = ""
    if not key:
        return {}
    return {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _clean_doi(doi: str) -> str:
    """Normalize OpenAlex DOI URLs (e.g., https://doi.org/10.xxxx) to bare DOIs."""
    if not doi:
        return ""
    d = str(doi).strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if d.lower().startswith(prefix):
            d = d[len(prefix):]
    return d.strip().lower()


@st.cache_data(ttl=86400, show_spinner=False)
def get_bulk_paper_tallies(dois_tuple: tuple) -> dict:
    """
    Fetch Smart Citation tallies for up to 500 DOIs in batches via POST /tallies.
    Returns dict mapping lowercase bare DOI -> {total, supporting, contradicting, mentioning, unclassified, citingPublications}.
    """
    cleaned = []
    seen = set()
    for raw in dois_tuple:
        d = _clean_doi(raw)
        if d and d not in seen:
            seen.add(d)
            cleaned.append(d)

    if not cleaned:
        return {}

    results = {}
    headers = _get_headers()
    if not headers:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}

    # Scite bulk endpoint accepts up to 500 DOIs per request
    for i in range(0, len(cleaned), 500):
        batch = cleaned[i : i + 500]
        try:
            resp = requests.post(
                f"{BASE_URL}/tallies",
                headers=headers,
                json={"dois": batch},
                timeout=25,
            )
            if resp.status_code == 200:
                payload = resp.json()
                tallies_map = payload.get("tallies", payload) if isinstance(payload, dict) else {}
                if isinstance(tallies_map, dict):
                    for k, v in tallies_map.items():
                        if isinstance(v, dict):
                            results[k.strip().lower()] = v
        except Exception:
            continue

    return results


def summarize_tallies(dois: list) -> dict:
    """
    Aggregate Smart Citation totals across a list of DOIs (for an institution sample or a researcher's works).
    """
    tallies_map = get_bulk_paper_tallies(tuple(dois))
    matched = 0
    supporting = 0
    contradicting = 0
    mentioning = 0
    total_stmts = 0

    for raw in dois:
        d = _clean_doi(raw)
        t = tallies_map.get(d)
        if t:
            matched += 1
            supporting += int(t.get("supporting", 0) or 0)
            contradicting += int(t.get("contradicting", 0) or 0)
            mentioning += int(t.get("mentioning", 0) or 0)
            total_stmts += int(t.get("total", 0) or 0)

    return {
        "matched_dois": matched,
        "total_stmts": total_stmts,
        "supporting": supporting,
        "contradicting": contradicting,
        "mentioning": mentioning,
        "supporting_pct": round(supporting / total_stmts * 100, 1) if total_stmts > 0 else 0.0,
    }


@st.cache_data(ttl=86400, show_spinner=False)
def get_journal_tallies(issn: str) -> dict:
    """
    Fetch aggregate Smart Citation tallies for a single journal ISSN via GET /journal/{issn}/tallies.
    Requires SCITE_API_KEY in Streamlit secrets.
    """
    clean_issn = str(issn or "").strip()
    if not clean_issn:
        return {}
    headers = _get_headers()
    if not headers:
        return {}

    try:
        resp = requests.get(
            f"{BASE_URL}/journal/{clean_issn}/tallies",
            headers=headers,
            timeout=20,
        )
        if resp.status_code == 200:
            data = resp.json()
            return {
                "title": data.get("title", ""),
                "totalCites": int(data.get("totalCites", 0) or 0),
                "totalSupportingCites": int(data.get("totalSupportingCites", 0) or 0),
                "totalContrastingCites": int(data.get("totalContrastingCites", 0) or 0),
                "totalMentioningCites": int(data.get("totalMentioningCites", 0) or 0),
                "totalUnclassifiedCites": int(data.get("totalUnclassifiedCites", 0) or 0),
            }
    except Exception:
        return {}
    return {}


def format_smart_badge(summary: dict) -> str:
    """Compact one-line Smart Citation string for tables, cards, and Sales Visit Reports."""
    if not summary or summary.get("total_stmts", 0) == 0:
        return "—"
    return (
        f"✅ {summary['supporting']:,} Supporting | "
        f"⚠️ {summary['contradicting']:,} Contrasting | "
        f"💬 {summary['mentioning']:,} Mentioning"
    )
