import os
import re
import html
import time
import math
from datetime import datetime
from urllib.parse import quote_plus
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
import pandas as pd
import plotly.express as px
import streamlit as st

# -----------------------------------------------------------------------------
# PAGE CONFIGURATION & STYLING
# -----------------------------------------------------------------------------
st.set_page_config(
    page_title="Indian Institutional Research Intelligence | OpenAlex",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .main-header {
        font-size: 1.95rem;
        font-weight: 700;
        color: #1E3A8A;
        margin-bottom: 0.15rem;
    }
    .sub-header {
        font-size: 1.0rem;
        color: #475569;
        margin-bottom: 1.0rem;
    }
    div[data-testid="stMetric"] {
        background-color: #F8FAFC;
        border: 1px solid #E2E8F0;
        padding: 12px 16px;
        border-radius: 10px;
    }
    .org-kpi-card {
        background: #F8FAFC;
        border: 1px solid #E2E8F0;
        border-top: 4px solid #1D4ED8;
        border-radius: 10px;
        padding: 14px 16px;
        margin-bottom: 10px;
    }
    .org-kpi-card.focus-card {
        background: #EFF6FF;
        border-color: #BFDBFE;
        border-top: 4px solid #1E3A8A;
    }
    .org-kpi-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 8px;
    }
    .org-kpi-title {
        font-size: 0.95rem;
        font-weight: 700;
        color: #0F172A;
    }
    .org-kpi-rank {
        font-size: 0.75rem;
        font-weight: 700;
        background: #DBEAFE;
        color: #1E40AF;
        padding: 2px 8px;
        border-radius: 999px;
    }
    .org-kpi-grid {
        display: grid;
        grid-template-columns: repeat(4, 1fr);
        gap: 8px;
    }
    .org-kpi-item-lbl {
        font-size: 0.70rem;
        text-transform: uppercase;
        color: #64748B;
        font-weight: 600;
    }
    .org-kpi-item-val {
        font-size: 1.05rem;
        font-weight: 800;
        color: #0F172A;
    }
    .org-kpi-item-sub {
        font-size: 0.72rem;
        color: #475569;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

BASE_URL = "https://api.openalex.org"
CHART_COLORS = px.colors.qualitative.Bold + px.colors.qualitative.Vivid
MAX_SELECTED_INSTITUTES = 10

PLOTLY_CONFIG = {
    "displayModeBar": True,
    "displaylogo": False,
    "responsive": True,
    "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"],
}

CATEGORY_OPTIONS = {
    "All Organizations (Academic + Corporate + Labs)": None,
    "🎓 Academic / Education Only": ["education"],
    "🏢 Corporate / Industry R&D Only": ["company"],
    "🏛️ Government & National Labs": ["government", "facility"],
    "🏥 Healthcare & Hospitals": ["healthcare"],
    "🌐 Nonprofit, Archive & Others": ["nonprofit", "archive", "other"],
}

TYPE_DISPLAY_LABELS = {
    "education": "Academic",
    "company": "Corporate",
    "government": "Government",
    "facility": "Research Facility",
    "healthcare": "Healthcare",
    "nonprofit": "Nonprofit",
    "archive": "Archive",
    "other": "Other",
}

# Mapping OpenAlex 26 Field IDs to Commercial Corporate R&D Sectors
CORPORATE_SECTORS = {
    "All Corporate Sectors": None,
    "💻 IT, Software, AI & Telecom": {"17", "18"},
    "💊 Pharma, Biotech & Life Sciences": {"30", "13", "24"},
    "🏥 Healthcare, Hospitals & Diagnostics": {"27", "36", "29", "35"},
    "⚙️ Engineering, Manufacturing & Automotive": {"22", "25", "31", "26"},
    "🧪 Chemicals, Energy & Petrochemicals": {"16", "15", "21", "23", "19"},
    "🌾 Agri-Business, Food & Consumer Goods": {"11", "34"},
    "💼 Banking, Finance & Management": {"14", "20", "33", "32", "12"},
}

FIELD_ID_TO_CORP_SECTOR = {}
for _sec_label, _fids in CORPORATE_SECTORS.items():
    if _fids:
        for _fid in _fids:
            FIELD_ID_TO_CORP_SECTOR[_fid] = _sec_label

EMAIL_REGEX = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

KM_DIVISION_KEYWORDS = (
    "knowledge management",
    "information resource",
    "library",
    "libraries",
    "information services",
    "scientific information",
    "medical affairs",
    "intellectual property",
    "patent",
    "r&d center",
    "research center",
    "corporate r&d",
)


# -----------------------------------------------------------------------------
# OPENALEX API HELPER FUNCTIONS
# -----------------------------------------------------------------------------
def get_api_key() -> str:
    key = ""
    try:
        key = st.secrets.get("OPENALEX_API_KEY", "")
    except Exception:
        key = os.environ.get("OPENALEX_API_KEY", "")
    return st.session_state.get("user_api_key", key).strip()


def oa_get(endpoint: str, params: dict, api_key_override: str = "") -> dict:
    """Wrapper for OpenAlex REST API with polite retries and optional API key."""
    url = f"{BASE_URL}{endpoint}"
    req_params = dict(params)
    api_key = api_key_override or get_api_key()
    if api_key:
        req_params["api_key"] = api_key
    else:
        req_params.setdefault("mailto", "research-analytics@example.org")

    for attempt in range(3):
        try:
            resp = requests.get(url, params=req_params, timeout=30)
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 429:
                time.sleep(1.0 * (attempt + 1))
                continue
            resp.raise_for_status()
        except requests.RequestException:
            if attempt == 2:
                return {}
            time.sleep(0.6)
    return {}


def classify_corporate_sector(topics_list: list) -> str:
    """Assign primary commercial R&D sector from an organization's top OpenAlex topic fields."""
    if not topics_list:
        return "🌐 Diversified / Other R&D"
    sector_scores = {}
    for idx, t in enumerate(topics_list[:10]):
        field_obj = t.get("field") or {}
        fid = (field_obj.get("id") or "").replace("https://openalex.org/fields/", "").replace("https://openalex.org/", "")
        cnt = int(t.get("count") or (10 - idx))
        sec = FIELD_ID_TO_CORP_SECTOR.get(fid)
        if sec:
            sector_scores[sec] = sector_scores.get(sec, 0) + cnt
    if not sector_scores:
        return "🌐 Diversified / Other R&D"
    return max(sector_scores.items(), key=lambda x: x[1])[0]


@st.cache_data(ttl=21600, show_spinner=False)
def fetch_all_active_indian_institutions(api_key_str: str = "") -> pd.DataFrame:
    """
    Fetch ALL Indian organizations (Academic, Corporate, Government, Healthcare, etc.)
    in OpenAlex with >= 1 research work (filter=country_code:IN,works_count:>0), sorted A -> Z,
    and classify Corporate organizations into primary R&D sectors.
    """
    records = []
    seen_ids = set()

    def _parse_item(item: dict):
        raw_id = item.get("id", "")
        short_id = raw_id.replace("https://openalex.org/", "")
        if not short_id or short_id in seen_ids:
            return
        seen_ids.add(short_id)

        name = (item.get("display_name") or "").strip()
        if not name:
            return
        city = ((item.get("geo") or {}).get("city") or "").strip()
        works_cnt = int(item.get("works_count") or 0)
        cited_cnt = int(item.get("cited_by_count") or 0)
        stats = item.get("summary_stats") or {}
        h_idx = int(stats.get("h_index") or 0)
        cites_2yr = round(float(stats.get("2yr_mean_citedness") or 0.0), 2)
        raw_type = (item.get("type") or "other").strip().lower()
        type_label = TYPE_DISPLAY_LABELS.get(raw_type, raw_type.title())

        corp_sector = (
            classify_corporate_sector(item.get("topics") or [])
            if raw_type == "company"
            else "Non-Corporate"
        )

        base_label = f"{name} — {city}" if city else name
        sector_suffix = f" • {corp_sector.split(' ', 1)[-1]}" if raw_type == "company" else ""
        records.append(
            {
                "id": short_id,
                "name": name,
                "city": city,
                "type_raw": raw_type,
                "type_label": type_label,
                "corp_sector": corp_sector,
                "label": f"{base_label} [{type_label}{sector_suffix}]",
                "works_count": works_cnt,
                "cited_by_count": cited_cnt,
                "h_index": h_idx,
                "cites_2yr": cites_2yr,
            }
        )

    select_cols = "id,display_name,geo,works_count,cited_by_count,summary_stats,type,topics"

    if api_key_str:
        cursor = "*"
        while cursor:
            data = oa_get(
                "/institutions",
                {
                    "filter": "country_code:IN,works_count:>0",
                    "per_page": 200,
                    "cursor": cursor,
                    "select": select_cols,
                },
                api_key_override=api_key_str,
            )
            results = data.get("results", [])
            if not results:
                break
            for item in results:
                _parse_item(item)
            cursor = (data.get("meta") or {}).get("next_cursor")
    else:
        for page_num in range(1, 101):
            data = oa_get(
                "/institutions",
                {
                    "filter": "country_code:IN,works_count:>0",
                    "sort": "works_count:desc",
                    "per_page": 100,
                    "page": page_num,
                    "select": select_cols,
                },
            )
            results = data.get("results", [])
            if not results:
                break
            for item in results:
                _parse_item(item)
            if len(results) < 100:
                break

    df = pd.DataFrame(records)
    if not df.empty:
        df = df.sort_values(by=["name", "city"], key=lambda col: col.str.lower()).reset_index(drop=True)
    return df


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_institution_details(inst_id: str, api_key_str: str = "") -> dict:
    return oa_get(
        f"/institutions/{inst_id}",
        {
            "select": "id,display_name,ror,homepage_url,works_count,cited_by_count,summary_stats,geo,type"
        },
        api_key_override=api_key_str,
    )


def build_works_filter(
    inst_id: str,
    year_range: tuple,
    include_children: bool,
    issn_filter_str: str = "",
    field_id_filter: str = "",
) -> str:
    inst_key = (
        f"authorships.institutions.lineage:{inst_id}"
        if include_children
        else f"authorships.institutions.id:{inst_id}"
    )
    filters = [
        inst_key,
        f"publication_year:{year_range[0]}-{year_range[1]}",
        "is_paratext:false",
    ]
    if issn_filter_str:
        filters.append(f"primary_location.source.issn:{issn_filter_str}")
    if field_id_filter:
        filters.append(f"primary_topic.field.id:{field_id_filter}")
    return ",".join(filters)


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_yearly_output(
    inst_id: str,
    year_range: tuple,
    include_children: bool,
    issn_filter_str: str = "",
    api_key_str: str = "",
    field_id_filter: str = "",
) -> pd.DataFrame:
    f_str = build_works_filter(inst_id, year_range, include_children, issn_filter_str, field_id_filter)
    data = oa_get(
        "/works",
        {
            "filter": f_str,
            "group_by": "publication_year",
            "per_page": 200,
        },
        api_key_override=api_key_str,
    )
    rows = []
    for g in data.get("group_by", []):
        try:
            yr = int(g["key"])
            if year_range[0] <= yr <= year_range[1]:
                rows.append({"Year": yr, "Works": int(g["count"])})
        except (ValueError, TypeError):
            continue
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values("Year")
    return df


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_oa_breakdown(
    inst_id: str,
    year_range: tuple,
    include_children: bool,
    issn_filter_str: str = "",
    api_key_str: str = "",
    field_id_filter: str = "",
) -> dict:
    f_str = build_works_filter(inst_id, year_range, include_children, issn_filter_str, field_id_filter)
    data = oa_get(
        "/works",
        {
            "filter": f_str,
            "group_by": "open_access.is_oa",
        },
        api_key_override=api_key_str,
    )
    counts = {"Open Access": 0, "Closed / Toll Access": 0}
    for g in data.get("group_by", []):
        if str(g.get("key")).lower() in ("true", "1"):
            counts["Open Access"] = int(g["count"])
        else:
            counts["Closed / Toll Access"] = int(g["count"])
    return counts


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_subject_breakdown(
    inst_id: str,
    year_range: tuple,
    include_children: bool,
    level: str = "primary_topic.field.id",
    field_id_filter: str = "",
    issn_filter_str: str = "",
    api_key_str: str = "",
) -> pd.DataFrame:
    f_str = build_works_filter(inst_id, year_range, include_children, issn_filter_str, field_id_filter)
    data = oa_get(
        "/works",
        {
            "filter": f_str,
            "group_by": level,
            "per_page": 200,
        },
        api_key_override=api_key_str,
    )
    rows = []
    for g in data.get("group_by", []):
        if g.get("key") and g.get("key_display_name"):
            rows.append(
                {
                    "Subject_ID": g["key"].replace("https://openalex.org/", ""),
                    "Subject": g["key_display_name"],
                    "Works": int(g["count"]),
                }
            )
    return pd.DataFrame(rows)


# -----------------------------------------------------------------------------
# PUBLISHING VENUES (JOURNALS / BOOK SERIES) & PUBLISHERS HELPERS
# -----------------------------------------------------------------------------
@st.cache_data(ttl=3600, show_spinner=False)
def fetch_source_metadata_batch(source_short_ids: tuple, api_key_str: str = "") -> dict:
    """Enrich top source IDs with ISSN, venue type (journal/conference/book series), and publisher name."""
    if not source_short_ids:
        return {}
    ids_pipe = "|".join(source_short_ids[:50])
    data = oa_get(
        "/sources",
        {
            "filter": f"ids.openalex:{ids_pipe}",
            "per_page": 50,
            "select": "id,display_name,issn_l,issn,type,host_organization_name,is_oa",
        },
        api_key_override=api_key_str,
    )
    meta_map = {}
    for item in data.get("results", []):
        sid = (item.get("id") or "").replace("https://openalex.org/", "")
        if not sid:
            continue
        issns = item.get("issn") or []
        issn_l = item.get("issn_l") or (issns[0] if issns else "")
        meta_map[sid] = {
            "issn_l": issn_l,
            "all_issns": [x.upper() for x in issns],
            "source_type": (item.get("type") or "journal").replace("-", " ").title(),
            "publisher": item.get("host_organization_name") or "Independent / Other",
            "is_oa": bool(item.get("is_oa")),
        }
    return meta_map


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_top_venues_and_publishers(
    inst_id: str,
    year_range: tuple,
    include_children: bool,
    issn_filter_str: str = "",
    field_id_filter: str = "",
    api_key_str: str = "",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Fetch Top 25 Publishing Venues (Journals/Book Series) and Top 15 Publishers for an organization."""
    f_str = build_works_filter(inst_id, year_range, include_children, issn_filter_str, field_id_filter)

    src_data = oa_get(
        "/works",
        {
            "filter": f_str,
            "group_by": "primary_location.source.id",
            "per_page": 30,
        },
        api_key_override=api_key_str,
    )
    pub_data = oa_get(
        "/works",
        {
            "filter": f_str,
            "group_by": "primary_location.source.host_organization",
            "per_page": 20,
        },
        api_key_override=api_key_str,
    )

    raw_sources = []
    for g in src_data.get("group_by", []):
        if g.get("key") and g.get("key_display_name"):
            sid = g["key"].replace("https://openalex.org/", "")
            raw_sources.append(
                {
                    "Source_ID": sid,
                    "Venue": g["key_display_name"],
                    "Works": int(g["count"]),
                }
            )
    raw_sources = raw_sources[:25]
    source_meta = fetch_source_metadata_batch(
        tuple(r["Source_ID"] for r in raw_sources),
        api_key_str=api_key_str,
    )

    venue_rows = []
    for r in raw_sources:
        m = source_meta.get(r["Source_ID"], {})
        venue_rows.append(
            {
                "Source_ID": r["Source_ID"],
                "Journal / Book Series": r["Venue"],
                "ISSN": m.get("issn_l") or "—",
                "All_ISSNs": m.get("all_issns") or [],
                "Venue Type": m.get("source_type") or "Journal",
                "Publisher": m.get("publisher") or "—",
                "Works": r["Works"],
            }
        )

    pub_rows = []
    for g in pub_data.get("group_by", []):
        if g.get("key") and g.get("key_display_name"):
            pub_rows.append(
                {
                    "Publisher": g["key_display_name"],
                    "Works": int(g["count"]),
                }
            )

    return pd.DataFrame(venue_rows), pd.DataFrame(pub_rows[:15])


# -----------------------------------------------------------------------------
# CORPORATE & INSTITUTIONAL DECISION-MAKER & BUDGET INFLUENCER FINDER
# -----------------------------------------------------------------------------
def build_buyer_xray_links(org_name: str, is_corporate: bool = True) -> dict[str, str]:
    """
    Generate one-click Google X-Ray LinkedIn search links targeting the exact content-purchasing
    personas in Indian corporates (or academic libraries for universities/institutes).
    """
    clean_org = org_name.replace('"', "").strip()

    if is_corporate:
        km_query = (
            f'site:linkedin.com/in "{clean_org}" India '
            '("Head of Knowledge Management" OR "Knowledge Management" OR "Corporate Librarian" '
            'OR "Information Resource" OR "Library" OR "Scientific Information")'
        )
        rd_query = (
            f'site:linkedin.com/in "{clean_org}" India '
            '("VP R&D" OR "Vice President R&D" OR "Head of R&D" OR "Director R&D" '
            'OR "Chief Scientific Officer" OR "Head of Research")'
        )
        proc_query = (
            f'site:linkedin.com/in "{clean_org}" India '
            '("Vendor Management" OR "Strategic Sourcing" OR "Content Acquisition" '
            'OR "R&D Procurement" OR "Indirect Procurement" OR "Information Services")'
        )
        return {
            "km_title": "📚 Knowledge Management / Corporate Library Leads",
            "km_url": f"https://www.google.com/search?q={quote_plus(km_query)}",
            "rd_title": "🔬 VP / Director of R&D & Innovation Heads",
            "rd_url": f"https://www.google.com/search?q={quote_plus(rd_query)}",
            "proc_title": "💳 Procurement / Content Licensing & Vendor Leads",
            "proc_url": f"https://www.google.com/search?q={quote_plus(proc_query)}",
        }
    else:
        lib_query = (
            f'site:linkedin.com/in "{clean_org}" India '
            '("University Librarian" OR "Chief Librarian" OR "Head Librarian" '
            'OR "Library and Information" OR "E-Resources")'
        )
        dean_query = (
            f'site:linkedin.com/in "{clean_org}" India '
            '("Dean Research" OR "Dean R&D" OR "Vice Chancellor" OR "Director" OR "Head of Department")'
        )
        proc_query = (
            f'site:linkedin.com/in "{clean_org}" India '
            '("Library Committee" OR "Purchase Officer" OR "Acquisition" OR "Registrar")'
        )
        return {
            "km_title": "📚 Chief / University Librarian & E-Resources Leads",
            "km_url": f"https://www.google.com/search?q={quote_plus(lib_query)}",
            "rd_title": "🎓 Dean of Research / Director / Dept Heads",
            "rd_url": f"https://www.google.com/search?q={quote_plus(dean_query)}",
            "proc_title": "💳 Library Purchase / Acquisition Committee Leads",
            "proc_url": f"https://www.google.com/search?q={quote_plus(proc_query)}",
        }


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_decision_makers_and_influencers(
    inst_id: str,
    org_name: str,
    include_children: bool = False,
    is_corporate: bool = True,
    api_key_str: str = "",
) -> dict:
    """
    Extracts internal R&D budget influencers & knowledge/library signals from OpenAlex:
    1. Top 10 Senior R&D Lab Heads / Budget Influencers (corresponding & last authors enriched with h-index)
    2. Exact internal R&D divisions / departments from raw_affiliation_strings
    3. Any publishing Knowledge Management / Corporate Library / IP / Medical Affairs contacts
    4. Role-targeted one-click LinkedIn X-Ray search links for non-publishing buyers
    """
    inst_filter = (
        f"authorships.institutions.lineage:{inst_id}"
        if include_children
        else f"authorships.institutions.id:{inst_id}"
    )
    works_data = oa_get(
        "/works",
        {
            "filter": f"{inst_filter},is_paratext:false",
            "sort": "publication_year:desc",
            "per_page": 50,
            "select": "id,title,publication_year,authorships",
        },
        api_key_override=api_key_str,
    )

    full_inst_uri = f"https://openalex.org/{inst_id}"
    candidates = {}
    km_contacts = []
    divisions_seen = []

    for work in works_data.get("results", []):
        for auth in work.get("authorships") or []:
            inst_uris = [(i.get("id") or "") for i in (auth.get("institutions") or [])]
            if not include_children and full_inst_uri not in inst_uris:
                continue

            author_obj = auth.get("author") or {}
            a_id = (author_obj.get("id") or "").replace("https://openalex.org/", "")
            a_name = (author_obj.get("display_name") or "").strip()
            pos = auth.get("author_position") or ""
            is_corr = bool(auth.get("is_corresponding"))
            raw_affs = auth.get("raw_affiliation_strings") or []

            raw_joined = " | ".join(raw_affs)
            raw_lower = raw_joined.lower()

            for r_str in raw_affs:
                clean_div = EMAIL_REGEX.sub("", " ".join(r_str.split())).strip(" ,;-")
                if clean_div and len(clean_div) > 10 and clean_div not in divisions_seen:
                    divisions_seen.append(clean_div[:160])

            # Surface Knowledge Management / Library / IP / Medical Affairs leads
            if any(kw in raw_lower for kw in KM_DIVISION_KEYWORDS) and a_name:
                emails = EMAIL_REGEX.findall(raw_joined)
                clean_email = next(
                    (
                        e.rstrip(".,;:)") .lower()
                        for e in emails
                        if not any(s in e.lower() for s in ("editorial", "support@", "permission", "reprint"))
                    ),
                    "—",
                )
                clean_unit = EMAIL_REGEX.sub("", raw_joined).strip(" ,;-")[:130]
                key_sig = f"{a_name}|{clean_unit}"
                if not any(c["key"] == key_sig for c in km_contacts):
                    km_contacts.append(
                        {
                            "key": key_sig,
                            "Contact Name": a_name,
                            "Email": clean_email,
                            "Division / Unit Signal": clean_unit,
                            "OpenAlex Profile": f"https://openalex.org/{a_id}" if a_id else "",
                        }
                    )

            if a_id and a_name and (is_corr or pos == "last"):
                rec = candidates.setdefault(
                    a_id,
                    {
                        "author_id": a_id,
                        "name": a_name,
                        "corr_count": 0,
                        "last_count": 0,
                        "email": "—",
                        "division": "—",
                    },
                )
                if is_corr:
                    rec["corr_count"] += 1
                if pos == "last":
                    rec["last_count"] += 1
                if rec["division"] == "—" and raw_joined:
                    div_txt = EMAIL_REGEX.sub("", raw_joined).strip(" ,;-")
                    if div_txt:
                        rec["division"] = div_txt[:150]
                if rec["email"] == "—":
                    for m in EMAIL_REGEX.findall(raw_joined):
                        cl = m.rstrip(".,;:)")
                        if not any(
                            s in cl.lower()
                            for s in ("editorial", "support@", "permission", "reprint", "elsevier", "springer", "wiley")
                        ):
                            rec["email"] = cl.lower()
                            break

    # Rank top 15 candidates by leadership signal, then enrich with OpenAlex h-index
    prelim = sorted(
        candidates.values(),
        key=lambda x: (x["corr_count"] * 3 + x["last_count"] * 2),
        reverse=True,
    )[:15]

    enriched_influencers = []
    if prelim:
        ids_pipe = "|".join([p["author_id"] for p in prelim])
        auth_data = oa_get(
            "/authors",
            {
                "filter": f"ids.openalex:{ids_pipe}",
                "per_page": 20,
                "select": "id,display_name,works_count,cited_by_count,summary_stats,topics",
            },
            api_key_override=api_key_str,
        )
        auth_meta = {
            (item.get("id") or "").replace("https://openalex.org/", ""): item
            for item in auth_data.get("results", [])
        }

        for p in prelim:
            meta = auth_meta.get(p["author_id"], {})
            stats = meta.get("summary_stats") or {}
            h_idx = int(stats.get("h_index") or 0)
            topics = [t.get("display_name", "") for t in (meta.get("topics") or [])[:2]]
            role_signals = []
            if p["corr_count"] > 0:
                role_signals.append(f"Corresponding ({p['corr_count']}x)")
            if p["last_count"] > 0:
                role_signals.append(f"Senior/Last Author ({p['last_count']}x)")

            enriched_influencers.append(
                {
                    "R&D Lab Head / Budget Influencer": p["name"],
                    "Email (from Papers)": p["email"],
                    "h-index": h_idx,
                    "Leadership Signal": ", ".join(role_signals) if role_signals else "Senior Author",
                    "Internal Department / R&D Division": p["division"],
                    "Focus Area": ", ".join(topics) if topics else "—",
                    "LinkedIn Lookup": f"https://www.google.com/search?q={quote_plus(f'site:linkedin.com/in {p[\"name\"]} {org_name}')}",
                    "OpenAlex Profile": f"https://openalex.org/{p['author_id']}",
                }
            )

        enriched_influencers.sort(key=lambda r: r["h-index"], reverse=True)
        for idx, row in enumerate(enriched_influencers, start=1):
            row["Rank"] = idx

    df_influencers = pd.DataFrame(enriched_influencers)
    if not df_influencers.empty:
        cols = [
            "Rank",
            "R&D Lab Head / Budget Influencer",
            "Email (from Papers)",
            "h-index",
            "Leadership Signal",
            "Internal Department / R&D Division",
            "Focus Area",
            "LinkedIn Lookup",
            "OpenAlex Profile",
        ]
        df_influencers = df_influencers[cols].head(10)

    df_km = pd.DataFrame([{k: v for k, v in c.items() if k != "key"} for c in km_contacts[:8]])

    return {
        "df_influencers": df_influencers,
        "df_km_contacts": df_km,
        "divisions": divisions_seen[:8],
        "xray_links": build_buyer_xray_links(org_name, is_corporate=is_corporate),
    }


# -----------------------------------------------------------------------------
# STRATEGIC R&D FOCUS & SUPPORTING REFERENCES HELPERS (100% OPENALEX)
# -----------------------------------------------------------------------------
@st.cache_data(ttl=1800, show_spinner=False)
def fetch_topic_supporting_works(
    inst_id: str,
    topic_short_id: str,
    recent_range: tuple,
    include_children: bool,
    issn_filter_str: str = "",
    api_key_str: str = "",
) -> list:
    """Fetch top 3 most-cited supporting works for a given organization + niche topic."""
    f_str = build_works_filter(inst_id, recent_range, include_children, issn_filter_str)
    f_str += f",primary_topic.id:{topic_short_id}"
    data = oa_get(
        "/works",
        {
            "filter": f_str,
            "sort": "cited_by_count:desc",
            "per_page": 3,
            "select": "id,doi,title,publication_year,cited_by_count,primary_location",
        },
        api_key_override=api_key_str,
    )
    refs = []
    for w in data.get("results", []):
        title = (w.get("title") or "Untitled Work").strip()
        doi = w.get("doi") or w.get("id") or ""
        yr = w.get("publication_year") or ""
        cites = int(w.get("cited_by_count") or 0)
        src = ((w.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
        refs.append(
            {
                "title": title,
                "url": doi,
                "year": yr,
                "citations": cites,
                "venue": src,
            }
        )
    return refs


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_strategic_rd_intelligence(
    inst_id: str,
    year_range: tuple,
    include_children: bool,
    issn_filter_str: str = "",
    field_id_filter: str = "",
    api_key_str: str = "",
) -> dict:
    """
    Extracts commercial & strategic R&D signals from OpenAlex + supporting anchor references:
    1. Granular Topic Velocity (comparing earlier half vs recent half across 4,516 topics)
    2. Active Grant Funders & Funding Money Trails (group_by=funders.id)
    3. External R&D Co-Authorship Partners (group_by=authorships.institutions.id)
    4. Top 3 Supporting Reference Papers for each of the Top 10 Surging Topics
    """
    start_yr, end_yr = year_range
    span = end_yr - start_yr
    if span >= 3:
        split_yr = start_yr + (span // 2)
        early_range = (start_yr, split_yr)
        recent_range = (split_yr + 1, end_yr)
    else:
        early_range = (max(1950, start_yr - 3), max(1950, start_yr - 1))
        recent_range = (start_yr, end_yr)

    f_full = build_works_filter(inst_id, year_range, include_children, issn_filter_str, field_id_filter)
    f_early = build_works_filter(inst_id, early_range, include_children, issn_filter_str, field_id_filter)
    f_recent = build_works_filter(inst_id, recent_range, include_children, issn_filter_str, field_id_filter)

    def _get_group(filter_s: str, grp_by: str, per_p: int = 100):
        return oa_get(
            "/works",
            {"filter": filter_s, "group_by": grp_by, "per_page": per_p},
            api_key_override=api_key_str,
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        fut_early = pool.submit(_get_group, f_early, "primary_topic.id", 150)
        fut_recent = pool.submit(_get_group, f_recent, "primary_topic.id", 150)
        fut_funders = pool.submit(_get_group, f_full, "funders.id", 30)
        fut_partners = pool.submit(_get_group, f_full, "authorships.institutions.id", 40)

        res_early = fut_early.result()
        res_recent = fut_recent.result()
        res_funders = fut_funders.result()
        res_partners = fut_partners.result()

    early_map = {}
    for g in res_early.get("group_by", []):
        if g.get("key") and g.get("key_display_name"):
            tid = g["key"].replace("https://openalex.org/", "")
            early_map[tid] = (g["key_display_name"], int(g["count"]))

    recent_map = {}
    for g in res_recent.get("group_by", []):
        if g.get("key") and g.get("key_display_name"):
            tid = g["key"].replace("https://openalex.org/", "")
            recent_map[tid] = (g["key_display_name"], int(g["count"]))

    all_tids = set(early_map.keys()) | set(recent_map.keys())
    topic_rows = []
    for tid in all_tids:
        t_name = recent_map.get(tid, early_map.get(tid))[0]
        c_early = early_map.get(tid, (t_name, 0))[1]
        c_recent = recent_map.get(tid, (t_name, 0))[1]
        total_t = c_early + c_recent
        if total_t < 3:
            continue
        if c_early > 0:
            growth_pct = round(((c_recent - c_early) / c_early) * 100, 1)
        else:
            growth_pct = 100.0 if c_recent > 0 else 0.0
        topic_rows.append(
            {
                "Topic_ID": tid,
                "Topic": t_name,
                f"Earlier ({early_range[0]}–{early_range[1]})": c_early,
                f"Recent ({recent_range[0]}–{recent_range[1]})": c_recent,
                "Total Works": total_t,
                "Momentum (%)": growth_pct,
                "Net Gain": c_recent - c_early,
            }
        )

    df_topics = pd.DataFrame(topic_rows)
    topic_refs_map = {}
    if not df_topics.empty:
        df_topics = df_topics.sort_values(by=["Net Gain", "Total Works"], ascending=[False, False]).reset_index(drop=True)
        top10_tids = df_topics.head(10)["Topic_ID"].tolist()
        with ThreadPoolExecutor(max_workers=10) as pool:
            futs = {
                pool.submit(
                    fetch_topic_supporting_works,
                    inst_id,
                    tid,
                    recent_range,
                    include_children,
                    issn_filter_str,
                    api_key_str,
                ): tid
                for tid in top10_tids
            }
            for fut in as_completed(futs):
                tid = futs[fut]
                try:
                    topic_refs_map[tid] = fut.result()
                except Exception:
                    topic_refs_map[tid] = []

    funder_rows = []
    for g in res_funders.get("group_by", []):
        if g.get("key") and g.get("key_display_name"):
            funder_rows.append(
                {
                    "Funding Agency / Sponsor": g["key_display_name"],
                    "Funded Publications": int(g["count"]),
                }
            )

    partner_rows = []
    for g in res_partners.get("group_by", []):
        if g.get("key") and g.get("key_display_name"):
            pid = g["key"].replace("https://openalex.org/", "")
            if pid == inst_id:
                continue
            partner_rows.append(
                {
                    "Partner_ID": pid,
                    "Collaborating Organization": g["key_display_name"],
                    "Joint Publications": int(g["count"]),
                }
            )

    return {
        "early_range": early_range,
        "recent_range": recent_range,
        "df_topics": df_topics,
        "topic_refs_map": topic_refs_map,
        "df_funders": pd.DataFrame(funder_rows[:20]),
        "df_partners": pd.DataFrame(partner_rows[:20]),
    }


@st.cache_data(ttl=3600, show_spinner=False)
def extract_author_email_from_works(author_short_id: str, api_key_str: str = "") -> str:
    """
    Scan an author's most recent works in OpenAlex to extract any corresponding-author
    email address deposited inside their raw_affiliation_strings.
    """
    data = oa_get(
        "/works",
        {
            "filter": f"authorships.author.id:{author_short_id}",
            "sort": "publication_year:desc",
            "per_page": 15,
            "select": "authorships",
        },
        api_key_override=api_key_str,
    )
    full_author_uri = f"https://openalex.org/{author_short_id}"
    for work in data.get("results", []):
        for authorship in work.get("authorships") or []:
            author_obj = authorship.get("author") or {}
            if author_obj.get("id") == full_author_uri:
                for raw_aff in authorship.get("raw_affiliation_strings") or []:
                    matches = EMAIL_REGEX.findall(raw_aff)
                    for email in matches:
                        cleaned = email.rstrip(".,;:)")
                        if not any(
                            skip in cleaned.lower()
                            for skip in ("editorial", "support@", "permission", "reprint", "elsevier", "springer", "wiley")
                        ):
                            return cleaned.lower()
    return "—"


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_top_authors(
    inst_id: str,
    inst_display_name: str,
    sort_metric: str = "summary_stats.h_index:desc",
    topic_field_id: str = "",
    limit: int = 100,
    extract_emails: bool = True,
    api_key_str: str = "",
) -> pd.DataFrame:
    filters = [f"last_known_institutions.id:{inst_id}"]
    if topic_field_id:
        filters.append(f"topics.field.id:{topic_field_id}")

    authors_raw = []
    seen_author_ids = set()
    page_size = min(200, limit)
    total_pages = math.ceil(limit / page_size)

    for page_num in range(1, total_pages + 1):
        data = oa_get(
            "/authors",
            {
                "filter": ",".join(filters),
                "sort": sort_metric,
                "per_page": page_size,
                "page": page_num,
                "select": "id,display_name,orcid,works_count,cited_by_count,summary_stats,topics",
            },
            api_key_override=api_key_str,
        )
        results = data.get("results", [])
        if not results:
            break
        for a in results:
            aid = a.get("id", "")
            if aid and aid not in seen_author_ids:
                seen_author_ids.add(aid)
                authors_raw.append(a)
                if len(authors_raw) >= limit:
                    break
        if len(authors_raw) >= limit or len(results) < page_size:
            break

    if not authors_raw:
        return pd.DataFrame()

    email_lookup = {}
    if extract_emails:
        author_ids = [
            a.get("id", "").replace("https://openalex.org/", "")
            for a in authors_raw
            if a.get("id")
        ]
        with ThreadPoolExecutor(max_workers=12) as pool:
            future_to_id = {
                pool.submit(extract_author_email_from_works, aid, api_key_str): aid
                for aid in author_ids
            }
            for fut in as_completed(future_to_id):
                aid = future_to_id[fut]
                try:
                    email_lookup[aid] = fut.result()
                except Exception:
                    email_lookup[aid] = "—"

    rows = []
    for idx, author in enumerate(authors_raw, start=1):
        stats = author.get("summary_stats") or {}
        topics = [t.get("display_name", "") for t in (author.get("topics") or [])[:3]]
        oa_url = author.get("id", "")
        short_aid = oa_url.replace("https://openalex.org/", "")
        author_name = author.get("display_name", "Unknown")
        orcid_url = author.get("orcid") or ""
        extracted_email = email_lookup.get(short_aid, "—") if extract_emails else "Not scanned"
        faculty_search_url = f"https://www.google.com/search?q={quote_plus(f'{author_name} {inst_display_name} email')}"

        rows.append(
            {
                "Rank": idx,
                "Author Name": author_name,
                "Email (from Publications)": extracted_email,
                "h-index": int(stats.get("h_index") or 0),
                "i10-index": int(stats.get("i10_index") or 0),
                "Total Works": int(author.get("works_count") or 0),
                "Total Citations": int(author.get("cited_by_count") or 0),
                "2-Yr Mean Citedness": round(float(stats.get("2yr_mean_citedness") or 0.0), 2),
                "Top Research Topics": ", ".join(topics) if topics else "—",
                "ORCID": orcid_url if orcid_url else "",
                "Faculty Lookup": faculty_search_url,
                "OpenAlex Profile": oa_url,
            }
        )
    return pd.DataFrame(rows)


def parse_uploaded_issns_set(uploaded_file) -> set:
    if uploaded_file is None:
        return set()
    raw_text = uploaded_file.getvalue().decode("utf-8", errors="ignore")
    found = re.findall(r"\b\d{4}-\d{3}[\dXx]\b", raw_text)
    return {x.upper() for x in found}


def parse_uploaded_issns(uploaded_file) -> str:
    if uploaded_file is None:
        return ""
    raw_text = uploaded_file.getvalue().decode("utf-8", errors="ignore")
    found = re.findall(r"\b\d{4}-\d{3}[\dXx]\b", raw_text)
    unique_issns = list(dict.fromkeys([x.upper() for x in found]))[:50]
    return "|".join(unique_issns)


def compact_axis_name(name: str, max_len: int = 24) -> str:
    """Shorten long organization names for dense x-axes while keeping full names in hover/tables."""
    replacements = [
        ("Indian Institute of Technology ", "IIT "),
        ("National Institute of Technology ", "NIT "),
        ("Indian Institute of Information Technology ", "IIIT "),
        ("Indian Institute of Science Education and Research ", "IISER "),
        ("All India Institute of Medical Sciences ", "AIIMS "),
        ("Indian Institute of Science", "IISc"),
        ("Tata Consultancy Services", "TCS"),
        ("University of ", "Univ. of "),
        ("University", "Univ."),
        ("Institute of ", "Inst. of "),
        ("Technology", "Tech."),
        ("Laboratories", "Labs"),
        ("Limited", "Ltd."),
    ]
    short = name
    for old, new in replacements:
        short = short.replace(old, new)
    return short if len(short) <= max_len else short[: max_len - 1].rstrip() + "…"


# -----------------------------------------------------------------------------
# REPORT 1: COMPREHENSIVE EXECUTIVE SALES VISIT BRIEFING (WITH VENUES & PUBLISHERS)
# -----------------------------------------------------------------------------
def build_executive_visit_report_html(
    selected_names: list,
    target_org: str,
    df_summary: pd.DataFrame,
    df_all_years: pd.DataFrame,
    df_oa: pd.DataFrame,
    df_fields_all: pd.DataFrame,
    df_subfields_all: pd.DataFrame,
    df_venues_target: pd.DataFrame,
    df_publishers_all: pd.DataFrame,
    catalog_issn_set: set,
    drilldown_field_name: str,
    year_range: tuple,
    total_group_works: int,
    active_filters_summary: list,
    prepared_by: str = "Institutional Outreach & Research Intelligence Team",
    visit_purpose: str = "Executive Research Benchmarking & Institutional Engagement Briefing",
) -> str:
    esc = html.escape
    today_str = datetime.now().strftime("%d %B %Y")
    num_orgs = len(selected_names)

    ranked_summary = df_summary.reset_index(drop=True)
    leader_row = ranked_summary.iloc[0]
    leader_name = str(leader_row["Organization"])
    leader_works = int(leader_row["Period Works"])
    leader_share = round((leader_works / total_group_works * 100), 1) if total_group_works > 0 else 0.0

    highest_oa_row = ranked_summary.sort_values("OA Share (%)", ascending=False).iloc[0]
    highest_h_row = ranked_summary.sort_values("h-index", ascending=False).iloc[0]

    if num_orgs == 1:
        hero_title = esc(selected_names[0])
        hero_badges_html = f'<span class="org-pill focus-org">{esc(selected_names[0])} ({esc(str(leader_row["Category"]))})</span>'
    else:
        hero_title = f"Comparative Research Intelligence Briefing ({num_orgs} Organizations)"
        pills = []
        for idx, r in ranked_summary.iterrows():
            org_n = str(r["Organization"])
            is_focus = org_n == target_org
            cls = "org-pill focus-org" if is_focus else "org-pill"
            pills.append(f'<span class="{cls}">#{idx+1} {esc(org_n)}</span>')
        hero_badges_html = "".join(pills)

    filter_badges_html = "".join(
        [f'<span class="filter-pill">{esc(f_item)}</span>' for f_item in active_filters_summary]
    )

    all_org_cards_html = ""
    for idx, r in ranked_summary.iterrows():
        org_n = str(r["Organization"])
        w_cnt = int(r["Period Works"])
        all_w = int(r["All-Time Works"])
        oa_cnt = int(r["Open Access Works"])
        oa_pct = float(r["OA Share (%)"])
        h_idx = int(r["h-index"])
        cites_2yr = float(r["2-Yr Mean Citedness"])
        share_p = round((w_cnt / total_group_works * 100), 1) if total_group_works > 0 else 0.0
        is_focus = (org_n == target_org) and (num_orgs > 1)
        card_cls = "kpi-org-box focus-box" if is_focus else "kpi-org-box"
        focus_badge = '<span class="focus-tag">PRIMARY FOCUS</span>' if is_focus else ""

        all_org_cards_html += f"""
        <div class="{card_cls}">
          <div class="kpi-org-head">
            <div class="kpi-org-name">#{idx+1} {esc(org_n)} {focus_badge}</div>
            <div class="kpi-org-cat">{esc(str(r['Category']))}</div>
          </div>
          <div class="kpi-4-mini">
            <div class="mini-stat" style="border-top:3px solid #1D4ED8;">
              <div class="mini-lbl">FILTERED OUTPUT</div>
              <div class="mini-val">{w_cnt:,}</div>
              <div class="mini-sub">All-time: {all_w:,}</div>
            </div>
            <div class="mini-stat" style="border-top:3px solid #0D9488;">
              <div class="mini-lbl">COHORT SHARE</div>
              <div class="mini-val">{share_p}%</div>
              <div class="mini-sub">Rank #{idx+1} of {num_orgs}</div>
            </div>
            <div class="mini-stat" style="border-top:3px solid #16A34A;">
              <div class="mini-lbl">OPEN ACCESS</div>
              <div class="mini-val">{oa_pct}%</div>
              <div class="mini-sub">{oa_cnt:,} OA works</div>
            </div>
            <div class="mini-stat" style="border-top:3px solid #D97706;">
              <div class="mini-lbl">H-INDEX / IMPACT</div>
              <div class="mini-val">{h_idx}</div>
              <div class="mini-sub">{cites_2yr} cites/paper</div>
            </div>
          </div>
        </div>
        """

    top_domain_insight = "Multi-disciplinary research output spanning core science, engineering, and applied domains."
    if not df_fields_all.empty and total_group_works > 0:
        cohort_fields = df_fields_all.groupby("Subject")["Works"].sum().sort_values(ascending=False)
        top_f_name = str(cohort_fields.index[0])
        top_f_cnt = int(cohort_fields.iloc[0])
        top_f_share = round((top_f_cnt / total_group_works) * 100, 1)
        sec_txt = ""
        if len(cohort_fields) > 1:
            sec_txt = f", followed by <strong>{esc(str(cohort_fields.index[1]))}</strong> ({int(cohort_fields.iloc[1]):,} works)"
        top_domain_insight = (
            f"Across the selected cohort, <strong>{esc(top_f_name)}</strong> is the largest research domain "
            f"({top_f_cnt:,} publications, <strong>{top_f_share}%</strong> of combined output){sec_txt}."
        )

    if num_orgs > 1:
        peer_insight = (
            f"The {num_orgs} selected organizations produced <strong>{total_group_works:,}</strong> filtered works "
            f"during {year_range[0]}–{year_range[1]}, led by <strong>{esc(leader_name)}</strong> "
            f"({leader_works:,} works; <strong>{leader_share}%</strong> cohort share)."
        )
        impact_insight = (
            f"<strong>{esc(str(highest_h_row['Organization']))}</strong> leads institutional citation depth with an "
            f"<em>h</em>-index of <strong>{int(highest_h_row['h-index'])}</strong>, while "
            f"<strong>{esc(str(highest_oa_row['Organization']))}</strong> achieves the highest Open Access adoption "
            f"at <strong>{highest_oa_row['OA Share (%)']}%</strong>."
        )
    else:
        peer_insight = (
            f"<strong>{esc(leader_name)}</strong> generated <strong>{leader_works:,}</strong> indexed publications "
            f"during {year_range[0]}–{year_range[1]} (all-time total: {int(leader_row['All-Time Works']):,} works)."
        )
        impact_insight = (
            f"Institutional <em>h</em>-index stands at <strong>{int(leader_row['h-index'])}</strong> with "
            f"<strong>{leader_row['2-Yr Mean Citedness']}</strong> citations per paper (2-yr mean) and "
            f"<strong>{leader_row['OA Share (%)']}%</strong> Open Access share."
        )

    # Embedded Plotly Charts
    fig_pie = px.pie(
        ranked_summary,
        names="ShortName",
        values="Period Works",
        hole=0.42,
        color_discrete_sequence=CHART_COLORS,
    )
    fig_pie.update_traces(
        textposition="inside",
        textinfo="percent",
        insidetextorientation="horizontal",
    )
    fig_pie.update_layout(
        uniformtext_minsize=9,
        uniformtext_mode="hide",
        showlegend=True,
        legend=dict(orientation="v", yanchor="middle", y=0.5, xanchor="left", x=1.02, font=dict(size=10)),
        margin=dict(t=15, b=15, l=10, r=10),
        height=310,
        paper_bgcolor="white",
    )
    pie_json = fig_pie.to_json()

    if not df_all_years.empty:
        num_years = year_range[1] - year_range[0] + 1
        fig_line = px.line(
            df_all_years,
            x="Year",
            y="Works",
            color="ShortName",
            markers=num_years <= 25,
            color_discrete_sequence=CHART_COLORS,
        )
        fig_line.update_traces(line=dict(width=2.4), marker=dict(size=5))
        fig_line.update_layout(
            xaxis=dict(dtick=1 if num_years <= 15 else (2 if num_years <= 35 else 5), title=""),
            yaxis_title="Publications",
            legend=dict(title="", orientation="h", yanchor="top", y=-0.22, xanchor="center", x=0.5, font=dict(size=9.5)),
            margin=dict(t=15, b=75, l=45, r=15),
            height=310,
            paper_bgcolor="white",
            plot_bgcolor="#F8FAFC",
        )
    else:
        fig_line = px.line(title="No yearly data available")
    line_json = fig_line.to_json()

    df_oa_melt = df_oa.melt(
        id_vars=["ShortName"],
        value_vars=["Open Access", "Closed / Toll Access"],
        var_name="Access Model",
        value_name="Publications",
    )
    fig_oa = px.bar(
        df_oa_melt,
        x="ShortName",
        y="Publications",
        color="Access Model",
        barmode="stack",
        color_discrete_map={"Open Access": "#10B981", "Closed / Toll Access": "#64748B"},
    )
    fig_oa.update_layout(
        xaxis_title="",
        xaxis_tickangle=-25,
        yaxis_title="Publications",
        legend=dict(title="", orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1, font=dict(size=10)),
        margin=dict(t=35, b=55, l=45, r=10),
        height=320,
        paper_bgcolor="white",
        plot_bgcolor="#F8FAFC",
    )
    oa_json = fig_oa.to_json()

    if not df_fields_all.empty:
        top10_subjects = (
            df_fields_all.groupby("Subject")["Works"]
            .sum()
            .sort_values(ascending=False)
            .head(10)
            .index.tolist()
        )
        df_sub_chart = df_fields_all[df_fields_all["Subject"].isin(top10_subjects)]
        fig_subj = px.bar(
            df_sub_chart,
            x="Works",
            y="Subject",
            color="ShortName",
            orientation="h",
            barmode="group" if num_orgs <= 4 else "stack",
            color_discrete_sequence=CHART_COLORS,
        )
        fig_subj.update_layout(
            yaxis=dict(autorange="reversed", title="", tickfont=dict(size=10.5), automargin=True),
            xaxis=dict(title=dict(text="Publications", standoff=10)),
            legend=dict(title="", orientation="h", yanchor="top", y=-0.28, xanchor="center", x=0.5, font=dict(size=9.5)),
            margin=dict(t=15, b=95, l=210, r=15),
            height=390,
            paper_bgcolor="white",
            plot_bgcolor="#F8FAFC",
        )
    else:
        fig_subj = px.bar(title="No subject data available")
    subj_json = fig_subj.to_json()

    if not df_subfields_all.empty:
        top10_sf = (
            df_subfields_all.groupby("Subject")["Works"]
            .sum()
            .sort_values(ascending=False)
            .head(10)
            .index.tolist()
        )
        df_sf_chart = df_subfields_all[df_subfields_all["Subject"].isin(top10_sf)]
        fig_sf = px.bar(
            df_sf_chart,
            x="Works",
            y="Subject",
            color="ShortName",
            orientation="h",
            barmode="group" if num_orgs <= 4 else "stack",
            color_discrete_sequence=CHART_COLORS,
        )
        fig_sf.update_layout(
            yaxis=dict(autorange="reversed", title="", tickfont=dict(size=10.5), automargin=True),
            xaxis=dict(title=dict(text="Publications", standoff=10)),
            legend=dict(title="", orientation="h", yanchor="top", y=-0.25, xanchor="center", x=0.5, font=dict(size=9.5)),
            margin=dict(t=15, b=95, l=240, r=20),
            height=410,
            paper_bgcolor="white",
            plot_bgcolor="#F8FAFC",
        )
    else:
        fig_sf = px.bar(title="No subfield data available")
    sf_json = fig_sf.to_json()

    if not df_publishers_all.empty:
        top10_pubs = (
            df_publishers_all.groupby("Publisher")["Works"]
            .sum()
            .sort_values(ascending=False)
            .head(10)
            .index.tolist()
        )
        df_pub_chart = df_publishers_all[df_publishers_all["Publisher"].isin(top10_pubs)]
        fig_pub = px.bar(
            df_pub_chart,
            x="Works",
            y="Publisher",
            color="ShortName",
            orientation="h",
            barmode="group" if num_orgs <= 4 else "stack",
            color_discrete_sequence=CHART_COLORS,
        )
        fig_pub.update_layout(
            yaxis=dict(autorange="reversed", title="", tickfont=dict(size=10.5), automargin=True),
            xaxis=dict(title=dict(text="Publications", standoff=10)),
            legend=dict(title="", orientation="h", yanchor="top", y=-0.25, xanchor="center", x=0.5, font=dict(size=9.5)),
            margin=dict(t=15, b=95, l=220, r=20),
            height=400,
            paper_bgcolor="white",
            plot_bgcolor="#F8FAFC",
        )
    else:
        fig_pub = px.bar(title="No publisher data available")
    pub_json = fig_pub.to_json()

    scorecard_rows_html = ""
    for idx, r in ranked_summary.iterrows():
        org_n = str(r["Organization"])
        w_cnt = int(r["Period Works"])
        share_p = round((w_cnt / total_group_works * 100), 1) if total_group_works > 0 else 0.0
        scorecard_rows_html += f"""
        <tr>
            <td>{idx+1}</td>
            <td><strong>{esc(org_n)}</strong></td>
            <td>{esc(str(r['Category']))}</td>
            <td style="text-align:right;">{w_cnt:,}</td>
            <td style="text-align:right;">{share_p}%</td>
            <td style="text-align:right;">{r['OA Share (%)']}%</td>
            <td style="text-align:center;">{int(r['h-index'])}</td>
            <td style="text-align:right;">{r['2-Yr Mean Citedness']}</td>
        </tr>
        """

    ordered_short_cols = [str(r["ShortName"]) for _, r in ranked_summary.iterrows()]
    subject_matrix_header_html = "".join(
        [f'<th style="text-align:right;">{esc(sc)}</th>' for sc in ordered_short_cols]
    )
    subject_matrix_rows_html = ""
    if not df_fields_all.empty:
        piv_subj = (
            df_fields_all.pivot_table(
                index="Subject", columns="ShortName", values="Works", fill_value=0, aggfunc="sum"
            )
            .reset_index()
        )
        for sc in ordered_short_cols:
            if sc not in piv_subj.columns:
                piv_subj[sc] = 0
        piv_subj["Cohort Total"] = piv_subj[ordered_short_cols].sum(axis=1)
        piv_subj = piv_subj.sort_values("Cohort Total", ascending=False).reset_index(drop=True)

        for idx, srow in piv_subj.iterrows():
            tot_s = int(srow["Cohort Total"])
            share_tot = round((tot_s / total_group_works * 100), 1) if total_group_works > 0 else 0.0
            cells_html = "".join(
                [f'<td style="text-align:right;">{int(srow[sc]):,}</td>' for sc in ordered_short_cols]
            )
            subject_matrix_rows_html += f"""
            <tr>
                <td>{idx+1}</td>
                <td><strong>{esc(str(srow['Subject']))}</strong></td>
                {cells_html}
                <td style="text-align:right;font-weight:700;">{tot_s:,}</td>
                <td style="text-align:right;">{share_tot}%</td>
            </tr>
            """
    else:
        colspan_cnt = len(ordered_short_cols) + 4
        subject_matrix_rows_html = f'<tr><td colspan="{colspan_cnt}" style="text-align:center;color:#64748B;">No subject breakdown available for active filters.</td></tr>'

    subfield_matrix_rows_html = ""
    if not df_subfields_all.empty:
        piv_sf = (
            df_subfields_all.pivot_table(
                index="Subject", columns="ShortName", values="Works", fill_value=0, aggfunc="sum"
            )
            .reset_index()
        )
        for sc in ordered_short_cols:
            if sc not in piv_sf.columns:
                piv_sf[sc] = 0
        piv_sf["Subfield Total"] = piv_sf[ordered_short_cols].sum(axis=1)
        piv_sf = piv_sf.sort_values("Subfield Total", ascending=False).head(12).reset_index(drop=True)
        sf_grand = max(int(piv_sf["Subfield Total"].sum()), 1)

        for idx, sfrow in piv_sf.iterrows():
            tot_sf = int(sfrow["Subfield Total"])
            share_sf = round((tot_sf / sf_grand * 100), 1)
            cells_html = "".join(
                [f'<td style="text-align:right;">{int(sfrow[sc]):,}</td>' for sc in ordered_short_cols]
            )
            subfield_matrix_rows_html += f"""
            <tr>
                <td>{idx+1}</td>
                <td><strong>{esc(str(sfrow['Subject']))}</strong></td>
                {cells_html}
                <td style="text-align:right;font-weight:700;">{tot_sf:,}</td>
                <td style="text-align:right;">{share_sf}%</td>
            </tr>
            """
    else:
        colspan_cnt = len(ordered_short_cols) + 4
        subfield_matrix_rows_html = f'<tr><td colspan="{colspan_cnt}" style="text-align:center;color:#64748B;">No subfield breakdown available.</td></tr>'

    venue_rows_html = ""
    matched_venues = 0
    if not df_venues_target.empty:
        for idx, vr in df_venues_target.head(20).iterrows():
            v_issns = set(vr.get("All_ISSNs") or [])
            if vr.get("ISSN") and vr["ISSN"] != "—":
                v_issns.add(str(vr["ISSN"]).upper())
            is_cat_match = bool(catalog_issn_set and (v_issns & catalog_issn_set))
            if is_cat_match:
                matched_venues += 1
            tr_bg = 'style="background:#ECFDF5;"' if is_cat_match else ""
            fit_badge = (
                '<span style="background:#16A34A;color:#fff;padding:2px 6px;border-radius:4px;font-size:10px;font-weight:700;">CATALOG MATCH</span>'
                if is_cat_match
                else ("—" if not catalog_issn_set else "Prospect")
            )
            venue_rows_html += f"""
            <tr {tr_bg}>
                <td>{idx+1}</td>
                <td><strong>{esc(str(vr['Journal / Book Series']))}</strong></td>
                <td>{esc(str(vr['ISSN']))}</td>
                <td>{esc(str(vr['Venue Type']))}</td>
                <td>{esc(str(vr['Publisher']))}</td>
                <td style="text-align:right;font-weight:700;">{int(vr['Works']):,}</td>
                <td style="text-align:center;">{fit_badge}</td>
            </tr>
            """
    else:
        venue_rows_html = '<tr><td colspan="7" style="text-align:center;color:#64748B;">No venue metadata available.</td></tr>'

    catalog_summary_banner = ""
    if catalog_issn_set and not df_venues_target.empty:
        top_n_cnt = min(len(df_venues_target), 20)
        catalog_summary_banner = (
            f'<div style="background:#ECFDF5;border:1px solid #A7F3D0;border-left:4px solid #16A34A;'
            f'padding:10px 14px;border-radius:6px;margin-bottom:12px;font-size:12.5px;color:#065F46;">'
            f'<strong>Catalog Fit Highlight:</strong> <strong>{matched_venues} of the Top {top_n_cnt}</strong> '
            f'publishing venues at <strong>{esc(target_org)}</strong> directly match your uploaded product/journal catalog ISSNs.'
            f'</div>'
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>Executive Research Intelligence Briefing</title>
<script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
<style>
  @page {{ size: A4; margin: 12mm; }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    color: #1E293B;
    background: #F1F5F9;
    margin: 0;
    padding: 18px;
    line-height: 1.42;
  }}
  .print-toolbar {{
    max-width: 1080px;
    margin: 0 auto 14px auto;
    background: #0F172A;
    color: #F8FAFC;
    padding: 12px 20px;
    border-radius: 10px;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }}
  .print-btn {{
    background: #2563EB;
    color: #FFFFFF;
    border: none;
    padding: 9px 18px;
    border-radius: 7px;
    font-weight: 600;
    font-size: 14px;
    cursor: pointer;
  }}
  .print-btn:hover {{ background: #1D4ED8; }}
  .sheet {{
    max-width: 1080px;
    margin: 0 auto;
    background: #FFFFFF;
    border-radius: 12px;
    box-shadow: 0 4px 20px rgba(15, 23, 42, 0.08);
    overflow: hidden;
  }}
  .hero {{
    background: linear-gradient(135deg, #1E3A8A 0%, #1D4ED8 65%, #0284C7 100%);
    color: #FFFFFF;
    padding: 24px 32px;
  }}
  .hero h1 {{
    margin: 0 0 6px 0;
    font-size: 24px;
    font-weight: 700;
    letter-spacing: -0.3px;
  }}
  .hero-sub {{
    margin: 0 0 12px 0;
    font-size: 13.5px;
    color: #DBEAFE;
  }}
  .org-pills {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-bottom: 10px;
  }}
  .org-pill {{
    background: rgba(255,255,255,0.16);
    border: 1px solid rgba(255,255,255,0.28);
    color: #FFFFFF;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 11.5px;
    font-weight: 500;
  }}
  .org-pill.focus-org {{
    background: #FACC15;
    color: #0F172A;
    border-color: #FACC15;
    font-weight: 700;
  }}
  .filter-bar {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-bottom: 12px;
  }}
  .filter-pill {{
    background: rgba(15, 23, 42, 0.35);
    border: 1px solid rgba(255, 255, 255, 0.2);
    color: #E0F2FE;
    padding: 2px 9px;
    border-radius: 5px;
    font-size: 11px;
  }}
  .hero-meta {{
    padding-top: 10px;
    border-top: 1px solid rgba(255,255,255,0.22);
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    color: #E0F2FE;
  }}
  .content {{ padding: 24px 32px; }}
  .all-orgs-grid {{
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 14px;
    margin-bottom: 22px;
  }}
  .kpi-org-box {{
    background: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 10px;
    padding: 12px 14px;
    break-inside: avoid;
  }}
  .kpi-org-box.focus-box {{
    background: #F8FAFC;
    border-color: #93C5FD;
  }}
  .kpi-org-head {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 10px;
    padding-bottom: 6px;
    border-bottom: 1px solid #E2E8F0;
  }}
  .kpi-org-name {{
    font-size: 13px;
    font-weight: 700;
    color: #0F172A;
  }}
  .kpi-org-cat {{
    font-size: 10.5px;
    font-weight: 600;
    color: #475569;
    background: #E2E8F0;
    padding: 2px 7px;
    border-radius: 5px;
  }}
  .focus-tag {{
    background: #DBEAFE;
    color: #1E40AF;
    font-size: 9.5px;
    font-weight: 700;
    padding: 1px 6px;
    border-radius: 4px;
    margin-left: 4px;
  }}
  .kpi-4-mini {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 8px;
  }}
  .mini-stat {{
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 6px;
    padding: 7px 8px;
  }}
  .mini-lbl {{
    font-size: 9px;
    font-weight: 700;
    color: #64748B;
    text-transform: uppercase;
  }}
  .mini-val {{
    font-size: 16px;
    font-weight: 800;
    color: #0F172A;
    margin: 2px 0;
  }}
  .mini-sub {{
    font-size: 10px;
    color: #475569;
  }}
  .talking-box {{
    background: #F0FDF4;
    border: 1px solid #BBF7D0;
    border-left: 5px solid #16A34A;
    border-radius: 8px;
    padding: 14px 18px;
    margin-bottom: 22px;
  }}
  .talking-box h3 {{
    margin: 0 0 8px 0;
    font-size: 14.5px;
    color: #14532D;
  }}
  .talking-box ul {{
    margin: 0;
    padding-left: 18px;
    font-size: 13px;
    color: #1E293B;
  }}
  .talking-box li {{ margin-bottom: 5px; }}
  .chart-grid {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 18px;
    margin-bottom: 22px;
  }}
  .chart-card {{
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    padding: 12px 14px;
    background: #FFFFFF;
  }}
  .chart-card h3 {{
    margin: 0 0 6px 0;
    font-size: 13.5px;
    color: #1E3A8A;
    border-bottom: 1px solid #E2E8F0;
    padding-bottom: 6px;
  }}
  h2.sec-head {{
    font-size: 15.5px;
    color: #1E3A8A;
    margin: 22px 0 10px 0;
    border-bottom: 2px solid #E2E8F0;
    padding-bottom: 5px;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 11px;
    margin-bottom: 18px;
  }}
  th {{
    background: #1E3A8A;
    color: #FFFFFF;
    text-align: left;
    padding: 7px 8px;
    font-weight: 600;
  }}
  td {{
    padding: 6px 8px;
    border-bottom: 1px solid #E2E8F0;
    vertical-align: top;
  }}
  tr:nth-child(even) {{ background: #F8FAFC; }}
  .footer-note {{
    font-size: 11px;
    color: #64748B;
    border-top: 1px solid #E2E8F0;
    padding-top: 10px;
    margin-top: 12px;
    display: flex;
    justify-content: space-between;
  }}
  @media print {{
    body {{ background: #FFFFFF; padding: 0; }}
    .print-toolbar {{ display: none !important; }}
    .sheet {{ box-shadow: none; border-radius: 0; max-width: 100%; }}
    .chart-grid {{ grid-template-columns: 1fr !important; }}
    .chart-card {{ break-inside: avoid; }}
    .page-break {{ page-break-before: always; }}
  }}
</style>
</head>
<body>
  <div class="print-toolbar">
    <span><strong>Executive Research Intelligence Briefing</strong> — Charts, subject bifurcation, publisher mix & print-ready PDF</span>
    <button class="print-btn" onclick="window.print()">🖨️ Print / Save as PDF</button>
  </div>

  <div class="sheet">
    <div class="hero">
      <h1>{hero_title}</h1>
      <p class="hero-sub">{esc(visit_purpose)} • Evaluation Window: <strong>{year_range[0]}–{year_range[1]}</strong> • Combined Output: <strong>{total_group_works:,}</strong> works</p>
      <div class="org-pills">{hero_badges_html}</div>
      <div class="filter-bar">{filter_badges_html}</div>
      <div class="hero-meta">
        <span>Prepared by: <strong>{esc(prepared_by)}</strong></span>
        <span>Date: <strong>{today_str}</strong> • Source: OpenAlex ROR-Linked Index</span>
      </div>
    </div>

    <div class="content">
      <h2 class="sec-head" style="margin-top:0;">🏛️ Institutional KPI Snapshot (All {num_orgs} Selected Organizations)</h2>
      <div class="all-orgs-grid">
        {all_org_cards_html}
      </div>

      <div class="talking-box">
        <h3>💡 Executive Insights & Cohort Benchmarking Highlights</h3>
        <ul>
          <li>{peer_insight}</li>
          <li>{impact_insight}</li>
          <li>{top_domain_insight}</li>
        </ul>
      </div>

      <div class="chart-grid">
        <div class="chart-card">
          <h3>🥧 Cohort Share of Research Output</h3>
          <div id="chart_pie" style="width:100%;height:310px;"></div>
        </div>
        <div class="chart-card">
          <h3>📉 Year-over-Year Publication Trajectory</h3>
          <div id="chart_line" style="width:100%;height:310px;"></div>
        </div>
        <div class="chart-card">
          <h3>🔓 Open Access vs. Subscription Mix</h3>
          <div id="chart_oa" style="width:100%;height:320px;"></div>
        </div>
        <div class="chart-card">
          <h3>🔬 Broad Subject Field Comparison (Top 10)</h3>
          <div id="chart_subj" style="width:100%;height:390px;"></div>
        </div>
      </div>

      <h2 class="sec-head">📋 Complete Peer Scorecard Comparison ({year_range[0]}–{year_range[1]})</h2>
      <table>
        <thead>
          <tr>
            <th style="width:36px;">#</th>
            <th>Organization</th>
            <th>Sector</th>
            <th style="text-align:right;">Works</th>
            <th style="text-align:right;">Cohort Share</th>
            <th style="text-align:right;">OA %</th>
            <th style="text-align:center;">h-index</th>
            <th style="text-align:right;">2-Yr Impact</th>
          </tr>
        </thead>
        <tbody>
          {scorecard_rows_html}
        </tbody>
      </table>

      <div class="page-break"></div>
      <h2 class="sec-head">📚 Complete Subject-Wise Bifurcation Matrix (All Broad Research Fields)</h2>
      <table>
        <thead>
          <tr>
            <th style="width:36px;">#</th>
            <th>Academic / R&D Field</th>
            {subject_matrix_header_html}
            <th style="text-align:right;">Cohort Total</th>
            <th style="text-align:right;">Field Share</th>
          </tr>
        </thead>
        <tbody>
          {subject_matrix_rows_html}
        </tbody>
      </table>

      <h2 class="sec-head">🔎 Subfield Drill-Down Bifurcation: {esc(drilldown_field_name)}</h2>
      <div class="chart-card" style="margin-bottom:18px;">
        <h3>📊 Top 10 Subfields in {esc(drilldown_field_name)} Across Selected Organizations</h3>
        <div id="chart_sf" style="width:100%;height:410px;"></div>
      </div>

      <table>
        <thead>
          <tr>
            <th style="width:36px;">#</th>
            <th>Subfield ({esc(drilldown_field_name)})</th>
            {subject_matrix_header_html}
            <th style="text-align:right;">Subfield Total</th>
            <th style="text-align:right;">Share</th>
          </tr>
        </thead>
        <tbody>
          {subfield_matrix_rows_html}
        </tbody>
      </table>

      <div class="page-break"></div>
      <h2 class="sec-head">🏢 Publisher Market Share & Top Publishing Venues ({esc(target_org)})</h2>
      <div class="chart-card" style="margin-bottom:18px;">
        <h3>📊 Top 10 Publishers by Output Across Selected Organizations</h3>
        <div id="chart_pub" style="width:100%;height:400px;"></div>
      </div>

      {catalog_summary_banner}
      <table>
        <thead>
          <tr>
            <th style="width:36px;">#</th>
            <th>Top Journals, Proceedings & Book Series ({esc(target_org)})</th>
            <th style="width:90px;">ISSN</th>
            <th style="width:100px;">Type</th>
            <th>Publisher</th>
            <th style="text-align:right;width:75px;">Works</th>
            <th style="text-align:center;width:105px;">Catalog Fit</th>
          </tr>
        </thead>
        <tbody>
          {venue_rows_html}
        </tbody>
      </table>

      <div class="footer-note">
        <span>Data powered by OpenAlex (ROR-verified institutional roll-up). Individual researcher records omitted per executive report configuration.</span>
        <span>Generated on {today_str}.</span>
      </div>
    </div>
  </div>

<script>
  const cfg = {{responsive: true, displayModeBar: false}};
  const pieSpec = {pie_json};
  const lineSpec = {line_json};
  const oaSpec = {oa_json};
  const subjSpec = {subj_json};
  const sfSpec = {sf_json};
  const pubSpec = {pub_json};

  Plotly.newPlot('chart_pie', pieSpec.data, pieSpec.layout, cfg);
  Plotly.newPlot('chart_line', lineSpec.data, lineSpec.layout, cfg);
  Plotly.newPlot('chart_oa', oaSpec.data, oaSpec.layout, cfg);
  Plotly.newPlot('chart_subj', subjSpec.data, subjSpec.layout, cfg);
  Plotly.newPlot('chart_sf', sfSpec.data, sfSpec.layout, cfg);
  Plotly.newPlot('chart_pub', pubSpec.data, pubSpec.layout, cfg);

  window.addEventListener('beforeprint', () => {{
    ['chart_pie', 'chart_line', 'chart_oa', 'chart_subj', 'chart_sf', 'chart_pub'].forEach(id => {{
      const el = document.getElementById(id);
      if (el) Plotly.Plots.resize(el);
    }});
  }});
</script>
</body>
</html>"""


# -----------------------------------------------------------------------------
# REPORT 2: STRATEGIC R&D FOCUS & COMMERCIAL BETS DOSSIER (WITH DECISION-MAKERS)
# -----------------------------------------------------------------------------
def build_strategic_rd_report_html(
    target_org: str,
    target_category: str,
    target_details: dict,
    intel_bundle: dict,
    buyer_bundle: dict,
    year_range: tuple,
    include_children: bool,
    field_scope_label: str = "All Research Fields",
    prepared_by: str = "Strategic Research Intelligence & Product Advisory Team",
) -> str:
    """
    Separate dedicated executive report revealing where a corporate R&D lab or university
    is focusing its investments: surging niche topics with clickable supporting DOI references,
    active grant funders, co-publishing partners, and R&D decision-makers / budget influencers.
    """
    esc = html.escape
    today_str = datetime.now().strftime("%d %B %Y")
    early_r = intel_bundle["early_range"]
    recent_r = intel_bundle["recent_range"]
    df_topics = intel_bundle["df_topics"]
    topic_refs_map = intel_bundle.get("topic_refs_map") or {}
    df_funders = intel_bundle["df_funders"]
    df_partners = intel_bundle["df_partners"]

    df_influencers = buyer_bundle.get("df_influencers", pd.DataFrame())
    df_km_contacts = buyer_bundle.get("df_km_contacts", pd.DataFrame())
    xray_links = buyer_bundle.get("xray_links") or {}

    stats = target_details.get("summary_stats") or {}
    all_works = int(target_details.get("works_count") or 0)
    h_idx = int(stats.get("h_index") or 0)
    cites_2yr = round(float(stats.get("2yr_mean_citedness") or 0.0), 2)

    early_col = f"Earlier ({early_r[0]}–{early_r[1]})"
    recent_col = f"Recent ({recent_r[0]}–{recent_r[1]})"

    bet_bullets = []
    if not df_topics.empty:
        top_bet = df_topics.iloc[0]
        bet_bullets.append(
            f"<strong>#1 Surging R&D Priority:</strong> <strong>{esc(str(top_bet['Topic']))}</strong> "
            f"accelerated by <strong>{top_bet['Momentum (%)']:+.1f}%</strong> "
            f"(from {int(top_bet[early_col]):,} works in {early_r[0]}–{early_r[1]} to "
            f"<strong>{int(top_bet[recent_col]):,}</strong> works in {recent_r[0]}–{recent_r[1]})."
        )
        if len(df_topics) >= 3:
            next_two = ", ".join([f"<strong>{esc(str(x))}</strong>" for x in df_topics.iloc[1:3]["Topic"]])
            bet_bullets.append(
                f"<strong>Secondary Allied Expansion Areas:</strong> Rapid recent growth also recorded in {next_two}."
            )
    else:
        bet_bullets.append("Insufficient multi-year topic split data to compute velocity signals.")

    if not df_funders.empty:
        top_funder = df_funders.iloc[0]
        bet_bullets.append(
            f"<strong>Primary Funding Money Trail:</strong> <strong>{esc(str(top_funder['Funding Agency / Sponsor']))}</strong> "
            f"is the top acknowledged sponsor ({int(top_funder['Funded Publications']):,} funded works), indicating active grant-backed capital deployment."
        )

    if not df_partners.empty:
        top_partner = df_partners.iloc[0]
        bet_bullets.append(
            f"<strong>Lead External Co-Development Partner:</strong> Closest external R&D collaboration is with "
            f"<strong>{esc(str(top_partner['Collaborating Organization']))}</strong> ({int(top_partner['Joint Publications']):,} joint works)."
        )

    if not df_influencers.empty:
        top_inf = df_influencers.iloc[0]
        bet_bullets.append(
            f"<strong>Lead Internal R&D Budget Influencer:</strong> <strong>{esc(str(top_inf['R&D Lab Head / Budget Influencer']))}</strong> "
            f"(<em>h</em>-index {int(top_inf['h-index'])}; {esc(str(top_inf['Leadership Signal']))}) leads senior corresponding/last-author output."
        )

    bullets_html = "".join([f"<li>{b}</li>" for b in bet_bullets])

    if not df_topics.empty:
        top12_t = df_topics.head(12).copy()
        t_melt = top12_t.melt(
            id_vars=["Topic"],
            value_vars=[early_col, recent_col],
            var_name="Period",
            value_name="Works",
        )
        fig_vel = px.bar(
            t_melt,
            x="Works",
            y="Topic",
            color="Period",
            orientation="h",
            barmode="group",
            color_discrete_map={early_col: "#94A3B8", recent_col: "#2563EB"},
        )
        fig_vel.update_layout(
            yaxis=dict(autorange="reversed", title="", tickfont=dict(size=10.5), automargin=True),
            xaxis=dict(title=dict(text="Publications Count", standoff=10)),
            legend=dict(title="", orientation="h", yanchor="top", y=-0.20, xanchor="center", x=0.5, font=dict(size=10)),
            margin=dict(t=15, b=80, l=250, r=20),
            height=430,
            paper_bgcolor="white",
            plot_bgcolor="#F8FAFC",
        )
    else:
        fig_vel = px.bar(title="No topic velocity data available")
    vel_json = fig_vel.to_json()

    if not df_funders.empty:
        fig_fnd = px.bar(
            df_funders.head(10),
            x="Funded Publications",
            y="Funding Agency / Sponsor",
            orientation="h",
            color_discrete_sequence=["#0D9488"],
        )
        fig_fnd.update_layout(
            yaxis=dict(autorange="reversed", title="", tickfont=dict(size=10), automargin=True),
            xaxis=dict(title=dict(text="Funded Works", standoff=10)),
            margin=dict(t=15, b=55, l=220, r=15),
            height=360,
            paper_bgcolor="white",
            plot_bgcolor="#F8FAFC",
        )
    else:
        fig_fnd = px.bar(title="No funder acknowledgments indexed")
    fnd_json = fig_fnd.to_json()

    if not df_partners.empty:
        fig_prt = px.bar(
            df_partners.head(10),
            x="Joint Publications",
            y="Collaborating Organization",
            orientation="h",
            color_discrete_sequence=["#7C3AED"],
        )
        fig_prt.update_layout(
            yaxis=dict(autorange="reversed", title="", tickfont=dict(size=10), automargin=True),
            xaxis=dict(title=dict(text="Joint Publications", standoff=10)),
            margin=dict(t=15, b=55, l=220, r=15),
            height=360,
            paper_bgcolor="white",
            plot_bgcolor="#F8FAFC",
        )
    else:
        fig_prt = px.bar(title="No external co-authorship partners indexed")
    prt_json = fig_prt.to_json()

    # Table 1: Top 20 Emerging Niche Topics WITH Supporting Reference Citations
    topic_rows_html = ""
    if not df_topics.empty:
        for idx, tr in df_topics.head(20).iterrows():
            tid = str(tr["Topic_ID"])
            mom = float(tr["Momentum (%)"])
            mom_color = "#16A34A" if mom > 25 else ("#2563EB" if mom >= 0 else "#64748B")
            refs = topic_refs_map.get(tid) or []
            if refs:
                ref_links = []
                for r_item in refs:
                    r_title = esc(str(r_item["title"])[:95]) + ("…" if len(str(r_item["title"])) > 95 else "")
                    r_url = esc(str(r_item["url"]))
                    r_yr = esc(str(r_item["year"]))
                    r_cites = int(r_item["citations"])
                    r_venue = esc(str(r_item["venue"])[:42])
                    venue_txt = f" • <em>{r_venue}</em>" if r_venue else ""
                    ref_links.append(
                        f'<div style="margin-bottom:3px;font-size:10px;line-height:1.3;">'
                        f'📄 <a href="{r_url}" target="_blank" style="color:#1D4ED8;text-decoration:none;">{r_title}</a> '
                        f'<span style="color:#64748B;">({r_yr}{venue_txt} • {r_cites:,} cites)</span>'
                        f'</div>'
                    )
                refs_cell_html = "".join(ref_links)
            else:
                refs_cell_html = '<span style="color:#94A3B8;font-size:10px;">Indexed in OpenAlex topic cluster</span>'

            topic_rows_html += f"""
            <tr>
                <td>{idx+1}</td>
                <td>
                    <strong>{esc(str(tr['Topic']))}</strong>
                    <div style="margin-top:4px;">{refs_cell_html}</div>
                </td>
                <td style="text-align:right;">{int(tr[early_col]):,}</td>
                <td style="text-align:right;font-weight:700;">{int(tr[recent_col]):,}</td>
                <td style="text-align:right;">+{int(tr['Net Gain']):,}</td>
                <td style="text-align:right;font-weight:700;color:{mom_color};">{mom:+.1f}%</td>
            </tr>
            """
    else:
        topic_rows_html = '<tr><td colspan="6" style="text-align:center;color:#64748B;">No emerging topic velocity data available.</td></tr>'

    funder_rows_html = ""
    if not df_funders.empty:
        for idx, fr in df_funders.head(15).iterrows():
            funder_rows_html += f"""
            <tr>
                <td>{idx+1}</td>
                <td><strong>{esc(str(fr['Funding Agency / Sponsor']))}</strong></td>
                <td style="text-align:right;font-weight:700;">{int(fr['Funded Publications']):,}</td>
            </tr>
            """
    else:
        funder_rows_html = '<tr><td colspan="3" style="text-align:center;color:#64748B;">No grant funder acknowledgments indexed.</td></tr>'

    partner_rows_html = ""
    if not df_partners.empty:
        for idx, pr in df_partners.head(15).iterrows():
            partner_rows_html += f"""
            <tr>
                <td>{idx+1}</td>
                <td><strong>{esc(str(pr['Collaborating Organization']))}</strong></td>
                <td style="text-align:right;font-weight:700;">{int(pr['Joint Publications']):,}</td>
            </tr>
            """
    else:
        partner_rows_html = '<tr><td colspan="3" style="text-align:center;color:#64748B;">No external co-authorship partners indexed.</td></tr>'

    # Decision-Makers & R&D Budget Influencers Section HTML
    buyer_btns_html = ""
    if xray_links:
        buyer_btns_html = f"""
        <div style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:14px;">
          <a href="{esc(xray_links.get('km_url', '#'))}" target="_blank"
             style="background:#1E3A8A;color:#fff;padding:7px 12px;border-radius:6px;text-decoration:none;font-size:11.5px;font-weight:600;">
             {esc(xray_links.get('km_title', 'KM / Library Leads'))} ↗
          </a>
          <a href="{esc(xray_links.get('rd_url', '#'))}" target="_blank"
             style="background:#0D9488;color:#fff;padding:7px 12px;border-radius:6px;text-decoration:none;font-size:11.5px;font-weight:600;">
             {esc(xray_links.get('rd_title', 'VP / Director R&D'))} ↗
          </a>
          <a href="{esc(xray_links.get('proc_url', '#'))}" target="_blank"
             style="background:#475569;color:#fff;padding:7px 12px;border-radius:6px;text-decoration:none;font-size:11.5px;font-weight:600;">
             {esc(xray_links.get('proc_title', 'Procurement / Licensing'))} ↗
          </a>
        </div>
        """

    influencer_rows_html = ""
    if not df_influencers.empty:
        for _, ir in df_influencers.iterrows():
            em_val = str(ir.get("Email (from Papers)") or "—")
            em_disp = (
                f'<a href="mailto:{esc(em_val)}" style="color:#1D4ED8;text-decoration:none;">{esc(em_val)}</a>'
                if em_val != "—"
                else "—"
            )
            li_url = esc(str(ir.get("LinkedIn Lookup") or "#"))
            influencer_rows_html += f"""
            <tr>
                <td>{int(ir['Rank'])}</td>
                <td><strong>{esc(str(ir['R&D Lab Head / Budget Influencer']))}</strong></td>
                <td>{em_disp}</td>
                <td style="text-align:center;font-weight:700;">{int(ir['h-index'])}</td>
                <td>{esc(str(ir['Leadership Signal']))}</td>
                <td>{esc(str(ir['Internal Department / R&D Division']))}</td>
                <td style="text-align:center;"><a href="{li_url}" target="_blank" style="color:#0D9488;font-weight:600;text-decoration:none;">Find ↗</a></td>
            </tr>
            """
    else:
        influencer_rows_html = '<tr><td colspan="7" style="text-align:center;color:#64748B;">No senior corresponding/last-author leads indexed in recent works.</td></tr>'

    km_rows_html = ""
    if not df_km_contacts.empty:
        for idx, kr in df_km_contacts.iterrows():
            km_rows_html += f"""
            <tr>
                <td>{idx+1}</td>
                <td><strong>{esc(str(kr['Contact Name']))}</strong></td>
                <td>{esc(str(kr['Email']))}</td>
                <td>{esc(str(kr['Division / Unit Signal']))}</td>
            </tr>
            """

    km_table_block = ""
    if km_rows_html:
        km_table_block = f"""
        <h3 style="font-size:13px;color:#0F172A;margin:14px 0 8px 0;">📚 Knowledge Management / Library / IP / Medical Affairs Contacts Indexed in Papers</h3>
        <table>
          <thead>
            <tr>
              <th style="width:36px;">#</th>
              <th>Contact Name</th>
              <th>Email</th>
              <th>Department / Unit Signal</th>
            </tr>
          </thead>
          <tbody>{km_rows_html}</tbody>
        </table>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>Strategic R&D Focus & Commercial Bets — {esc(target_org)}</title>
<script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
<style>
  @page {{ size: A4; margin: 12mm; }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    color: #1E293B;
    background: #F1F5F9;
    margin: 0;
    padding: 18px;
    line-height: 1.42;
  }}
  .print-toolbar {{
    max-width: 1080px;
    margin: 0 auto 14px auto;
    background: #0F172A;
    color: #F8FAFC;
    padding: 12px 20px;
    border-radius: 10px;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }}
  .print-btn {{
    background: #0D9488;
    color: #FFFFFF;
    border: none;
    padding: 9px 18px;
    border-radius: 7px;
    font-weight: 600;
    font-size: 14px;
    cursor: pointer;
  }}
  .print-btn:hover {{ background: #0F766E; }}
  .sheet {{
    max-width: 1080px;
    margin: 0 auto;
    background: #FFFFFF;
    border-radius: 12px;
    box-shadow: 0 4px 20px rgba(15, 23, 42, 0.08);
    overflow: hidden;
  }}
  .hero {{
    background: linear-gradient(135deg, #0F172A 0%, #1E3A8A 55%, #0D9488 100%);
    color: #FFFFFF;
    padding: 26px 32px;
  }}
  .hero-badge {{
    display: inline-block;
    background: rgba(255,255,255,0.16);
    padding: 4px 12px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.6px;
    text-transform: uppercase;
    margin-bottom: 8px;
  }}
  .hero h1 {{
    margin: 0 0 6px 0;
    font-size: 25px;
    font-weight: 700;
  }}
  .hero-sub {{
    margin: 0 0 12px 0;
    font-size: 13.5px;
    color: #CCFBF1;
  }}
  .hero-meta {{
    padding-top: 10px;
    border-top: 1px solid rgba(255,255,255,0.22);
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    color: #E2E8F0;
  }}
  .content {{ padding: 24px 32px; }}
  .kpi-strip {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 12px;
    margin-bottom: 20px;
  }}
  .kpi-box {{
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-top: 4px solid #0D9488;
    border-radius: 8px;
    padding: 12px 14px;
  }}
  .kpi-lbl {{ font-size: 10.5px; font-weight: 700; color: #64748B; text-transform: uppercase; }}
  .kpi-val {{ font-size: 21px; font-weight: 800; color: #0F172A; margin: 3px 0; }}
  .kpi-sub {{ font-size: 11.5px; color: #475569; }}
  .signal-box {{
    background: #EFF6FF;
    border: 1px solid #BFDBFE;
    border-left: 5px solid #1D4ED8;
    border-radius: 8px;
    padding: 14px 18px;
    margin-bottom: 22px;
  }}
  .signal-box h3 {{ margin: 0 0 8px 0; font-size: 14.5px; color: #1E3A8A; }}
  .signal-box ul {{ margin: 0; padding-left: 18px; font-size: 13px; color: #1E293B; }}
  .signal-box li {{ margin-bottom: 5px; }}
  .chart-card {{
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    padding: 12px 14px;
    background: #FFFFFF;
    margin-bottom: 20px;
  }}
  .chart-card h3 {{
    margin: 0 0 6px 0;
    font-size: 13.5px;
    color: #0F172A;
    border-bottom: 1px solid #E2E8F0;
    padding-bottom: 6px;
  }}
  .two-col {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 18px;
    margin-bottom: 20px;
  }}
  h2.sec-head {{
    font-size: 15.5px;
    color: #0F172A;
    margin: 20px 0 10px 0;
    border-bottom: 2px solid #E2E8F0;
    padding-bottom: 5px;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 11px;
    margin-bottom: 18px;
  }}
  th {{
    background: #0F172A;
    color: #FFFFFF;
    text-align: left;
    padding: 7px 8px;
    font-weight: 600;
  }}
  td {{
    padding: 6px 8px;
    border-bottom: 1px solid #E2E8F0;
    vertical-align: top;
  }}
  tr:nth-child(even) {{ background: #F8FAFC; }}
  .footer-note {{
    font-size: 11px;
    color: #64748B;
    border-top: 1px solid #E2E8F0;
    padding-top: 10px;
    margin-top: 12px;
    display: flex;
    justify-content: space-between;
  }}
  @media print {{
    body {{ background: #FFFFFF; padding: 0; }}
    .print-toolbar {{ display: none !important; }}
    .sheet {{ box-shadow: none; border-radius: 0; max-width: 100%; }}
    .two-col {{ grid-template-columns: 1fr !important; }}
    .chart-card {{ break-inside: avoid; }}
    .page-break {{ page-break-before: always; }}
  }}
</style>
</head>
<body>
  <div class="print-toolbar">
    <span><strong>Strategic R&D Focus & Decision-Makers Dossier</strong> — Topic velocity, supporting DOIs, funders, partners & key buyers</span>
    <button class="print-btn" onclick="window.print()">🖨️ Print / Save as PDF</button>
  </div>

  <div class="sheet">
    <div class="hero">
      <div class="hero-badge">{esc(target_category)} Sector • R&D Investment, Commercial Focus & Decision-Makers</div>
      <h1>{esc(target_org)}</h1>
      <p class="hero-sub">Allied Technology & Medical Expansion Signals, Supporting Citations & Content Buyers ({year_range[0]}–{year_range[1]} • Domain: {esc(field_scope_label)})</p>
      <div class="hero-meta">
        <span>Prepared by: <strong>{esc(prepared_by)}</strong></span>
        <span>Date: <strong>{today_str}</strong> • Scope: {'Parent + Affiliated Centres' if include_children else 'Parent ROR Entity'}</span>
      </div>
    </div>

    <div class="content">
      <div class="kpi-strip">
        <div class="kpi-box">
          <div class="kpi-lbl">All-Time Indexed Output</div>
          <div class="kpi-val">{all_works:,}</div>
          <div class="kpi-sub">Institutional h-index: {h_idx}</div>
        </div>
        <div class="kpi-box" style="border-top-color:#2563EB;">
          <div class="kpi-lbl">2-Yr Citation Velocity</div>
          <div class="kpi-val">{cites_2yr}</div>
          <div class="kpi-sub">Mean cites per recent paper</div>
        </div>
        <div class="kpi-box" style="border-top-color:#7C3AED;">
          <div class="kpi-lbl">Active Grant Sponsors</div>
          <div class="kpi-val">{len(df_funders)}</div>
          <div class="kpi-sub">Top funders indexed</div>
        </div>
        <div class="kpi-box" style="border-top-color:#D97706;">
          <div class="kpi-lbl">External R&D Partners</div>
          <div class="kpi-val">{len(df_partners)}</div>
          <div class="kpi-sub">Co-publishing organizations</div>
        </div>
      </div>

      <div class="signal-box">
        <h3>🧭 Strategic R&D Direction & Product Positioning Signals</h3>
        <ul>{bullets_html}</ul>
      </div>

      <div class="chart-card">
        <h3>🚀 Fastest-Accelerating Niche Research Topics ({early_r[0]}–{early_r[1]} vs. {recent_r[0]}–{recent_r[1]})</h3>
        <div id="chart_vel" style="width:100%;height:430px;"></div>
      </div>

      <h2 class="sec-head">📈 Top 20 Emerging Niche Topics & Supporting Evidence Citations</h2>
      <table>
        <thead>
          <tr>
            <th style="width:36px;">#</th>
            <th>Granular Research Topic & Supporting Publications (Clickable DOIs)</th>
            <th style="text-align:right;width:105px;">{esc(early_col)}</th>
            <th style="text-align:right;width:105px;">{esc(recent_col)}</th>
            <th style="text-align:right;width:80px;">Net Gain</th>
            <th style="text-align:right;width:85px;">Velocity %</th>
          </tr>
        </thead>
        <tbody>
          {topic_rows_html}
        </tbody>
      </table>

      <div class="page-break"></div>
      <h2 class="sec-head">🎯 Key Decision-Makers, R&D Budget Influencers & Content Buyers</h2>
      <p style="font-size:12px;color:#475569;margin-top:0;">
        Use the one-click role-targeted executive search buttons below to locate non-publishing Knowledge Management / Library & Procurement buyers, or reach out directly to the senior R&D Lab Heads (corresponding & last authors) who initiate literature requests:
      </p>
      {buyer_btns_html}
      <table>
        <thead>
          <tr>
            <th style="width:34px;">#</th>
            <th>R&D Lab Head / Budget Influencer</th>
            <th>Corporate / Institutional Email</th>
            <th style="text-align:center;width:62px;">h-index</th>
            <th>Leadership Signal</th>
            <th>Internal Department / Division</th>
            <th style="text-align:center;width:65px;">Profile</th>
          </tr>
        </thead>
        <tbody>
          {influencer_rows_html}
        </tbody>
      </table>
      {km_table_block}

      <div class="two-col">
        <div class="chart-card">
          <h3>💰 Active Grant Funders & Sponsors</h3>
          <div id="chart_fnd" style="width:100%;height:360px;"></div>
        </div>
        <div class="chart-card">
          <h3>🤝 Top External Co-Authorship Partners</h3>
          <div id="chart_prt" style="width:100%;height:360px;"></div>
        </div>
      </div>

      <div class="two-col">
        <div>
          <h2 class="sec-head">💰 Grant Funding Agencies & Corporate Sponsors</h2>
          <table>
            <thead>
              <tr>
                <th style="width:36px;">#</th>
                <th>Funding Organization</th>
                <th style="text-align:right;width:95px;">Funded Works</th>
              </tr>
            </thead>
            <tbody>{funder_rows_html}</tbody>
          </table>
        </div>
        <div>
          <h2 class="sec-head">🤝 Allied Industry & Academic Collaborators</h2>
          <table>
            <thead>
              <tr>
                <th style="width:36px;">#</th>
                <th>Partner Institution / Corporate Lab</th>
                <th style="text-align:right;width:95px;">Joint Works</th>
              </tr>
            </thead>
            <tbody>{partner_rows_html}</tbody>
          </table>
        </div>
      </div>

      <div class="footer-note">
        <span>Data powered by OpenAlex (4,516-Topic Taxonomy, Funders Graph & ROR Co-Authorship Network).</span>
        <span>Generated on {today_str} for strategic product & sales intelligence.</span>
      </div>
    </div>
  </div>

<script>
  const cfg = {{responsive: true, displayModeBar: false}};
  const velSpec = {vel_json};
  const fndSpec = {fnd_json};
  const prtSpec = {prt_json};

  Plotly.newPlot('chart_vel', velSpec.data, velSpec.layout, cfg);
  Plotly.newPlot('chart_fnd', fndSpec.data, fndSpec.layout, cfg);
  Plotly.newPlot('chart_prt', prtSpec.data, prtSpec.layout, cfg);

  window.addEventListener('beforeprint', () => {{
    ['chart_vel', 'chart_fnd', 'chart_prt'].forEach(id => {{
      const el = document.getElementById(id);
      if (el) Plotly.Plots.resize(el);
    }});
  }});
</script>
</body>
</html>"""


# -----------------------------------------------------------------------------
# SESSION STATE & CALLBACKS FOR CHECKBOX SELECTION (MAX 10)
# -----------------------------------------------------------------------------
if "checked_inst_ids" not in st.session_state:
    st.session_state["checked_inst_ids"] = []


def toggle_institute_checkbox(inst_id: str):
    """Callback triggered when an individual ID-bound checkbox changes."""
    is_now_checked = st.session_state.get(f"chk_{inst_id}", False)
    current_list = list(st.session_state["checked_inst_ids"])

    if is_now_checked:
        if inst_id not in current_list:
            if len(current_list) >= MAX_SELECTED_INSTITUTES:
                st.session_state[f"chk_{inst_id}"] = False
                st.toast(f"Limit reached: Maximum {MAX_SELECTED_INSTITUTES} organizations allowed.", icon="⚠️")
            else:
                current_list.append(inst_id)
                st.session_state["checked_inst_ids"] = current_list
    else:
        if inst_id in current_list:
            current_list.remove(inst_id)
            st.session_state["checked_inst_ids"] = current_list


def clear_all_selections():
    for iid in st.session_state["checked_inst_ids"]:
        st.session_state[f"chk_{iid}"] = False
    st.session_state["checked_inst_ids"] = []


# -----------------------------------------------------------------------------
# SIDEBAR: CATEGORY FILTER + CORPORATE SECTOR FILTER + A-Z PICKER
# -----------------------------------------------------------------------------
with st.sidebar:
    st.header("🏛️ Organization & Filter Setup")

    current_api_key = get_api_key()
    with st.spinner("Loading all active Indian organizations from OpenAlex (A–Z)..."):
        df_all_insts = fetch_all_active_indian_institutions(api_key_str=current_api_key)

    selected_category_label = st.selectbox(
        "🏷️ Organization Category",
        options=list(CATEGORY_OPTIONS.keys()),
        index=0,
        help="Filter the A–Z list by Academic, Corporate/Industry R&D, Government Labs, Healthcare, or view all together.",
    )
    allowed_types = CATEGORY_OPTIONS[selected_category_label]

    # Conditional Corporate Industry Sector Sub-Filter
    selected_corp_sector = "All Corporate Sectors"
    if allowed_types is None or allowed_types == ["company"]:
        selected_corp_sector = st.selectbox(
            "🏭 Corporate Industry Sector",
            options=list(CORPORATE_SECTORS.keys()),
            index=0,
            help="Filter corporate R&D organizations by primary industry sector (IT/AI, Pharma/Biotech, Engineering, Energy, etc.).",
        )

    if allowed_types and not df_all_insts.empty:
        df_category_filtered = df_all_insts[df_all_insts["type_raw"].isin(allowed_types)].copy()
    else:
        df_category_filtered = df_all_insts.copy()

    if selected_corp_sector != "All Corporate Sectors" and not df_category_filtered.empty:
        if allowed_types == ["company"]:
            df_category_filtered = df_category_filtered[
                df_category_filtered["corp_sector"] == selected_corp_sector
            ].copy()
        else:
            df_category_filtered = df_category_filtered[
                (df_category_filtered["type_raw"] != "company")
                | (df_category_filtered["corp_sector"] == selected_corp_sector)
            ].copy()

    total_in_category = len(df_category_filtered)
    total_all = len(df_all_insts)
    selected_count = len(st.session_state["checked_inst_ids"])

    popover_title = (
        f"📋 Select Organizations ({selected_count}/{MAX_SELECTED_INSTITUTES} selected)"
        if selected_count > 0
        else "📋 Select Organizations (Max 10)"
    )

    with st.popover(popover_title, use_container_width=True):
        st.caption(
            f"Showing **{total_in_category:,}** organizations in filter (A → Z). Search and tick up to **{MAX_SELECTED_INSTITUTES}**."
        )

        col_f1, col_f2 = st.columns([3, 1])
        with col_f1:
            quick_filter = st.text_input(
                "Filter A–Z list",
                placeholder="Type institute, company, or city...",
                label_visibility="collapsed",
                key="inst_popover_filter",
            )
        with col_f2:
            st.button("Clear", use_container_width=True, on_click=clear_all_selections)

        if selected_count >= MAX_SELECTED_INSTITUTES:
            st.warning(f"Maximum {MAX_SELECTED_INSTITUTES} organizations selected. Uncheck one to add another.")

        checked_set = set(st.session_state["checked_inst_ids"])

        if checked_set and not df_all_insts.empty:
            st.markdown("**Selected Organizations:**")
            checked_df = df_all_insts[df_all_insts["id"].isin(checked_set)]
            id_to_row = checked_df.set_index("id").to_dict(orient="index")
            for iid in st.session_state["checked_inst_ids"]:
                if iid in id_to_row:
                    r = id_to_row[iid]
                    st.checkbox(
                        f"{r['label']} ({r['works_count']:,} papers)",
                        value=True,
                        key=f"chk_{iid}",
                        on_change=toggle_institute_checkbox,
                        args=(iid,),
                    )
            st.divider()

        if quick_filter.strip():
            mask = df_category_filtered["label"].str.contains(quick_filter.strip(), case=False, na=False)
            view_df = df_category_filtered[mask]
        else:
            view_df = df_category_filtered

        unchecked_df = view_df[~view_df["id"].isin(checked_set)]

        max_render = 250
        render_df = unchecked_df.head(max_render)

        if len(unchecked_df) > max_render:
            st.caption(
                f"Showing first {max_render} of {len(unchecked_df):,} matches alphabetically. Type in the search box above to jump to any name."
            )

        with st.container(height=320, border=True):
            if render_df.empty:
                st.caption("No matching organizations found.")
            else:
                for row in render_df.itertuples(index=False):
                    st.checkbox(
                        f"{row.label} ({row.works_count:,})",
                        value=False,
                        key=f"chk_{row.id}",
                        on_change=toggle_institute_checkbox,
                        args=(row.id,),
                    )

    col_meta1, col_meta2 = st.columns([2.2, 1])
    with col_meta1:
        st.caption(f"📚 **{total_in_category:,}** in filter ({total_all:,} total in India)")
    with col_meta2:
        if st.button("🔄 Refresh", help="Pull latest organizations from OpenAlex", use_container_width=True):
            fetch_all_active_indian_institutions.clear()
            st.rerun()

    st.divider()
    year_range = st.slider(
        "📅 Publication Window",
        min_value=1950,
        max_value=2026,
        value=(2015, 2026),
    )

    include_children = st.toggle(
        "Include Affiliated / Child Centres (ROR Lineage)",
        value=False,
        help="Includes constituent labs, hospitals, or satellite centres linked under the parent ROR record.",
    )

    st.divider()
    with st.expander("📑 Optional: Scopus / WoS ISSN Filter"):
        st.caption(
            "Upload a CSV or TXT containing ISSNs (e.g., from Scopus or Clarivate WoS Master Journal List) to restrict counts to those journals (first 50 ISSNs applied)."
        )
        issn_file = st.file_uploader("Upload ISSN List (.csv / .txt)", type=["csv", "txt"])
        issn_filter_str = parse_uploaded_issns(issn_file)
        if issn_filter_str:
            st.success(f"Active ISSN filter: {len(issn_filter_str.split('|'))} ISSNs loaded.")

    with st.expander("🎯 Optional: Your Catalog ISSNs (Product Fit)"):
        st.caption(
            "Upload a CSV or TXT of your own journal/eBook ISSNs to highlight matching titles and calculate Catalog Fit % in the Venues tab and Briefing Report."
        )
        catalog_file = st.file_uploader("Upload Catalog ISSNs (.csv / .txt)", type=["csv", "txt"], key="catalog_issn_up")
        catalog_issn_set = parse_uploaded_issns_set(catalog_file)
        if catalog_issn_set:
            st.success(f"Catalog loaded: {len(catalog_issn_set):,} ISSNs ready for matching.")

    with st.expander("🔑 Optional: OpenAlex API Key"):
        st.text_input(
            "API Key (press Enter, then click Refresh)",
            type="password",
            key="user_api_key",
        )


# -----------------------------------------------------------------------------
# MAIN DASHBOARD HEADER & NAVIGATION
# -----------------------------------------------------------------------------
st.markdown(
    '<div class="main-header">📊 Indian Institutional & Corporate Research Intelligence Portal</div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="sub-header">High-speed benchmarking across Indian universities, corporate R&D labs, and national institutes (A–Z)</div>',
    unsafe_allow_html=True,
)

checked_ids = st.session_state["checked_inst_ids"]

# Allow opening "🏢 Top 50 Corporates" even before selecting organizations in the sidebar
if not checked_ids:
    st.info(
        "👈 Tick 1 to 10 organizations in **Select Organizations (Max 10)** on the left—or browse the **Top 50 Indian Corporates & Decision-Maker Finder** directly below."
    )
    active_view = "🏢 Top 50 Corporates"
else:
    selected_rows = df_all_insts[df_all_insts["id"].isin(checked_ids)].copy()
    id_to_meta = selected_rows.set_index("id").to_dict(orient="index")

    ordered_ids = [iid for iid in checked_ids if iid in id_to_meta]
    selected_names = []
    selected_ids = {}
    short_axis_map = {}
    type_map = {}
    raw_type_map = {}
    seen_short_names = set()

    for iid in ordered_ids:
        meta = id_to_meta[iid]
        full_n = meta["name"]
        if full_n in seen_short_names and meta["city"]:
            full_n = f"{meta['name']} ({meta['city']})"
        seen_short_names.add(full_n)
        selected_names.append(full_n)
        selected_ids[full_n] = iid
        short_axis_map[full_n] = compact_axis_name(full_n)
        raw_type_map[full_n] = meta["type_raw"]
        type_map[full_n] = (
            f"{meta['type_label']} ({meta['corp_sector'].split(' ', 1)[-1]})"
            if meta["type_raw"] == "company"
            else meta["type_label"]
        )

    top_ctrl1, top_ctrl2 = st.columns([1.05, 1.95])
    with top_ctrl1:
        if len(selected_names) > 1:
            target_short = st.selectbox(
                "🎯 Focus Organization (Venues & Strategic R&D):",
                options=selected_names,
                index=0,
            )
        else:
            target_short = selected_names[0]

    with top_ctrl2:
        active_view = st.radio(
            "🧭 Analytics View:",
            options=[
                "📈 Share & Trends",
                "🔬 Subject Comparative",
                "📚 Journals & Publishers",
                "🏢 Top 50 Corporates",
                "🎓 Top Researchers",
                "📄 Sales Visit Report",
                "🚀 Strategic R&D Focus",
            ],
            horizontal=True,
        )


# =============================================================================
# STANDALONE VIEW: TOP 50 CORPORATES & CORPORATE DECISION-MAKER FINDER
# =============================================================================
if active_view == "🏢 Top 50 Corporates":
    st.subheader("🏢 Top 50 Indian Corporate R&D Organizations & Decision-Maker Finder")
    st.caption(
        "Rank India's highest-publishing corporate R&D centers by industry sector, inspect their senior R&D budget influencers & internal divisions, and launch one-click role-targeted buyer searches."
    )

    df_corps = df_all_insts[df_all_insts["type_raw"] == "company"].copy() if not df_all_insts.empty else pd.DataFrame()

    if df_corps.empty:
        st.warning("No corporate organizations loaded from OpenAlex.")
        st.stop()

    c_ctrl1, c_ctrl2, c_ctrl3 = st.columns([1.2, 1.0, 1.1])
    with c_ctrl1:
        corp_sector_choice = st.selectbox(
            "🏭 Filter by Corporate Sector:",
            options=list(CORPORATE_SECTORS.keys()),
            index=list(CORPORATE_SECTORS.keys()).index(selected_corp_sector)
            if selected_corp_sector in CORPORATE_SECTORS
            else 0,
        )
    with c_ctrl2:
        corp_rank_metric = st.selectbox(
            "📊 Rank Top 50 By:",
            options=[
                "Total Publications (Highest First)",
                "Total Citations (Highest First)",
                "Institutional h-index (Highest First)",
                "2-Yr Mean Citedness (Highest First)",
            ],
        )
    with c_ctrl3:
        corp_search_box = st.text_input(
            "🔎 Search Corporate Name or City:",
            placeholder="e.g. TCS, Biocon, Bengaluru, Mumbai...",
        )

    if corp_sector_choice != "All Corporate Sectors":
        df_corps = df_corps[df_corps["corp_sector"] == corp_sector_choice].copy()

    if corp_search_box.strip():
        q = corp_search_box.strip()
        mask = df_corps["name"].str.contains(q, case=False, na=False) | df_corps["city"].str.contains(q, case=False, na=False)
        df_corps = df_corps[mask].copy()

    sort_col_map = {
        "Total Publications (Highest First)": "works_count",
        "Total Citations (Highest First)": "cited_by_count",
        "Institutional h-index (Highest First)": "h_index",
        "2-Yr Mean Citedness (Highest First)": "cites_2yr",
    }
    sort_col = sort_col_map[corp_rank_metric]
    df_top50_corps = df_corps.sort_values(by=sort_col, ascending=False).head(50).reset_index(drop=True)
    df_top50_corps.insert(0, "Rank", range(1, len(df_top50_corps) + 1))

    if not df_top50_corps.empty:
        fig_c50 = px.bar(
            df_top50_corps.head(15),
            x=sort_col,
            y="name",
            orientation="h",
            color="corp_sector",
            text=sort_col,
            color_discrete_sequence=CHART_COLORS,
            labels={
                "name": "",
                "works_count": "Total Works",
                "cited_by_count": "Total Citations",
                "h_index": "h-index",
                "cites_2yr": "2-Yr Mean Citedness",
                "corp_sector": "Industry Sector",
            },
        )
        fig_c50.update_traces(textposition="outside")
        fig_c50.update_layout(
            title=f"Top 15 Indian Corporates — {corp_sector_choice} ({corp_rank_metric})",
            yaxis=dict(autorange="reversed", automargin=True),
            height=450,
            margin=dict(t=45, b=20, l=10, r=45),
        )
        st.plotly_chart(fig_c50, use_container_width=True, config=PLOTLY_CONFIG)

        st.markdown(f"#### 📋 Top {len(df_top50_corps)} Indian Corporates ({corp_sector_choice})")
        disp_c50 = df_top50_corps[
            ["Rank", "name", "city", "corp_sector", "works_count", "cited_by_count", "h_index", "cites_2yr"]
        ].rename(
            columns={
                "name": "Corporate R&D Organization",
                "city": "City",
                "corp_sector": "Primary R&D Sector",
                "works_count": "Total Works",
                "cited_by_count": "Total Citations",
                "h_index": "h-index",
                "cites_2yr": "2-Yr Impact",
            }
        )
        st.dataframe(disp_c50, use_container_width=True, hide_index=True, height=400)

        col_cbtn1, col_cbtn2 = st.columns([1.2, 1.8])
        with col_cbtn1:
            st.download_button(
                label=f"⬇️ Download Top {len(disp_c50)} Corporates CSV",
                data=disp_c50.to_csv(index=False).encode("utf-8"),
                file_name="top_50_indian_corporates_by_sector.csv",
                mime="text/csv",
            )
        with col_cbtn2:
            corp_options = {
                f"#{r['Rank']} {r['name']} ({r['city'] or 'India'})": r["id"]
                for _, r in df_top50_corps.iterrows()
            }
            add_corp_label = st.selectbox(
                "Quick-Add a Corporate to Active Analysis:",
                options=["Select a company to add to comparison..."] + list(corp_options.keys()),
                label_visibility="collapsed",
            )
            if add_corp_label != "Select a company to add to comparison...":
                cid_to_add = corp_options[add_corp_label]
                if cid_to_add not in st.session_state["checked_inst_ids"]:
                    if len(st.session_state["checked_inst_ids"]) < MAX_SELECTED_INSTITUTES:
                        st.session_state["checked_inst_ids"].append(cid_to_add)
                        st.session_state[f"chk_{cid_to_add}"] = True
                        st.rerun()
                    else:
                        st.warning(f"Maximum {MAX_SELECTED_INSTITUTES} organizations already selected.")

        # ---------------------------------------------------------------------
        # CORPORATE DECISION-MAKER & R&D BUDGET INFLUENCER FINDER PANEL
        # ---------------------------------------------------------------------
        st.divider()
        st.markdown("### 🎯 Corporate Decision-Maker & R&D Budget Influencer Finder")
        st.caption(
            "Identify both (1) non-publishing corporate content buyers (Knowledge Management, Corporate Librarians, VP R&D, and Procurement) via one-click role-targeted executive search links, and (2) internal R&D Lab Heads & corresponding authors who initiate literature budgets."
        )

        dm_target_label = st.selectbox(
            "Select a Corporate Account to Inspect Buyers & R&D Budget Influencers:",
            options=list(corp_options.keys()),
            index=0,
            key="corp_dm_selector",
        )
        dm_inst_id = corp_options[dm_target_label]
        dm_row = df_top50_corps[df_top50_corps["id"] == dm_inst_id].iloc[0]
        dm_company_name = str(dm_row["name"])

        with st.spinner(f"Scanning R&D leadership signals, internal divisions & buyer routes for {dm_company_name}..."):
            dm_bundle = fetch_decision_makers_and_influencers(
                inst_id=dm_inst_id,
                org_name=dm_company_name,
                include_children=include_children,
                is_corporate=True,
                api_key_str=current_api_key,
            )

        xlinks = dm_bundle["xray_links"]
        bcol1, bcol2, bcol3 = st.columns(3)
        with bcol1:
            st.link_button(
                f"{xlinks['km_title']} ↗",
                url=xlinks["km_url"],
                use_container_width=True,
                type="primary",
            )
        with bcol2:
            st.link_button(
                f"{xlinks['rd_title']} ↗",
                url=xlinks["rd_url"],
                use_container_width=True,
            )
        with bcol3:
            st.link_button(
                f"{xlinks['proc_title']} ↗",
                url=xlinks["proc_url"],
                use_container_width=True,
            )

        df_inf = dm_bundle["df_influencers"]
        df_km_c = dm_bundle["df_km_contacts"]
        divs = dm_bundle["divisions"]

        if divs:
            st.info(
                f"**Internal Business Units / R&D Divisions Detected in Papers:** {' • '.join(divs[:4])}"
            )

        if not df_km_c.empty:
            st.markdown(f"#### 📚 Knowledge Management / Library / IP / Medical Affairs Contacts Indexed ({dm_company_name})")
            st.dataframe(
                df_km_c,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "OpenAlex Profile": st.column_config.LinkColumn("OpenAlex Profile", display_text="Profile ↗"),
                },
            )

        st.markdown(f"#### 🔬 Top Senior R&D Lab Heads & Budget Influencers ({dm_company_name})")
        if not df_inf.empty:
            st.dataframe(
                df_inf,
                use_container_width=True,
                hide_index=True,
                height=360,
                column_config={
                    "LinkedIn Lookup": st.column_config.LinkColumn("LinkedIn", display_text="Find on LinkedIn ↗"),
                    "OpenAlex Profile": st.column_config.LinkColumn("OpenAlex", display_text="View Profile ↗"),
                },
            )
            st.download_button(
                label=f"⬇️ Download {dm_company_name} R&D Decision-Makers CSV",
                data=df_inf.to_csv(index=False).encode("utf-8"),
                file_name=f"decision_makers_{dm_inst_id}.csv",
                mime="text/csv",
            )
        else:
            st.info("No senior corresponding or last-author leads indexed in recent publications for this organization.")
    else:
        st.info("No corporates matched your sector and search filters.")
    st.stop()


# -----------------------------------------------------------------------------
# PARALLEL CORE DATA FETCHING (FOR ALL SELECTED ORGANIZATIONS)
# -----------------------------------------------------------------------------
def _fetch_core_bundle(clean_name: str, iid: str):
    details = fetch_institution_details(iid, current_api_key)
    df_yr = fetch_yearly_output(iid, year_range, include_children, issn_filter_str, current_api_key)
    oa_dict = fetch_oa_breakdown(iid, year_range, include_children, issn_filter_str, current_api_key)
    return clean_name, iid, details, df_yr, oa_dict


with st.spinner(f"Loading metrics across {len(selected_names)} organization(s)..."):
    core_results = {}
    with ThreadPoolExecutor(max_workers=min(10, len(selected_names))) as pool:
        futures = [
            pool.submit(_fetch_core_bundle, c_name, iid)
            for c_name, iid in selected_ids.items()
        ]
        for fut in as_completed(futures):
            c_name, iid, details, df_yr, oa_dict = fut.result()
            core_results[c_name] = (iid, details, df_yr, oa_dict)

yearly_frames = []
oa_rows = []
summary_rows = []

for clean_name in selected_names:
    iid, details, df_yr, oa_dict = core_results[clean_name]
    period_works = int(df_yr["Works"].sum()) if not df_yr.empty else 0
    oa_count = oa_dict["Open Access"]
    oa_pct = round((oa_count / period_works * 100), 1) if period_works > 0 else 0.0
    stats = details.get("summary_stats") or {}

    if not df_yr.empty:
        df_yr = df_yr.copy()
        df_yr["Institute"] = clean_name
        df_yr["ShortName"] = short_axis_map[clean_name]
        yearly_frames.append(df_yr)

    oa_rows.append(
        {
            "Institute": clean_name,
            "ShortName": short_axis_map[clean_name],
            "Open Access": oa_count,
            "Closed / Toll Access": oa_dict["Closed / Toll Access"],
        }
    )

    summary_rows.append(
        {
            "Organization": clean_name,
            "Category": type_map[clean_name],
            "ShortName": short_axis_map[clean_name],
            "OpenAlex ID": iid,
            "Period Works": period_works,
            "Open Access Works": oa_count,
            "OA Share (%)": oa_pct,
            "All-Time Works": int(details.get("works_count") or 0),
            "All-Time Citations": int(details.get("cited_by_count") or 0),
            "h-index": int(stats.get("h_index") or 0),
            "2-Yr Mean Citedness": round(float(stats.get("2yr_mean_citedness") or 0.0), 2),
        }
    )

df_summary = pd.DataFrame(summary_rows)
df_all_years = pd.concat(yearly_frames, ignore_index=True) if yearly_frames else pd.DataFrame()
df_oa = pd.DataFrame(oa_rows)

total_group_works = int(df_summary["Period Works"].sum())
ranked_live = df_summary.sort_values("Period Works", ascending=False).reset_index(drop=True)

# -----------------------------------------------------------------------------
# ALL SELECTED ORGANIZATIONS KPI CARDS STRIP (SHOWS EVERY SELECTED INSTITUTE)
# -----------------------------------------------------------------------------
st.markdown(
    f"##### 📊 Key Performance Metrics Across All **{len(selected_names)}** Selected Organization(s) "
    f"*(Combined Output: **{total_group_works:,}** works | {year_range[0]}–{year_range[1]})*"
)

cols_per_row = 2 if len(ranked_live) > 1 else 1
for start_i in range(0, len(ranked_live), cols_per_row):
    row_cols = st.columns(cols_per_row)
    for offset in range(cols_per_row):
        idx = start_i + offset
        if idx >= len(ranked_live):
            break
        r = ranked_live.iloc[idx]
        org_n = str(r["Organization"])
        w_cnt = int(r["Period Works"])
        all_w = int(r["All-Time Works"])
        oa_cnt = int(r["Open Access Works"])
        oa_pct = float(r["OA Share (%)"])
        h_idx = int(r["h-index"])
        cites_2yr = float(r["2-Yr Mean Citedness"])
        share_p = round((w_cnt / total_group_works * 100), 1) if total_group_works > 0 else 0.0
        is_focus = (org_n == target_short) and (len(ranked_live) > 1)
        card_class = "org-kpi-card focus-card" if is_focus else "org-kpi-card"

        card_html = f"""
        <div class="{card_class}">
            <div class="org-kpi-header">
                <span class="org-kpi-title">{html.escape(org_n)}</span>
                <span class="org-kpi-rank">Rank #{idx+1} of {len(ranked_live)} • {html.escape(str(r['Category']))}</span>
            </div>
            <div class="org-kpi-grid">
                <div>
                    <div class="org-kpi-item-lbl">Output ({year_range[0]}–{year_range[1]})</div>
                    <div class="org-kpi-item-val">{w_cnt:,}</div>
                    <div class="org-kpi-item-sub">All-time: {all_w:,}</div>
                </div>
                <div>
                    <div class="org-kpi-item-lbl">Cohort Share</div>
                    <div class="org-kpi-item-val">{share_p}%</div>
                    <div class="org-kpi-item-sub">of {total_group_works:,} total</div>
                </div>
                <div>
                    <div class="org-kpi-item-lbl">Open Access</div>
                    <div class="org-kpi-item-val">{oa_pct}%</div>
                    <div class="org-kpi-item-sub">{oa_cnt:,} OA works</div>
                </div>
                <div>
                    <div class="org-kpi-item-lbl">h-index / Impact</div>
                    <div class="org-kpi-item-val">{h_idx}</div>
                    <div class="org-kpi-item-sub">{cites_2yr} cites/paper</div>
                </div>
            </div>
        </div>
        """
        row_cols[offset].markdown(card_html, unsafe_allow_html=True)

st.divider()

# =============================================================================
# VIEW 1: SHARE & TRENDS
# =============================================================================
if active_view == "📈 Share & Trends":
    c_left, c_right = st.columns([1.05, 1.35])

    with c_left:
        st.subheader("🥧 Share of Research Output")
        if total_group_works > 0:
            pull_values = [0.07 if inst == target_short else 0.0 for inst in df_summary["Organization"]]
            fig_pie = px.pie(
                df_summary,
                names="ShortName",
                values="Period Works",
                hole=0.42,
                color_discrete_sequence=CHART_COLORS,
                custom_data=["Organization", "Category"],
            )
            fig_pie.update_traces(
                pull=pull_values,
                textposition="inside",
                textinfo="percent",
                insidetextorientation="horizontal",
                hovertemplate="<b>%{customdata[0]}</b> (%{customdata[1]})<br>Publications: %{value:,}<br>Share: %{percent}<extra></extra>",
            )
            fig_pie.update_layout(
                uniformtext_minsize=10,
                uniformtext_mode="hide",
                showlegend=True,
                legend=dict(
                    orientation="v",
                    yanchor="middle",
                    y=0.5,
                    xanchor="left",
                    x=1.02,
                    font=dict(size=11),
                ),
                margin=dict(t=20, b=20, l=10, r=10),
                height=430,
            )
            st.plotly_chart(fig_pie, use_container_width=True, config=PLOTLY_CONFIG)
        else:
            st.info("No works found for the selected filters.")

    with c_right:
        st.subheader("📉 Year-over-Year Publication Trajectory")
        if not df_all_years.empty:
            num_years = year_range[1] - year_range[0] + 1
            fig_line = px.line(
                df_all_years,
                x="Year",
                y="Works",
                color="ShortName",
                markers=num_years <= 25,
                color_discrete_sequence=CHART_COLORS,
                custom_data=["Institute"],
            )
            fig_line.update_traces(
                line=dict(width=2.6),
                marker=dict(size=6),
                hovertemplate="<b>%{customdata[0]}</b><br>Year: %{x}<br>Works: %{y:,}<extra></extra>",
            )
            fig_line.update_layout(
                xaxis=dict(dtick=1 if num_years <= 16 else (2 if num_years <= 35 else 5)),
                yaxis_title="Publications Count",
                legend=dict(
                    title="",
                    orientation="h",
                    yanchor="top",
                    y=-0.18,
                    xanchor="center",
                    x=0.5,
                    font=dict(size=11),
                ),
                margin=dict(t=20, b=90, l=10, r=10),
                height=430,
                hovermode="closest",
            )
            st.plotly_chart(fig_line, use_container_width=True, config=PLOTLY_CONFIG)
        else:
            st.info("Insufficient yearly data to plot trend lines.")

    c_oa, c_tbl = st.columns([1.05, 1.35])
    with c_oa:
        st.subheader("🔓 Open Access vs. Subscription Mix")
        if not df_oa.empty:
            df_oa_melt = df_oa.melt(
                id_vars=["Institute", "ShortName"],
                value_vars=["Open Access", "Closed / Toll Access"],
                var_name="Access Model",
                value_name="Publications",
            )
            fig_oa = px.bar(
                df_oa_melt,
                x="ShortName",
                y="Publications",
                color="Access Model",
                barmode="stack",
                custom_data=["Institute"],
                color_discrete_map={
                    "Open Access": "#10B981",
                    "Closed / Toll Access": "#64748B",
                },
            )
            fig_oa.update_traces(
                hovertemplate="<b>%{customdata[0]}</b><br>%{data.name}: %{y:,}<extra></extra>"
            )
            fig_oa.update_layout(
                xaxis_title="",
                xaxis_tickangle=-30,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                margin=dict(t=40, b=40, l=10, r=10),
                height=380,
            )
            st.plotly_chart(fig_oa, use_container_width=True, config=PLOTLY_CONFIG)

    with c_tbl:
        st.subheader("📋 Executive Summary Scorecard")
        display_summary = df_summary.drop(columns=["OpenAlex ID", "ShortName"]).copy()
        display_summary["Share of Group (%)"] = display_summary["Period Works"].apply(
            lambda w: round((w / total_group_works * 100), 1) if total_group_works > 0 else 0.0
        )
        st.dataframe(display_summary, use_container_width=True, hide_index=True, height=320)
        st.download_button(
            label="⬇️ Download Executive Comparison (CSV)",
            data=display_summary.to_csv(index=False).encode("utf-8"),
            file_name="institutional_benchmarking_summary.csv",
            mime="text/csv",
        )


# =============================================================================
# VIEW 2: SUBJECT COMPARATIVE
# =============================================================================
elif active_view == "🔬 Subject Comparative":
    st.subheader("🔬 Broad Academic & R&D Field Comparison")

    def _fetch_field(clean_name: str, iid: str):
        df_sub = fetch_subject_breakdown(
            iid,
            year_range,
            include_children,
            level="primary_topic.field.id",
            issn_filter_str=issn_filter_str,
            api_key_str=current_api_key,
        )
        if not df_sub.empty:
            df_sub = df_sub.copy()
            df_sub["Institute"] = clean_name
            df_sub["ShortName"] = short_axis_map[clean_name]
        return df_sub

    subject_frames = []
    with st.spinner("Loading subject breakdown across selected organizations..."):
        with ThreadPoolExecutor(max_workers=min(10, len(selected_names))) as pool:
            futures = [pool.submit(_fetch_field, cn, iid) for cn, iid in selected_ids.items()]
            for fut in as_completed(futures):
                res_df = fut.result()
                if not res_df.empty:
                    subject_frames.append(res_df)

    if subject_frames:
        df_fields_all = pd.concat(subject_frames, ignore_index=True)

        top_field_names = (
            df_fields_all.groupby("Subject")["Works"]
            .sum()
            .sort_values(ascending=False)
            .head(14)
            .index.tolist()
        )
        df_top_fields = df_fields_all[df_fields_all["Subject"].isin(top_field_names)]

        default_chart_idx = 0 if len(selected_names) >= 5 else 1
        chart_style = st.radio(
            "Chart Style:",
            options=[
                "🟩 Comparative Matrix Heatmap (Best for 5–10 Organizations)",
                "📊 Grouped Bar Chart (Best for 2–4 Organizations)",
            ],
            index=default_chart_idx,
            horizontal=True,
        )

        if "Heatmap" in chart_style:
            hm_pivot = (
                df_top_fields.pivot_table(
                    index="Subject", columns="ShortName", values="Works", fill_value=0, aggfunc="sum"
                )
                .reindex(top_field_names)
            )
            ordered_short_cols = [short_axis_map[n] for n in selected_names if short_axis_map[n] in hm_pivot.columns]
            hm_pivot = hm_pivot[ordered_short_cols]

            fig_hm = px.imshow(
                hm_pivot,
                text_auto=",",
                aspect="auto",
                color_continuous_scale="Blues",
                labels=dict(x="Organization", y="Research Field", color="Publications"),
            )
            fig_hm.update_layout(
                height=500,
                margin=dict(t=20, b=40, l=10, r=10),
                xaxis_tickangle=-25,
            )
            st.plotly_chart(fig_hm, use_container_width=True, config=PLOTLY_CONFIG)
        else:
            fig_sub_bar = px.bar(
                df_top_fields,
                x="Subject",
                y="Works",
                color="ShortName",
                barmode="group",
                color_discrete_sequence=CHART_COLORS,
                custom_data=["Institute"],
            )
            fig_sub_bar.update_traces(
                hovertemplate="<b>%{customdata[0]}</b><br>Field: %{x}<br>Works: %{y:,}<extra></extra>"
            )
            fig_sub_bar.update_layout(
                xaxis_title="",
                yaxis_title="Publications",
                xaxis_tickangle=-25,
                legend=dict(
                    title="",
                    orientation="h",
                    yanchor="top",
                    y=-0.25,
                    xanchor="center",
                    x=0.5,
                ),
                height=480,
                margin=dict(t=20, b=110),
            )
            st.plotly_chart(fig_sub_bar, use_container_width=True, config=PLOTLY_CONFIG)

        pivot_fields = (
            df_fields_all.pivot_table(
                index="Subject", columns="Institute", values="Works", fill_value=0, aggfunc="sum"
            )
            .reset_index()
        )
        clean_selected_order = [n for n in selected_names if n in pivot_fields.columns]
        pivot_fields = pivot_fields[["Subject"] + clean_selected_order]
        pivot_fields["Group Total"] = pivot_fields[clean_selected_order].sum(axis=1)
        if target_short in pivot_fields.columns:
            pivot_fields[f"{short_axis_map[target_short]} Share (%)"] = (
                pivot_fields[target_short] / pivot_fields["Group Total"] * 100
            ).round(1)
        pivot_fields = pivot_fields.sort_values("Group Total", ascending=False)

        col_s1, col_s2 = st.columns([1.4, 1.0])
        with col_s1:
            st.markdown("#### 📊 Complete Field-by-Field Matrix & Share")
            st.dataframe(pivot_fields, use_container_width=True, hide_index=True, height=380)
            st.download_button(
                label="⬇️ Download Subject Matrix (CSV)",
                data=pivot_fields.to_csv(index=False).encode("utf-8"),
                file_name="subject_wise_comparative.csv",
                mime="text/csv",
            )

        with col_s2:
            st.markdown(f"#### 🎯 {short_axis_map[target_short]} Subject Mix")
            df_target_fields = df_fields_all[df_fields_all["Institute"] == target_short].sort_values(
                "Works", ascending=False
            )
            if not df_target_fields.empty:
                fig_target_pie = px.pie(
                    df_target_fields.head(10),
                    names="Subject",
                    values="Works",
                    hole=0.38,
                    color_discrete_sequence=px.colors.qualitative.Prism,
                )
                fig_target_pie.update_traces(
                    textposition="inside",
                    textinfo="percent",
                    insidetextorientation="horizontal",
                )
                fig_target_pie.update_layout(
                    uniformtext_minsize=10,
                    uniformtext_mode="hide",
                    showlegend=True,
                    legend=dict(font=dict(size=10)),
                    height=380,
                    margin=dict(t=10, b=10, l=10, r=10),
                )
                st.plotly_chart(fig_target_pie, use_container_width=True, config=PLOTLY_CONFIG)

        st.divider()
        st.subheader("🔎 Drill-Down by Specific Field (Subfield Level)")
        field_map = (
            df_fields_all[["Subject", "Subject_ID"]]
            .drop_duplicates()
            .set_index("Subject")["Subject_ID"]
            .to_dict()
        )
        chosen_field = st.selectbox("Select a Field to inspect Subfields:", list(field_map.keys()))
        if chosen_field:
            chosen_fid = field_map[chosen_field]

            def _fetch_subfield(clean_name: str, iid: str):
                df_sf = fetch_subject_breakdown(
                    iid,
                    year_range,
                    include_children,
                    level="primary_topic.subfield.id",
                    field_id_filter=chosen_fid,
                    issn_filter_str=issn_filter_str,
                    api_key_str=current_api_key,
                )
                if not df_sf.empty:
                    df_sf = df_sf.copy()
                    df_sf["Institute"] = clean_name
                    df_sf["ShortName"] = short_axis_map[clean_name]
                return df_sf

            sub_drill_frames = []
            with ThreadPoolExecutor(max_workers=min(10, len(selected_names))) as pool:
                futures = [pool.submit(_fetch_subfield, cn, iid) for cn, iid in selected_ids.items()]
                for fut in as_completed(futures):
                    res_df = fut.result()
                    if not res_df.empty:
                        sub_drill_frames.append(res_df)

            if sub_drill_frames:
                df_sf_all = pd.concat(sub_drill_frames, ignore_index=True)
                top_sf = (
                    df_sf_all.groupby("Subject")["Works"]
                    .sum()
                    .sort_values(ascending=False)
                    .head(10)
                    .index.tolist()
                )
                fig_sf = px.bar(
                    df_sf_all[df_sf_all["Subject"].isin(top_sf)],
                    x="Works",
                    y="Subject",
                    color="ShortName",
                    orientation="h",
                    barmode="group",
                    color_discrete_sequence=CHART_COLORS,
                    custom_data=["Institute"],
                )
                fig_sf.update_traces(
                    hovertemplate="<b>%{customdata[0]}</b><br>Subfield: %{y}<br>Works: %{x:,}<extra></extra>"
                )
                fig_sf.update_layout(
                    yaxis=dict(autorange="reversed", title=""),
                    xaxis_title="Publications",
                    height=460,
                    legend=dict(
                        title="",
                        orientation="h",
                        yanchor="top",
                        y=-0.15,
                        xanchor="center",
                        x=0.5,
                    ),
                    margin=dict(t=20, b=90),
                )
                st.plotly_chart(fig_sf, use_container_width=True, config=PLOTLY_CONFIG)
    else:
        st.warning("No subject metadata returned for the current filters.")


# =============================================================================
# VIEW 3: JOURNALS, PUBLISHERS & CATALOG FIT
# =============================================================================
elif active_view == "📚 Journals & Publishers":
    st.subheader(f"📚 Where Researchers Publish & Publisher Share ({target_short})")
    st.caption(
        "Helps sales & product teams identify which exact journals, book series, and publishers dominate an account—and match them against your uploaded Catalog ISSNs."
    )

    def _fetch_vp(clean_name: str, iid: str):
        df_v, df_p = fetch_top_venues_and_publishers(
            iid, year_range, include_children, issn_filter_str, api_key_str=current_api_key
        )
        if not df_p.empty:
            df_p = df_p.copy()
            df_p["Institute"] = clean_name
            df_p["ShortName"] = short_axis_map[clean_name]
        return clean_name, df_v, df_p

    with st.spinner("Analyzing top journals, book series, and publisher share..."):
        vp_results = {}
        pub_frames = []
        with ThreadPoolExecutor(max_workers=min(10, len(selected_names))) as pool:
            futures = [pool.submit(_fetch_vp, cn, iid) for cn, iid in selected_ids.items()]
            for fut in as_completed(futures):
                cn, df_v, df_p = fut.result()
                vp_results[cn] = df_v
                if not df_p.empty:
                    pub_frames.append(df_p)

    col_vp1, col_vp2 = st.columns([1.05, 1.15])
    with col_vp1:
        st.markdown("#### 🏢 Top Publishers Across Selected Organizations")
        if pub_frames:
            df_pubs_all = pd.concat(pub_frames, ignore_index=True)
            top10_p = (
                df_pubs_all.groupby("Publisher")["Works"]
                .sum()
                .sort_values(ascending=False)
                .head(10)
                .index.tolist()
            )
            fig_pub_live = px.bar(
                df_pubs_all[df_pubs_all["Publisher"].isin(top10_p)],
                x="Works",
                y="Publisher",
                color="ShortName",
                orientation="h",
                barmode="group" if len(selected_names) <= 4 else "stack",
                color_discrete_sequence=CHART_COLORS,
                custom_data=["Institute"],
            )
            fig_pub_live.update_traces(
                hovertemplate="<b>%{customdata[0]}</b><br>Publisher: %{y}<br>Works: %{x:,}<extra></extra>"
            )
            fig_pub_live.update_layout(
                yaxis=dict(autorange="reversed", title="", automargin=True),
                xaxis_title="Publications",
                height=440,
                legend=dict(title="", orientation="h", yanchor="top", y=-0.18, xanchor="center", x=0.5),
                margin=dict(t=20, b=85, l=10, r=15),
            )
            st.plotly_chart(fig_pub_live, use_container_width=True, config=PLOTLY_CONFIG)
        else:
            st.info("No publisher metadata returned.")

    with col_vp2:
        st.markdown(f"#### 📖 Top 25 Publishing Venues at {short_axis_map[target_short]}")
        df_target_venues = vp_results.get(target_short, pd.DataFrame()).copy()
        if not df_target_venues.empty:
            def _check_fit(row):
                v_issns = set(row.get("All_ISSNs") or [])
                if row.get("ISSN") and row["ISSN"] != "—":
                    v_issns.add(str(row["ISSN"]).upper())
                if not catalog_issn_set:
                    return "Upload Catalog ISSNs"
                return "✅ In Your Catalog" if (v_issns & catalog_issn_set) else "Prospect / Whitespace"

            df_target_venues["Catalog Fit"] = df_target_venues.apply(_check_fit, axis=1)
            if catalog_issn_set:
                match_cnt = int((df_target_venues["Catalog Fit"] == "✅ In Your Catalog").sum())
                st.success(
                    f"Catalog Match: **{match_cnt} of Top {len(df_target_venues)}** venues at {target_short} match your uploaded ISSNs."
                )

            disp_venues = df_target_venues.drop(columns=["Source_ID", "All_ISSNs"])
            st.dataframe(disp_venues, use_container_width=True, hide_index=True, height=390)
            st.download_button(
                label=f"⬇️ Download Top Venues & Catalog Fit ({short_axis_map[target_short]}) CSV",
                data=disp_venues.to_csv(index=False).encode("utf-8"),
                file_name=f"top_venues_{selected_ids[target_short]}.csv",
                mime="text/csv",
            )
        else:
            st.info("No publishing venue records returned for this organization.")


# =============================================================================
# VIEW 4: TOP RESEARCHERS DIRECTORY (50 / 100 / 200 / 500 + EMAILS)
# =============================================================================
elif active_view == "🎓 Top Researchers":
    st.subheader("🎓 Top Affiliated Researchers Leaderboard")
    a_col1, a_col2, a_col3, a_col4 = st.columns([1.25, 0.95, 0.75, 1.05])

    with a_col1:
        author_inst_clean = st.selectbox(
            "Select Organization:",
            options=selected_names,
            index=0,
        )
    with a_col2:
        rank_by = st.selectbox(
            "Rank Researchers By:",
            options=[
                "h-index (Highest First)",
                "Total Citations (Highest First)",
                "Total Works (Highest First)",
            ],
        )
        sort_param = {
            "h-index (Highest First)": "summary_stats.h_index:desc",
            "Total Citations (Highest First)": "cited_by_count:desc",
            "Total Works (Highest First)": "works_count:desc",
        }[rank_by]

    with a_col3:
        author_limit = st.selectbox(
            "Number of Researchers:",
            options=[50, 100, 200, 500],
            index=1,
        )

    with a_col4:
        df_single_fields = fetch_subject_breakdown(
            selected_ids[author_inst_clean],
            year_range,
            include_children,
            level="primary_topic.field.id",
            issn_filter_str=issn_filter_str,
            api_key_str=current_api_key,
        )
        field_filter_options = {"All Subjects / Departments": ""}
        if not df_single_fields.empty:
            for _, r in df_single_fields.sort_values("Works", ascending=False).iterrows():
                field_filter_options[r["Subject"]] = r["Subject_ID"]

        selected_author_field = st.selectbox(
            "Filter by Subject:",
            options=list(field_filter_options.keys()),
        )

    scan_emails_now = st.checkbox(
        "📧 Extract corresponding-author emails from recent publications",
        value=(author_limit <= 100),
        help="Automatically enabled for Top 50 & 100. For Top 200–500, check this box if you want to scan publication metadata for emails.",
    )

    author_inst_id = selected_ids[author_inst_clean]
    author_field_id = field_filter_options[selected_author_field]

    spinner_msg = (
        f"Loading Top {author_limit} researchers & scanning publication metadata for emails ({author_inst_clean})..."
        if scan_emails_now
        else f"Loading Top {author_limit} researchers for {author_inst_clean}..."
    )

    with st.spinner(spinner_msg):
        df_authors = fetch_top_authors(
            author_inst_id,
            inst_display_name=author_inst_clean,
            sort_metric=sort_param,
            topic_field_id=author_field_id,
            limit=author_limit,
            extract_emails=scan_emails_now,
            api_key_str=current_api_key,
        )

    if not df_authors.empty:
        top15 = df_authors.head(15)
        metric_col = (
            "h-index"
            if "h-index" in rank_by
            else ("Total Citations" if "Citations" in rank_by else "Total Works")
        )
        fig_authors = px.bar(
            top15,
            x=metric_col,
            y="Author Name",
            orientation="h",
            color="Total Citations",
            color_continuous_scale="Blues",
            text=metric_col,
            hover_data=[
                "Email (from Publications)",
                "h-index",
                "i10-index",
                "Total Works",
                "Total Citations",
                "Top Research Topics",
            ],
        )
        fig_authors.update_traces(textposition="outside")
        fig_authors.update_layout(
            title=f"Top 15 Researchers at {author_inst_clean} ({rank_by})",
            yaxis=dict(autorange="reversed", title=""),
            height=460,
            margin=dict(t=45, b=20, l=10, r=40),
        )
        st.plotly_chart(fig_authors, use_container_width=True, config=PLOTLY_CONFIG)

        if scan_emails_now:
            emails_found_count = int((df_authors["Email (from Publications)"] != "—").sum())
            email_subtitle = f"*(Extracted {emails_found_count} corresponding emails from published affiliation metadata)*"
        else:
            email_subtitle = "*(Email scan paused for fast loading — tick the checkbox above to extract emails)*"

        st.markdown(f"#### 📋 Complete Top {len(df_authors)} Researchers Directory {email_subtitle}")
        st.dataframe(
            df_authors,
            use_container_width=True,
            hide_index=True,
            height=540,
            column_config={
                "ORCID": st.column_config.LinkColumn(
                    "ORCID", display_text="ORCID ↗"
                ),
                "Faculty Lookup": st.column_config.LinkColumn(
                    "Directory Search", display_text="Find Email ↗"
                ),
                "OpenAlex Profile": st.column_config.LinkColumn(
                    "OpenAlex Profile", display_text="View Profile ↗"
                ),
            },
        )
        st.download_button(
            label=f"⬇️ Download Top {len(df_authors)} Researchers ({author_inst_clean}) CSV",
            data=df_authors.to_csv(index=False).encode("utf-8"),
            file_name=f"top_{len(df_authors)}_authors_{author_inst_id}.csv",
            mime="text/csv",
        )
    else:
        st.info("No authors found for this organization and subject combination.")


# =============================================================================
# VIEW 5: COMPREHENSIVE EXECUTIVE SALES VISIT BRIEFING REPORT
# =============================================================================
elif active_view == "📄 Sales Visit Report":
    st.subheader("📄 Comprehensive Executive Visit Briefing Dossier")
    st.caption(
        "Combines all active filters, multi-organization KPI snapshots, 6 interactive/printable charts, complete subject-wise bifurcation, subfield drill-down, top publishers & publishing venues (with Catalog Match), and peer scorecard—without individual researcher names."
    )

    rep_col1, rep_col2 = st.columns(2)
    with rep_col1:
        prepared_by_input = st.text_input(
            "Prepared By (Your Name / Organization):",
            value="Institutional Outreach & Research Intelligence Team",
        )
    with rep_col2:
        visit_purpose_input = st.text_input(
            "Meeting / Visit Subtitle:",
            value="Executive Research Benchmarking & Institutional Engagement Briefing",
        )

    def _fetch_field_for_rep(clean_name: str, iid: str):
        df_sub = fetch_subject_breakdown(
            iid,
            year_range,
            include_children,
            level="primary_topic.field.id",
            issn_filter_str=issn_filter_str,
            api_key_str=current_api_key,
        )
        if not df_sub.empty:
            df_sub = df_sub.copy()
            df_sub["Institute"] = clean_name
            df_sub["ShortName"] = short_axis_map[clean_name]
        return df_sub

    with st.spinner("Loading subject bifurcation & multi-filter options for briefing report..."):
        rep_subject_frames = []
        with ThreadPoolExecutor(max_workers=min(10, len(selected_names))) as pool:
            futures = [pool.submit(_fetch_field_for_rep, cn, iid) for cn, iid in selected_ids.items()]
            for fut in as_completed(futures):
                res_df = fut.result()
                if not res_df.empty:
                    rep_subject_frames.append(res_df)
        df_rep_fields_raw = pd.concat(rep_subject_frames, ignore_index=True) if rep_subject_frames else pd.DataFrame()

    available_field_map = {}
    if not df_rep_fields_raw.empty:
        top_fields_sorted = (
            df_rep_fields_raw.groupby(["Subject", "Subject_ID"])["Works"]
            .sum()
            .reset_index()
            .sort_values("Works", ascending=False)
        )
        for _, frow in top_fields_sorted.iterrows():
            available_field_map[str(frow["Subject"])] = str(frow["Subject_ID"])

    with st.expander("🎛️ Multi-Filter Controls for This Report (Orgs, Research Fields, Subfield Drill-Down & Sort)", expanded=True):
        mf1, mf2 = st.columns([1.2, 1.0])
        with mf1:
            rep_selected_orgs = st.multiselect(
                "Organizations Included in Report:",
                options=selected_names,
                default=selected_names,
            )
        with mf2:
            rep_sort_by = st.selectbox(
                "Sort Organizations & Scorecard By:",
                options=[
                    "Filtered Works (Highest First)",
                    "Open Access Share % (Highest First)",
                    "Institutional h-index (Highest First)",
                    "Alphabetical (A–Z)",
                ],
            )

        mf3, mf4 = st.columns([1.2, 1.0])
        with mf3:
            rep_field_scope = st.selectbox(
                "Restrict Report Metrics to Specific Research Field:",
                options=["All Research Fields (Full Institutional Portfolio)"] + list(available_field_map.keys()),
                index=0,
                help="Select a specific research field to recalculate output, YoY trends, OA %, publisher share, and subfield breakdown exclusively for that field.",
            )
        with mf4:
            default_drill_idx = 0
            if rep_field_scope != "All Research Fields (Full Institutional Portfolio)" and rep_field_scope in available_field_map:
                default_drill_idx = list(available_field_map.keys()).index(rep_field_scope)
            rep_drill_field = st.selectbox(
                "Subfield Drill-Down Subject:",
                options=list(available_field_map.keys()) if available_field_map else ["All Fields"],
                index=default_drill_idx,
            )

    if not rep_selected_orgs:
        st.warning("Please keep at least one organization selected in the report filter above.")
        st.stop()

    active_field_id = (
        available_field_map.get(rep_field_scope, "")
        if rep_field_scope != "All Research Fields (Full Institutional Portfolio)"
        else ""
    )

    with st.spinner("Generating multi-filter charts, subject-wise bifurcation, publisher mix & executive report..."):
        if active_field_id:
            def _fetch_filtered_bundle(clean_name: str, iid: str):
                details = fetch_institution_details(iid, current_api_key)
                df_yr = fetch_yearly_output(
                    iid, year_range, include_children, issn_filter_str, current_api_key, field_id_filter=active_field_id
                )
                oa_dict = fetch_oa_breakdown(
                    iid, year_range, include_children, issn_filter_str, current_api_key, field_id_filter=active_field_id
                )
                return clean_name, iid, details, df_yr, oa_dict

            filt_results = {}
            with ThreadPoolExecutor(max_workers=min(10, len(rep_selected_orgs))) as pool:
                futures = [
                    pool.submit(_fetch_filtered_bundle, cn, selected_ids[cn])
                    for cn in rep_selected_orgs
                ]
                for fut in as_completed(futures):
                    cn, iid, details, df_yr, oa_dict = fut.result()
                    filt_results[cn] = (iid, details, df_yr, oa_dict)

            rep_yr_frames = []
            rep_oa_rows = []
            rep_sum_rows = []
            for cn in rep_selected_orgs:
                iid, details, df_yr, oa_dict = filt_results[cn]
                p_works = int(df_yr["Works"].sum()) if not df_yr.empty else 0
                oa_c = oa_dict["Open Access"]
                oa_p = round((oa_c / p_works * 100), 1) if p_works > 0 else 0.0
                stats = details.get("summary_stats") or {}
                if not df_yr.empty:
                    df_yr = df_yr.copy()
                    df_yr["Institute"] = cn
                    df_yr["ShortName"] = short_axis_map[cn]
                    rep_yr_frames.append(df_yr)
                rep_oa_rows.append(
                    {
                        "Institute": cn,
                        "ShortName": short_axis_map[cn],
                        "Open Access": oa_c,
                        "Closed / Toll Access": oa_dict["Closed / Toll Access"],
                    }
                )
                rep_sum_rows.append(
                    {
                        "Organization": cn,
                        "Category": type_map[cn],
                        "ShortName": short_axis_map[cn],
                        "OpenAlex ID": iid,
                        "Period Works": p_works,
                        "Open Access Works": oa_c,
                        "OA Share (%)": oa_p,
                        "All-Time Works": int(details.get("works_count") or 0),
                        "All-Time Citations": int(details.get("cited_by_count") or 0),
                        "h-index": int(stats.get("h_index") or 0),
                        "2-Yr Mean Citedness": round(float(stats.get("2yr_mean_citedness") or 0.0), 2),
                    }
                )
            df_rep_summary = pd.DataFrame(rep_sum_rows)
            df_rep_years = pd.concat(rep_yr_frames, ignore_index=True) if rep_yr_frames else pd.DataFrame()
            df_rep_oa = pd.DataFrame(rep_oa_rows)
            df_rep_fields = (
                df_rep_fields_raw[
                    (df_rep_fields_raw["Institute"].isin(rep_selected_orgs))
                    & (df_rep_fields_raw["Subject"] == rep_field_scope)
                ].copy()
                if not df_rep_fields_raw.empty
                else pd.DataFrame()
            )
        else:
            df_rep_summary = df_summary[df_summary["Organization"].isin(rep_selected_orgs)].copy()
            df_rep_years = (
                df_all_years[df_all_years["Institute"].isin(rep_selected_orgs)].copy()
                if not df_all_years.empty
                else pd.DataFrame()
            )
            df_rep_oa = df_oa[df_oa["Institute"].isin(rep_selected_orgs)].copy()
            df_rep_fields = (
                df_rep_fields_raw[df_rep_fields_raw["Institute"].isin(rep_selected_orgs)].copy()
                if not df_rep_fields_raw.empty
                else pd.DataFrame()
            )

        if rep_sort_by.startswith("Filtered Works"):
            df_rep_summary = df_rep_summary.sort_values("Period Works", ascending=False).reset_index(drop=True)
        elif rep_sort_by.startswith("Open Access"):
            df_rep_summary = df_rep_summary.sort_values("OA Share (%)", ascending=False).reset_index(drop=True)
        elif rep_sort_by.startswith("Institutional h-index"):
            df_rep_summary = df_rep_summary.sort_values("h-index", ascending=False).reset_index(drop=True)
        else:
            df_rep_summary = df_rep_summary.sort_values("Organization", ascending=True).reset_index(drop=True)

        rep_total_works = int(df_rep_summary["Period Works"].sum())

        drill_fid = available_field_map.get(rep_drill_field, "")
        df_rep_subfields = pd.DataFrame()
        if drill_fid:
            def _fetch_rep_sf(clean_name: str, iid: str):
                df_sf = fetch_subject_breakdown(
                    iid,
                    year_range,
                    include_children,
                    level="primary_topic.subfield.id",
                    field_id_filter=drill_fid,
                    issn_filter_str=issn_filter_str,
                    api_key_str=current_api_key,
                )
                if not df_sf.empty:
                    df_sf = df_sf.copy()
                    df_sf["Institute"] = clean_name
                    df_sf["ShortName"] = short_axis_map[clean_name]
                return df_sf

            sf_frames = []
            with ThreadPoolExecutor(max_workers=min(10, len(rep_selected_orgs))) as pool:
                futures = [pool.submit(_fetch_rep_sf, cn, selected_ids[cn]) for cn in rep_selected_orgs]
                for fut in as_completed(futures):
                    res_sf = fut.result()
                    if not res_sf.empty:
                        sf_frames.append(res_sf)
            df_rep_subfields = pd.concat(sf_frames, ignore_index=True) if sf_frames else pd.DataFrame()

        effective_target = target_short if target_short in rep_selected_orgs else rep_selected_orgs[0]

        def _fetch_rep_vp(clean_name: str, iid: str):
            df_v, df_p = fetch_top_venues_and_publishers(
                iid,
                year_range,
                include_children,
                issn_filter_str,
                field_id_filter=active_field_id,
                api_key_str=current_api_key,
            )
            if not df_p.empty:
                df_p = df_p.copy()
                df_p["Institute"] = clean_name
                df_p["ShortName"] = short_axis_map[clean_name]
            return clean_name, df_v, df_p

        rep_pub_frames = []
        rep_target_venues = pd.DataFrame()
        with ThreadPoolExecutor(max_workers=min(10, len(rep_selected_orgs))) as pool:
            futures = [pool.submit(_fetch_rep_vp, cn, selected_ids[cn]) for cn in rep_selected_orgs]
            for fut in as_completed(futures):
                cn, df_v, df_p = fut.result()
                if cn == effective_target:
                    rep_target_venues = df_v
                if not df_p.empty:
                    rep_pub_frames.append(df_p)
        df_rep_pubs_all = pd.concat(rep_pub_frames, ignore_index=True) if rep_pub_frames else pd.DataFrame()

        active_filters_list = [
            f"Sector Filter: {selected_category_label.split('(')[0].strip()}",
            f"Years: {year_range[0]}–{year_range[1]}",
            f"ROR Lineage: {'Included' if include_children else 'Parent Only'}",
            f"Domain Scope: {rep_field_scope if active_field_id else 'All Fields'}",
        ]
        if selected_corp_sector != "All Corporate Sectors":
            active_filters_list.append(f"Corp Sector: {selected_corp_sector}")
        if issn_filter_str:
            active_filters_list.append(f"Journal Filter: {len(issn_filter_str.split('|'))} Scopus/WoS ISSNs")
        if catalog_issn_set:
            active_filters_list.append(f"Catalog Fit: {len(catalog_issn_set):,} ISSNs")

        report_html_str = build_executive_visit_report_html(
            selected_names=rep_selected_orgs,
            target_org=effective_target,
            df_summary=df_rep_summary,
            df_all_years=df_rep_years,
            df_oa=df_rep_oa,
            df_fields_all=df_rep_fields,
            df_subfields_all=df_rep_subfields,
            df_venues_target=rep_target_venues,
            df_publishers_all=df_rep_pubs_all,
            catalog_issn_set=catalog_issn_set,
            drilldown_field_name=rep_drill_field,
            year_range=year_range,
            total_group_works=rep_total_works,
            active_filters_summary=active_filters_list,
            prepared_by=prepared_by_input.strip() or "Research Intelligence Team",
            visit_purpose=visit_purpose_input.strip() or "Executive Research Benchmarking Briefing",
        )

    safe_slug = re.sub(r"[^A-Za-z0-9]+", "_", effective_target).strip("_")[:40]
    st.download_button(
        label=f"📥 Download Complete Executive Briefing Report ({len(rep_selected_orgs)} Org(s) — Print / PDF Ready)",
        data=report_html_str.encode("utf-8"),
        file_name=f"Executive_Research_Briefing_{safe_slug}.html",
        mime="text/html",
        type="primary",
    )

    st.markdown("#### 👁️ Live Interactive Report Preview")
    st.components.v1.html(report_html_str, height=960, scrolling=True)


# =============================================================================
# VIEW 6: STRATEGIC R&D FOCUS & COMMERCIAL BETS REPORT (WITH DECISION-MAKERS)
# =============================================================================
elif active_view == "🚀 Strategic R&D Focus":
    st.subheader(f"🚀 Strategic R&D Focus, Commercial Signals & Decision-Makers: {target_short}")
    st.caption(
        "Dedicated intelligence report tracking where an organization is actively focusing its R&D—using OpenAlex's 4,516-topic velocity (earlier vs. recent years), supporting DOI citations, acknowledged grant funding agencies, external partners, and key R&D decision-makers / content buyers."
    )

    rd_col1, rd_col2, rd_col3 = st.columns([1.05, 1.0, 1.05])
    with rd_col1:
        rd_org = st.selectbox(
            "Select Target Organization to Analyze:",
            options=selected_names,
            index=selected_names.index(target_short) if target_short in selected_names else 0,
        )

    rd_inst_id = selected_ids[rd_org]
    rd_is_corp = raw_type_map.get(rd_org, "") == "company"

    with rd_col2:
        df_rd_fields = fetch_subject_breakdown(
            rd_inst_id,
            year_range,
            include_children,
            level="primary_topic.field.id",
            issn_filter_str=issn_filter_str,
            api_key_str=current_api_key,
        )
        rd_field_opts = {"All Research Fields (Full Portfolio)": ""}
        if not df_rd_fields.empty:
            for _, fr in df_rd_fields.sort_values("Works", ascending=False).iterrows():
                rd_field_opts[str(fr["Subject"])] = str(fr["Subject_ID"])

        rd_field_choice = st.selectbox(
            "Filter Niche Topics by Broad Field:",
            options=list(rd_field_opts.keys()),
            index=0,
        )

    with rd_col3:
        rd_prepared_by = st.text_input(
            "Prepared By (Report Header):",
            value="Strategic Research Intelligence & Product Advisory Team",
        )

    rd_field_id = rd_field_opts[rd_field_choice]

    with st.spinner(f"Analyzing niche topic acceleration, supporting references, funders, partners & decision-makers for {rd_org}..."):
        rd_details = fetch_institution_details(rd_inst_id, current_api_key)
        rd_bundle = fetch_strategic_rd_intelligence(
            rd_inst_id,
            year_range,
            include_children,
            issn_filter_str=issn_filter_str,
            field_id_filter=rd_field_id,
            api_key_str=current_api_key,
        )
        rd_buyer_bundle = fetch_decision_makers_and_influencers(
            inst_id=rd_inst_id,
            org_name=rd_org,
            include_children=include_children,
            is_corporate=rd_is_corp,
            api_key_str=current_api_key,
        )
        rd_report_html = build_strategic_rd_report_html(
            target_org=rd_org,
            target_category=type_map[rd_org],
            target_details=rd_details,
            intel_bundle=rd_bundle,
            buyer_bundle=rd_buyer_bundle,
            year_range=year_range,
            include_children=include_children,
            field_scope_label=rd_field_choice,
            prepared_by=rd_prepared_by.strip() or "Strategic Research Intelligence Team",
        )

    rd_slug = re.sub(r"[^A-Za-z0-9]+", "_", rd_org).strip("_")[:40]
    st.download_button(
        label=f"📥 Download Strategic R&D & Decision-Makers Dossier — {rd_org} (Print / PDF Ready)",
        data=rd_report_html.encode("utf-8"),
        file_name=f"Strategic_RD_Focus_{rd_slug}.html",
        mime="text/html",
        type="primary",
    )

    st.markdown("#### 👁️ Live Strategic R&D & Decision-Makers Intelligence Preview")
    st.components.v1.html(rd_report_html, height=960, scrolling=True)
