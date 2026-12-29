import os
import re
import html
import time
import math
from urllib.parse import quote_plus
from concurrent.futures import ThreadPoolExecutor, as_completed
import xml.etree.ElementTree as ET
import requests
import pandas as pd
import plotly.express as px
import streamlit as st
from report_templates import (
    build_executive_visit_report_html,
    build_strategic_rd_report_html,
)
from news_tracker import render_news_tracker_view
from self_citations import (
    render_institution_self_citation_panel,
    render_author_self_citation_panel,
)

# -----------------------------------------------------------------------------
# PAGE CONFIGURATION & STYLING
# -----------------------------------------------------------------------------
st.set_page_config(
    page_title="iGroup Research Intelligence Portal",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    /* 8. Convert horizontal Analytics View st.radio into clean pill buttons */
    div[data-testid="stRadio"] > div[role="radiogroup"] {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        background-color: #EFF4F9;
        padding: 8px;
        border-radius: 12px;
        border: 1px solid #DDE6F0;
    }

    div[data-testid="stRadio"] > div[role="radiogroup"] > label {
        background-color: #FFFFFF;
        border: 1px solid #CBD5E1;
        border-radius: 8px;
        padding: 8px 14px;
        margin: 0 !important;
        cursor: pointer;
        transition: all 0.16s ease;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    }

    /* Hide the circular radio dot */
    div[data-testid="stRadio"] > div[role="radiogroup"] > label > div:first-child {
        display: none !important;
    }

    /* Label text styling */
    div[data-testid="stRadio"] > div[role="radiogroup"] > label p {
        font-size: 0.88rem !important;
        font-weight: 600 !important;
        color: #334155 !important;
        margin: 0 !important;
    }

    /* Hover state */
    div[data-testid="stRadio"] > div[role="radiogroup"] > label:hover {
        border-color: #0F3D73;
        background-color: #F4F8FD;
    }

    /* Active / selected button state */
    div[data-testid="stRadio"] > div[role="radiogroup"] > label:has(input:checked) {
        background-color: #0F3D73 !important;
        border-color: #0F3D73 !important;
        box-shadow: 0 2px 6px rgba(15, 61, 115, 0.22);
    }
    div[data-testid="stRadio"] > div[role="radiogroup"] > label:has(input:checked) p {
        color: #FFFFFF !important;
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

COUNTRY_OPTIONS = {
    "🇮🇳 India (IN)": ("IN", "India"),
    "🇦🇺 Australia (AU)": ("AU", "Australia"),
    "🇧🇩 Bangladesh (BD)": ("BD", "Bangladesh"),
    "🇧🇹 Bhutan (BT)": ("BT", "Bhutan"),
    "🇰🇭 Cambodia (KH)": ("KH", "Cambodia"),
    "🇨🇳 China (CN)": ("CN", "China"),
    "🇭🇰 Hong Kong (HK)": ("HK", "Hong Kong"),
    "🇮🇩 Indonesia (ID)": ("ID", "Indonesia"),
    "🇯🇵 Japan (JP)": ("JP", "Japan"),
    "🇱🇦 Laos (LA)": ("LA", "Laos"),
    "🇲🇾 Malaysia (MY)": ("MY", "Malaysia"),
    "🇲🇳 Mongolia (MN)": ("MN", "Mongolia"),
    "🇲🇲 Myanmar (MM)": ("MM", "Myanmar"),
    "🇳🇵 Nepal (NP)": ("NP", "Nepal"),
    "🇳🇿 New Zealand (NZ)": ("NZ", "New Zealand"),
    "🇵🇭 Philippines (PH)": ("PH", "Philippines"),
    "🇸🇬 Singapore (SG)": ("SG", "Singapore"),
    "🇰🇷 South Korea (KR)": ("KR", "South Korea"),
    "🇱🇰 Sri Lanka (LK)": ("LK", "Sri Lanka"),
    "🇹🇼 Taiwan (TW)": ("TW", "Taiwan"),
    "🇹🇭 Thailand (TH)": ("TH", "Thailand"),
    "🇻🇳 Vietnam (VN)": ("VN", "Vietnam"),
    "🇦🇪 United Arab Emirates (AE)": ("AE", "United Arab Emirates"),
    "🇸🇦 Saudi Arabia (SA)": ("SA", "Saudi Arabia"),
    "🇬🇧 United Kingdom (GB)": ("GB", "United Kingdom"),
    "🇺🇸 United States (US)": ("US", "United States"),
    "🇩🇪 Germany (DE)": ("DE", "Germany"),
    "🇨🇦 Canada (CA)": ("CA", "Canada"),
}

CATEGORY_OPTIONS = {
    "All Organizations (Academic + Corporate + Labs)": None,
    "🎓 Academic / Education Only": ["education"],
    "🏫 Private / Deemed Universities": "PRIVATE_DEEMED",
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
def fetch_all_active_institutions_by_country(country_code: str = "IN", api_key_str: str = "") -> pd.DataFrame:
    """
    Fetch ALL organizations (Academic, Corporate, Government, Healthcare, etc.)
    in OpenAlex for the selected country_code with >= 1 research work, sorted A -> Z,
    and classify Corporate organizations into primary R&D sectors.
    """
    records = []
    seen_ids = set()
    cc = country_code.strip().upper()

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

        subject_counts = {}
        for t in (item.get("topics") or []):
            f_name = ((t.get("field") or {}).get("display_name") or "").strip()
            if f_name:
                subject_counts[f_name] = subject_counts.get(f_name, 0) + int(t.get("count") or 0)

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
                "subject_counts": subject_counts,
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
                    "filter": f"country_code:{cc},works_count:>0",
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
                    "filter": f"country_code:{cc},works_count:>0",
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
# CITED PUBLISHERS & CONTENT CONSUMPTION (REFERENCED_WORKS ROLL-UP)
# -----------------------------------------------------------------------------
def _resolve_referenced_works_to_publishers_and_venues(
    ref_weight_map: dict,
    api_key_str: str = "",
    max_unique_refs: int = 800,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Resolve weighted OpenAlex cited work IDs (W...) in batches of 100
    to aggregate which Publishers and Journals/Book Series are cited most.
    """
    if not ref_weight_map:
        return pd.DataFrame(), pd.DataFrame()

    sorted_refs = sorted(ref_weight_map.items(), key=lambda x: x[1], reverse=True)[:max_unique_refs]
    top_ref_ids = [r[0] for r in sorted_refs]
    batches = [top_ref_ids[i : i + 100] for i in range(0, len(top_ref_ids), 100)]

    def _fetch_ref_batch(batch_ids: list):
        pipe_str = "|".join(batch_ids)
        return oa_get(
            "/works",
            {
                "filter": f"ids.openalex:{pipe_str}",
                "per_page": 100,
                "select": "id,primary_location",
            },
            api_key_override=api_key_str,
        )

    pub_counts = {}
    venue_counts = {}

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_fetch_ref_batch, b) for b in batches]
        for fut in as_completed(futures):
            res = fut.result()
            for w in res.get("results", []):
                wid = (w.get("id") or "").replace("https://openalex.org/", "")
                weight = ref_weight_map.get(wid, 1)
                src = (w.get("primary_location") or {}).get("source") or {}
                v_name = (src.get("display_name") or "").strip()
                p_name = (src.get("host_organization_name") or "").strip()
                issn_l = src.get("issn_l") or ""
                all_issns = [x.upper() for x in (src.get("issn") or [])]

                if p_name:
                    pub_counts[p_name] = pub_counts.get(p_name, 0) + weight
                elif v_name:
                    pub_counts["Independent / Society / Other"] = pub_counts.get("Independent / Society / Other", 0) + weight

                if v_name:
                    if v_name not in venue_counts:
                        venue_counts[v_name] = {
                            "Cited Journal / Book Series": v_name,
                            "ISSN": issn_l or (all_issns[0] if all_issns else "—"),
                            "All_ISSNs": all_issns,
                            "Publisher": p_name or "Independent / Other",
                            "Citations in Bibliographies": weight,
                        }
                    else:
                        venue_counts[v_name]["Citations in Bibliographies"] += weight

    df_cpubs = pd.DataFrame(
        [{"Publisher": k, "Citations in Bibliographies": v} for k, v in pub_counts.items()]
    )
    if not df_cpubs.empty:
        total_c = max(int(df_cpubs["Citations in Bibliographies"].sum()), 1)
        df_cpubs = df_cpubs.sort_values("Citations in Bibliographies", ascending=False).head(15).reset_index(drop=True)
        df_cpubs["Share of Cited Refs (%)"] = (df_cpubs["Citations in Bibliographies"] / total_c * 100).round(1)

    df_cvenues = pd.DataFrame(list(venue_counts.values()))
    if not df_cvenues.empty:
        df_cvenues = df_cvenues.sort_values("Citations in Bibliographies", ascending=False).head(25).reset_index(drop=True)

    return df_cpubs, df_cvenues


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_cited_publishers_for_institution(
    inst_id: str,
    year_range: tuple,
    include_children: bool,
    issn_filter_str: str = "",
    field_id_filter: str = "",
    sample_size: int = 150,
    api_key_str: str = "",
) -> tuple[pd.DataFrame, pd.DataFrame, int]:
    """
    Analyze an institution's recent bibliographies (referenced_works) to identify
    which publishers and journals its researchers cite/consume most.
    """
    f_str = build_works_filter(inst_id, year_range, include_children, issn_filter_str, field_id_filter)
    data = oa_get(
        "/works",
        {
            "filter": f_str,
            "sort": "publication_year:desc",
            "per_page": min(200, sample_size),
            "select": "id,referenced_works",
        },
        api_key_override=api_key_str,
    )
    works = data.get("results", [])
    ref_weights = {}
    for w in works:
        for rw in w.get("referenced_works") or []:
            rid = rw.replace("https://openalex.org/", "")
            if rid:
                ref_weights[rid] = ref_weights.get(rid, 0) + 1

    df_cpubs, df_cvenues = _resolve_referenced_works_to_publishers_and_venues(
        ref_weights, api_key_str=api_key_str, max_unique_refs=800
    )
    return df_cpubs, df_cvenues, len(works)


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_cited_publishers_for_author(
    author_short_id: str,
    sample_size: int = 80,
    api_key_str: str = "",
) -> tuple[pd.DataFrame, pd.DataFrame, int]:
    """
    Analyze an individual researcher's bibliographies (referenced_works) to reveal
    which publishers and journals that specific scientist reads and cites most.
    """
    data = oa_get(
        "/works",
        {
            "filter": f"authorships.author.id:{author_short_id}",
            "sort": "publication_year:desc",
            "per_page": min(100, sample_size),
            "select": "id,referenced_works",
        },
        api_key_override=api_key_str,
    )
    works = data.get("results", [])
    ref_weights = {}
    for w in works:
        for rw in w.get("referenced_works") or []:
            rid = rw.replace("https://openalex.org/", "")
            if rid:
                ref_weights[rid] = ref_weights.get(rid, 0) + 1

    df_cpubs, df_cvenues = _resolve_referenced_works_to_publishers_and_venues(
        ref_weights, api_key_str=api_key_str, max_unique_refs=600
    )
    return df_cpubs, df_cvenues, len(works)


# -----------------------------------------------------------------------------
# STRATEGIC R&D FOCUS, DATASETS/STANDARDS & SUPPORTING REFERENCES (100% OPENALEX)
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
def fetch_non_journal_rd_artifacts(
    inst_id: str,
    year_range: tuple,
    include_children: bool,
    field_id_filter: str = "",
    api_key_str: str = "",
) -> tuple[pd.DataFrame, int, int]:
    """
    Fetch non-journal R&D artifacts indexed in OpenAlex:
    - Datasets (type:dataset, e.g. DataCite / Zenodo / institutional data repositories)
    - Technical Standards (type:standard, e.g. ISO / IEEE / W3C specifications)
    """
    base_f = build_works_filter(inst_id, year_range, include_children, "", field_id_filter)
    data_ds = oa_get(
        "/works",
        {
            "filter": f"{base_f},type:dataset",
            "sort": "cited_by_count:desc",
            "per_page": 10,
            "select": "id,doi,title,publication_year,cited_by_count,primary_topic",
        },
        api_key_override=api_key_str,
    )
    data_std = oa_get(
        "/works",
        {
            "filter": f"{base_f},type:standard",
            "sort": "cited_by_count:desc",
            "per_page": 10,
            "select": "id,doi,title,publication_year,cited_by_count,primary_topic",
        },
        api_key_override=api_key_str,
    )

    ds_count = int((data_ds.get("meta") or {}).get("count") or 0)
    std_count = int((data_std.get("meta") or {}).get("count") or 0)

    rows = []
    for w in data_std.get("results", []):
        rows.append(
            {
                "Artifact Type": "Technical Standard",
                "Title": (w.get("title") or "Untitled Standard").strip(),
                "Topic": ((w.get("primary_topic") or {}).get("display_name") or "—"),
                "Year": str(w.get("publication_year") or "—"),
                "Citations": int(w.get("cited_by_count") or 0),
                "URL": w.get("doi") or w.get("id") or "",
            }
        )
    for w in data_ds.get("results", []):
        rows.append(
            {
                "Artifact Type": "Research Dataset",
                "Title": (w.get("title") or "Untitled Dataset").strip(),
                "Topic": ((w.get("primary_topic") or {}).get("display_name") or "—"),
                "Year": str(w.get("publication_year") or "—"),
                "Citations": int(w.get("cited_by_count") or 0),
                "URL": w.get("doi") or w.get("id") or "",
            }
        )

    df_art = pd.DataFrame(rows)
    if not df_art.empty:
        df_art = df_art.sort_values(by=["Citations", "Year"], ascending=[False, False]).reset_index(drop=True)
    return df_art, ds_count, std_count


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
    Extracts strategic R&D signals from OpenAlex:
    1. Granular Topic Velocity (comparing earlier half vs recent half across 4,516 topics)
    2. Active Grant Funders & Funding Money Trails (group_by=funders.id)
    3. External R&D Co-Authorship Partners (group_by=authorships.institutions.id)
    4. Top 3 Supporting Reference Papers for each of the Top 10 Surging Topics
    5. Non-Journal R&D Artifacts (Datasets & Technical Standards)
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

    with ThreadPoolExecutor(max_workers=5) as pool:
        fut_early = pool.submit(_get_group, f_early, "primary_topic.id", 150)
        fut_recent = pool.submit(_get_group, f_recent, "primary_topic.id", 150)
        fut_funders = pool.submit(_get_group, f_full, "funders.id", 30)
        fut_partners = pool.submit(_get_group, f_full, "authorships.institutions.id", 40)
        fut_artifacts = pool.submit(
            fetch_non_journal_rd_artifacts, inst_id, year_range, include_children, field_id_filter, api_key_str
        )

        res_early = fut_early.result()
        res_recent = fut_recent.result()
        res_funders = fut_funders.result()
        res_partners = fut_partners.result()
        df_artifacts, ds_cnt, std_cnt = fut_artifacts.result()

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
        "df_artifacts": df_artifacts,
        "datasets_count": ds_cnt,
        "standards_count": std_cnt,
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
                "Author_ID": short_aid,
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
    unique_issns = list(dict.fromkeys([x.upper() for x in found]))[:100]
    return "|".join(unique_issns)


def compact_axis_name(name: str, max_len: int = 24) -> str:
    replacements = [
        ("Indian Institute of Technology ", "IIT "),
        ("National Institute of Technology ", "NIT "),
        ("Indian Institute of Information Technology ", "IIIT "),
        ("Indian Institute of Science Education and Research ", "IISER "),
        ("All India Institute of Medical Sciences ", "AIIMS "),
        ("Indian Institute of Science", "IISc"),
        ("Tata Consultancy Services", "TCS"),
        ("National University of Singapore", "NUS"),
        ("Nanyang Technological University", "NTU"),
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
# SESSION STATE & CALLBACKS FOR CHECKBOX SELECTION (MAX 10)
# -----------------------------------------------------------------------------
if "checked_inst_ids" not in st.session_state:
    st.session_state["checked_inst_ids"] = []
if "active_country_code" not in st.session_state:
    st.session_state["active_country_code"] = "IN"


@st.cache_data(ttl=3600, show_spinner=False)
def load_private_deemed_names(csv_path: str = "private_deemed_universities.csv", xlsx_path: str = "private_deemed_universities.xlsx") -> list[str]:
    """Load Private / Deemed university names from the repo file (CSV or Excel)."""
    df_pd = pd.DataFrame()
    if os.path.exists(csv_path):
        df_pd = pd.read_csv(csv_path)
    elif os.path.exists(xlsx_path):
        df_pd = pd.read_excel(xlsx_path)
    if df_pd.empty:
        return []
    name_col = next((c for c in df_pd.columns if any(k in str(c).lower() for k in ("name", "university", "institute"))), df_pd.columns[0])
    names = (
        df_pd[name_col]
        .dropna()
        .astype(str)
        .str.strip()
        .tolist()
    )
    return [n for n in names if n]


def _normalize_org_name(text: str) -> str:
    t = str(text).lower()
    for noise in ("(deemed to be university)", "deemed to be university", "deemed university", "pvt. ltd.", "private", "university", "institute", ",", ".", "-", "(", ")"):
        t = t.replace(noise, " ")
    return " ".join(t.split())


# Noise words to automatically exclude (political, press briefings, non-academic noise)
EVENT_EXCLUDE_TERMS = [
    "minister", "pm ", "modi", "cm ", "chief minister", "parliament", "cabinet",
    "election", "bjp", "congress", "press conference", "media briefing", "diplomatic",
    "bilateral", "rally", "protest", "strike", "police", "crime", "arrest", "court",
    "wedding", "cricket", "football", "ipl", "film", "movie", "bollywood", "actor",
    "earnings call", "investor call", "quarterly results", "shareholder meeting",
]

# Organizer / intent anchors tailored for iGroup (e-resources vendor)
# Shorter, cleaner RSS search anchors per segment
SEGMENT_ANCHORS = {
    "All iGroup Relevant": (
        '"university" OR "IIT" OR "library" OR "research" OR "R&D" OR "pharma" OR "biotech"'
    ),
    "Libraries & Information Science": (
        '"library" OR "librarian" OR "open access" OR "NACLIN" OR "CALIBER" OR "INFLIBNET" OR "IASLIC" OR "DELNET"'
    ),
    "Academic & Faculty Research": (
        '"university" OR "IIT" OR "NIT" OR "IISc" OR "college" OR "faculty" OR "call for papers"'
    ),
    "Corporate R&D & Industry": (
        '"R&D" OR "pharma" OR "biotech" OR "clinical" OR "industry" OR "corporate" OR "innovation"'
    ),
}

# Strict Python headline check so each Audience choice returns genuinely distinct events
SEGMENT_TITLE_KEYWORDS = {
    "Libraries & Information Science": [
        "library", "librarian", "libraries", "information science", "open access",
        "scholarly", "publishing", "e-resource", "bibliometric", "scientometric",
        "research integrity", "citation", "journal", "naclin", "caliber", "iaslic",
        "inflibnet", "delnet", "planner", "lislinks", "ila ",
    ],
    "Academic & Faculty Research": [
        "university", "iit", "nit", "iisc", "iiit", "iiser", "college", "institute",
        "faculty", "academic", "campus", "call for papers", "abstract", "scholar",
        "department of", "school of",
    ],
    "Corporate R&D & Industry": [
        "r&d", "pharma", "biotech", "clinical", "industry", "corporate", "enterprise",
        "innovation", "startup", "life sciences", "chemical", "semiconductor",
        "manufacturing", "ai summit", "tech summit",
    ],
}

BOOST_TERMS = [
    "call for papers", "abstract submission", "registration", "librarian", "library",
    "university", "iit", "nit", "iisc", "open access", "scholarly", "research integrity",
    "bibliometrics", "journals", "e-resources", "scite", "ieee", "acs", "symposium",
    "r&d", "pharma", "biotech", "faculty", "academic",
]


def _score_event_relevance(title: str, source: str, active_kws: list[str]) -> int:
    text = f"{title} {source}".lower()
    score = 0
    for term in BOOST_TERMS:
        if term in text:
            score += 2
    for kw in active_kws:
        if kw.lower() in text:
            score += 3
    if any(w in text for w in ["international conference", "national conference", "annual conference", "webinar"]):
        score += 1
    return score


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_upcoming_events_rss(
    country_name: str,
    event_type: str = "All Events",
    selected_keywords: tuple[str, ...] = ("ALL",),
    custom_kw: str = "",
    selected_year: str = "All Upcoming",
    audience_segment: str = "All iGroup Relevant",
) -> list[dict]:
    """Fetch iGroup-relevant upcoming webinars/conferences from Google News RSS with scoring."""
    from urllib.parse import quote_plus
    from datetime import datetime

    type_q = (
        'intitle:webinar' if event_type == "Webinars Only"
        else '(intitle:conference OR intitle:convention OR intitle:seminar OR intitle:symposium OR intitle:summit OR intitle:conclave OR intitle:colloquium OR intitle:workshop)'
        if event_type == "Conferences Only"
        else '(intitle:webinar OR intitle:conference OR intitle:convention OR intitle:seminar OR intitle:symposium OR intitle:summit OR intitle:conclave OR intitle:colloquium OR intitle:workshop)'
    )
    required_event_terms = (
        ["webinar"] if event_type == "Webinars Only"
        else ["conference", "convention", "seminar", "symposium", "summit", "conclave", "colloquium", "workshop", "call for papers", "naclin", "caliber", "iaslic"]
        if event_type == "Conferences Only"
        else ["webinar", "conference", "convention", "seminar", "symposium", "summit", "conclave", "colloquium", "workshop", "call for papers", "naclin", "caliber", "iaslic"]
    )
    yr_now = datetime.now().year
    year_q = (
        f'"{selected_year}"'
        if selected_year and selected_year != "All Upcoming"
        else f"(upcoming OR registration OR {yr_now} OR {yr_now + 1})"
    )
    anchor_q = f"({SEGMENT_ANCHORS.get(audience_segment, SEGMENT_ANCHORS['All iGroup Relevant'])})"
    neg_q = "-minister -parliament -election -rally -\"press conference\""

    active_kws = [k.strip() for k in selected_keywords if k.strip() and k.strip().upper() != "ALL"]
    if custom_kw.strip():
        active_kws.append(custom_kw.strip())

    months = [
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ]
    if not active_kws:
        slices = [
            f'{type_q} "{country_name}" {year_q} {anchor_q} "{m}" {neg_q}'
            for m in months
        ]
        slices.append(f'{type_q} "{country_name}" {year_q} {anchor_q} {neg_q}')
        if country_name.lower() == "india":
            # Flagship LIS conventions & library associations
            if audience_segment in ("All iGroup Relevant", "Libraries & Information Science"):
                slices.append(
                    f'(NACLIN OR CALIBER OR IASLIC OR INFLIBNET OR DELNET OR "PLANNER" '
                    f'OR site:lislinks.com OR site:ilaindia.co.in OR site:iaslic1955.org.in '
                    f'OR site:delnet.in OR site:manlibnet.in) {year_q} {neg_q}'
                )
            # Official regulatory & national academic network portals
            slices.append(
                f'(site:inflibnet.ac.in OR site:ugc.gov.in) '
                f'(conference OR convention OR seminar OR workshop OR webinar OR training) {year_q} {neg_q}'
            )
    else:
        slices = [
            f'{type_q} "{country_name}" {year_q} {anchor_q} "{kw}" {neg_q}'
            for kw in active_kws
        ]

    seen_links = set()
    items = []
    for raw_q in slices:
        q_with_recency = f"{raw_q} when:1y"
        url = f"https://news.google.com/rss/search?q={quote_plus(q_with_recency)}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            resp = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code != 200:
                continue
            root = ET.fromstring(resp.content)
            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                pub_date = (item.findtext("pubDate") or "").strip()
                source_el = item.find("source")
                source = source_el.text.strip() if source_el is not None and source_el.text else "News Source"
                if not title or not link or link in seen_links:
                    continue

                t_low = title.lower()
                # Mandatory event-word check in the headline
                if not any(ev_word in t_low for ev_word in required_event_terms):
                    continue
                # Strict noise filter
                if any(bad in t_low for bad in EVENT_EXCLUDE_TERMS):
                    continue
                # Strict Audience / Segment headline filter
                seg_kws = SEGMENT_TITLE_KEYWORDS.get(audience_segment)
                if seg_kws and not any(sk in t_low for sk in seg_kws):
                    continue
                # Ensure selected keyword match when filtering
                if active_kws and not any(kw.lower() in t_low for kw in active_kws):
                 continue

                # 1. Drop stale articles older than 365 days (removes 2013 / old archives)
                from email.utils import parsedate_to_datetime
                if pub_date:
                 try:
                     pub_dt = parsedate_to_datetime(pub_date).replace(tzinfo=None)
                     if (datetime.now() - pub_dt).days > 365:
                         continue
                 except Exception:
                     pass

             # 2. Strict Year Match (blocks past years like 2016-2025 in "All Upcoming")
                import re
                years_in_title = [int(y) for y in re.findall(r"\b(19\d{2}|20\d{2})\b", t_low)]
                if selected_year and selected_year != "All Upcoming":
                    if selected_year not in t_low:
                        continue
                else:
                    # Drop any title mentioning a past year unless it also mentions current/future year
                    if years_in_title and max(years_in_title) < yr_now:
                        continue

                # 3. Strict Country Match: require country name (or known Indian portals) in title/source
                s_low = source.lower()
                c_low = country_name.lower()
                if c_low == "india":
                    india_markers = [
                        "india", "indian", "delhi", "mumbai", "bengaluru", "bangalore",
                        "chennai", "hyderabad", "kolkata", "pune", "ahmedabad", "jaipur",
                        "lucknow", "chandigarh", "noida", "gurgaon", "gurugram", "iit",
                        "iim", "nit", "iisc", "inflibnet", "ugc", "ila", "iaslic",
                        "delnet", "lislinks", "naclin", "caliber", "biotecknika", "biotecnika",
                    ]
                    if not any(m in t_low or m in s_low for m in india_markers):
                        continue
                elif c_low not in t_low and c_low not in s_low:
                    continue

                score = _score_event_relevance(title, source, active_kws)
                seen_links.add(link)
                items.append({
                    "title": title,
                    "link": link,
                    "source": source,
                    "pub_date": pub_date,
                    "relevance_score": score,
                })
        except Exception:
            continue

    # Sort highest relevance score first
    items.sort(key=lambda x: x.get("relevance_score", 0), reverse=True)
    return items

def build_events_excel_bytes(
    rss_items: list[dict],
    country_name: str,
    event_type: str,
    topic_label: str,
    selected_year: str,
    audience_segment: str = "All iGroup Relevant",
) -> bytes:
    """Create an in-memory .xlsx file with clickable event links and relevance score."""
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = Workbook()
    ws = wb.active
    ws.title = "Webinars & Conferences"

    headers = [
        "Relevance Score",
        "Event Title",
        "Source / Organizer",
        "Published Date",
        "Audience Segment",
        "Country",
        "Event Type",
        "Topic",
        "Target Year",
        "Event Link",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    link_font = Font(color="0563C1", underline="single")

    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row_idx, ev in enumerate(rss_items, start=2):
        score_cell = ws.cell(row=row_idx, column=1, value=ev.get("relevance_score", 0))
        score_cell.alignment = Alignment(horizontal="center")
        ws.cell(row=row_idx, column=2, value=ev["title"])
        ws.cell(row=row_idx, column=3, value=ev["source"])
        ws.cell(row=row_idx, column=4, value=ev["pub_date"])
        ws.cell(row=row_idx, column=5, value=audience_segment)
        ws.cell(row=row_idx, column=6, value=country_name)
        ws.cell(row=row_idx, column=7, value=event_type)
        ws.cell(row=row_idx, column=8, value=topic_label)
        ws.cell(row=row_idx, column=9, value=selected_year)
        link_cell = ws.cell(row=row_idx, column=10, value=ev["link"])
        link_cell.hyperlink = ev["link"]
        link_cell.font = link_font

    widths = [16, 55, 24, 28, 28, 16, 18, 22, 14, 50]
    for col_idx, w in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = w

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:J{max(len(rss_items) + 1, 1)}"

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def toggle_institute_checkbox(inst_id: str):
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
# SIDEBAR: COUNTRY FILTER + CATEGORY + CORPORATE SECTOR + A-Z PICKER
# -----------------------------------------------------------------------------
with st.sidebar:
    st.header("🌏 Country & Organization Setup")

    selected_country_label = st.selectbox(
        "🏳️ Country / iGroup Territory",
        options=list(COUNTRY_OPTIONS.keys()),
        index=0,
        help="Switch between India and any iGroup Asia-Pacific territory or global research markets.",
    )
    active_cc, active_country_name = COUNTRY_OPTIONS[selected_country_label]

    if st.session_state["active_country_code"] != active_cc:
        clear_all_selections()
        st.session_state["active_country_code"] = active_cc

    current_api_key = get_api_key()
    with st.spinner(f"Loading active organizations in {active_country_name} from OpenAlex (A–Z)..."):
        df_all_insts = fetch_all_active_institutions_by_country(
            country_code=active_cc,
            api_key_str=current_api_key,
        )

    selected_category_label = st.selectbox(
        "🏷️ Organization Category",
        options=list(CATEGORY_OPTIONS.keys()),
        index=0,
    )
    allowed_types = CATEGORY_OPTIONS[selected_category_label]

    selected_corp_sector = "All Corporate Sectors"
    if allowed_types is None or allowed_types == ["company"]:
        selected_corp_sector = st.selectbox(
            "🏭 Corporate Industry Sector",
            options=list(CORPORATE_SECTORS.keys()),
            index=0,
        )

    if allowed_types == "PRIVATE_DEEMED" and not df_all_insts.empty:
        pd_names = load_private_deemed_names()
        if pd_names:
            norm_targets = {_normalize_org_name(n) for n in pd_names if _normalize_org_name(n)}
            df_edu = df_all_insts[df_all_insts["type_raw"] == "education"].copy()
            df_category_filtered = df_edu[
                df_edu["name"].apply(lambda x: _normalize_org_name(x) in norm_targets)
            ].copy()
            st.caption(f"🎯 Matched **{len(df_category_filtered):,}** Private/Deemed universities in {active_country_name} from your GitHub list ({len(pd_names):,} listed).")
        else:
            df_category_filtered = pd.DataFrame(columns=df_all_insts.columns)
            st.warning("Upload `private_deemed_universities.csv` or `.xlsx` to your GitHub repo to enable this filter.")
    elif allowed_types and not df_all_insts.empty:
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

    # Optional Single Subject Filter (Descending by that subject's output)
    available_subjects = sorted(
        {
            subj
            for sc in (df_category_filtered["subject_counts"] if not df_category_filtered.empty and "subject_counts" in df_category_filtered.columns else [])
            if isinstance(sc, dict)
            for subj in sc.keys()
        }
    )
    selected_subject = st.selectbox(
        "🔬 Optional: Subject Filter",
        options=["All Subjects"] + available_subjects,
        index=0,
        help="Filter and rank organizations in descending order by their research output in the selected subject.",
    )
    if selected_subject != "All Subjects" and not df_category_filtered.empty and "subject_counts" in df_category_filtered.columns:
        df_category_filtered = df_category_filtered.copy()
        df_category_filtered["sort_works"] = df_category_filtered["subject_counts"].apply(
            lambda d: d.get(selected_subject, 0) if isinstance(d, dict) else 0
        )
        df_category_filtered = df_category_filtered[df_category_filtered["sort_works"] > 0]
        df_category_filtered = df_category_filtered.sort_values(by="sort_works", ascending=False)
    elif not df_category_filtered.empty:
        df_category_filtered = df_category_filtered.copy()
        df_category_filtered["sort_works"] = df_category_filtered["works_count"]

    total_in_category = len(df_category_filtered)
    total_all = len(df_all_insts)
    selected_count = len(st.session_state["checked_inst_ids"])

    popover_title = (
        f"📋 Select {active_country_name} Orgs ({selected_count}/{MAX_SELECTED_INSTITUTES})"
        if selected_count > 0
        else f"📋 Select {active_country_name} Orgs (Max 10)"
    )

    if total_in_category > 0:
        import io
        _exact_subj = st.checkbox(
            "Match exact portal subject counts (slower, uses live API)",
            value=False,
            key="excel_exact_subj",
            help="Calls fetch_subject_breakdown with primary_topic.field.id and your active Year Range so subject columns match View 2 (Subject Comparative) 1-to-1.",
        )

        def _build_excel_bytes(use_exact: bool) -> bytes:
            _exp_cols = [
                c for c in ["display_name", "name", "type_raw", "corp_sector", "city", "region", "sort_works", "works_count", "cited_by_count", "id", "ror", "homepage_url"]
                if c in df_category_filtered.columns
            ]
            _exp_df = df_category_filtered[_exp_cols].copy() if _exp_cols else df_category_filtered.copy()

            if use_exact and "id" in df_category_filtered.columns:
                _yr = year_range if "year_range" in globals() else (2000, 2026)
                _inc_ch = include_children if "include_children" in globals() else False
                _issn = issn_filter_str if "issn_filter_str" in globals() else ""
                _ak = current_api_key if "current_api_key" in globals() else ""

                def _get_exact(iid_val):
                    try:
                        _sdf = fetch_subject_breakdown(
                            iid_val,
                            _yr,
                            _inc_ch,
                            level="primary_topic.field.id",
                            issn_filter_str=_issn,
                            api_key_str=_ak,
                        )
                        if not _sdf.empty:
                            return dict(zip(_sdf["Subject"], _sdf["Works"]))
                    except Exception:
                        pass
                    return {}

                _exact_dicts = {}
                with ThreadPoolExecutor(max_workers=8) as _pool:
                    _futs = {_pool.submit(_get_exact, _iid): _iid for _iid in df_category_filtered["id"].tolist()}
                    for _f in as_completed(_futs):
                        _exact_dicts[_futs[_f]] = _f.result()

                _subj_series = df_category_filtered["id"].map(lambda x: _exact_dicts.get(x, {}))
                _subj_df = pd.json_normalize(_subj_series).fillna(0).astype(int)
                _subj_df.index = _exp_df.index
                _subj_cols = sorted(_subj_df.columns.tolist())
                _exp_df = pd.concat([_exp_df, _subj_df[_subj_cols]], axis=1)

            elif "subject_counts" in df_category_filtered.columns:
                _subj_df = pd.json_normalize(
                    df_category_filtered["subject_counts"].apply(lambda d: d if isinstance(d, dict) else {})
                ).fillna(0).astype(int)
                _subj_df.index = _exp_df.index
                _subj_cols = sorted(_subj_df.columns.tolist())
                _exp_df = pd.concat([_exp_df, _subj_df[_subj_cols]], axis=1)

            if "sort_works" in _exp_df.columns:
                _exp_df = _exp_df.sort_values(by="sort_works", ascending=False).reset_index(drop=True)

            _exp_rename = {
                "display_name": "Institution Name",
                "name": "Institution Name",
                "type_raw": "Category / Type",
                "corp_sector": "Corporate Sector",
                "city": "City",
                "region": "State / Region",
                "sort_works": f"Works ({selected_subject})" if selected_subject != "All Subjects" else "Filtered Works",
                "works_count": "Total Publications (Works)",
                "cited_by_count": "Total Citations",
                "id": "OpenAlex ID",
                "ror": "ROR ID",
                "homepage_url": "Website",
            }
            _exp_df = _exp_df.rename(columns={k: v for k, v in _exp_rename.items() if k in _exp_df.columns})

            _buf = io.BytesIO()
            with pd.ExcelWriter(_buf, engine="openpyxl") as _writer:
                _sheet = f"{active_country_name[:20]}_Orgs"
                _exp_df.to_excel(_writer, index=False, sheet_name=_sheet)
                _ws = _writer.sheets[_sheet]
                for _ci, _cn in enumerate(_exp_df.columns, start=1):
                    _ml = max(len(str(_cn)), _exp_df[_cn].astype(str).str.len().max() if not _exp_df.empty else 0)
                    _ws.column_dimensions[_ws.cell(row=1, column=_ci).column_letter].width = min(_ml + 4, 55)
            return _buf.getvalue()

        _safe_country = active_country_name.replace(" ", "_")
        _safe_subj = str(selected_subject).replace(" ", "_").replace("/", "-")
        if _exact_subj:
            with st.spinner(f"Fetching exact subject counts for {total_in_category:,} orgs..."):
                _excel_bytes = _build_excel_bytes(use_exact=True)
        else:
            _excel_bytes = _build_excel_bytes(use_exact=False)

        st.download_button(
            label=f"📥 Download All ({total_in_category:,}) Orgs (.xlsx)",
            data=_excel_bytes,
            file_name=f"{_safe_country}_{_safe_subj}_Research_Output.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
    with st.popover(popover_title, use_container_width=True):
        st.caption(
            f"Showing **{total_in_category:,}** organizations in **{active_country_name}** (A → Z). Search and tick up to **{MAX_SELECTED_INSTITUTES}**."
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

        if quick_filter.strip() and not df_category_filtered.empty and "label" in df_category_filtered.columns:
            mask = df_category_filtered["label"].str.contains(quick_filter.strip(), case=False, na=False)
            view_df = df_category_filtered[mask]
        else:
            view_df = df_category_filtered

        sort_col_key = "sort_works" if (not view_df.empty and "sort_works" in view_df.columns) else "works_count"
        if not view_df.empty and "id" in view_df.columns:
            unchecked_df = view_df[~view_df["id"].isin(checked_set)].sort_values(
                by=sort_col_key, ascending=False
            )
        else:
            unchecked_df = pd.DataFrame()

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
                    disp_cnt = getattr(row, "sort_works", row.works_count)
                    st.checkbox(
                        f"{row.label} ({disp_cnt:,})",
                        value=False,
                        key=f"chk_{row.id}",
                        on_change=toggle_institute_checkbox,
                        args=(row.id,),
                    )

    col_meta1, col_meta2 = st.columns([2.2, 1])
    with col_meta1:
        st.caption(f"📚 **{total_in_category:,}** in filter ({total_all:,} in {active_country_name})")
    with col_meta2:
        if st.button("🔄 Refresh", help="Pull latest organizations from OpenAlex", use_container_width=True):
            fetch_all_active_institutions_by_country.clear()
            st.rerun()

    st.divider()
    from datetime import datetime
    _current_year = datetime.now().year
    year_range = st.slider(
        "📅 Publication Window",
        min_value=1950,
        max_value=_current_year,
        value=(2015, _current_year),
    )

    include_children = st.toggle(
        "Include Affiliated / Child Centres (ROR Lineage)",
        value=False,
        help="Includes constituent labs, hospitals, or satellite centres linked under the parent ROR record.",
    )

    st.divider()
    with st.expander("📑 Optional: Scopus / WoS ISSN Filter"):
        st.caption(
            "Upload a CSV or TXT containing ISSNs (e.g., from Scopus or Clarivate WoS Master Journal List) to restrict counts to those journals (first 100 ISSNs applied)."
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
            "API Key (saved in Secrets automatically if configured)",
            type="password",
            key="user_api_key",
        )
        if get_api_key():
            st.success("✅ OpenAlex API Key is active (from Secrets or input above).")
        else:
            st.warning("⚠️ No API key detected — using fallback quota.")


# -----------------------------------------------------------------------------
# MAIN DASHBOARD HEADER & NAVIGATION
# -----------------------------------------------------------------------------
st.markdown(
    f'<div class="main-header">📊 iGroup Institutional & Corporate Research Intelligence Portal</div>',
    unsafe_allow_html=True,
)
# ==================== AI SALES COPILOT HELPERS ====================
import json

PRODUCT_KNOWLEDGE_BASE = {
    "ACS In Focus": (
        "Short, digital-first primers (3–6 hour read) on rapidly emerging chemistry & allied topics. "
        "Available in downloadable EPUB and PDF formats, with interactive pop-up glossaries and curated 'Read These Next' links. "
        "Ideal for onboarding new PhD/PG scholars, supporting interdisciplinary faculty, and curriculum-aligned quick reference."
    ),
    "ACS Journals": (
        "High-impact peer-reviewed journals in chemistry, chemical engineering, materials, and nanoscience. "
        "Strong Read & Publish (R&P) alignment opportunities for high-output Indian institutions publishing with ACS."
    ),
    "Scite.ai": (
        "AI-powered smart citation platform showing whether papers are supported, mentioned, or contrasted by later work. "
        "Strong fit for research integrity, literature review quality, grant evaluation, and PhD scholar training."
    ),
    "MyLOFT": (
        "Remote access and mobile library discovery platform enabling faculty and students to access subscribed e-resources off-campus, "
        "with usage analytics for librarians."
    ),
}

def _fetch_openalex_brief_snapshot(institution_name: str, subject_focus: str = "") -> dict:
    headers = {"User-Agent": "iGroup-Sales-Copilot/1.0"}
    api_key = st.secrets.get("OPENALEX_API_KEY", "")
    params = {"search": institution_name, "per-page": 1}
    if api_key:
        params["api_key"] = api_key
    try:
        r = requests.get("https://api.openalex.org/institutions", params=params, headers=headers, timeout=15)
        r.raise_for_status()
        results = r.json().get("results", [])
        if not results:
            return {"found": False, "query": institution_name}
        inst = results[0]
        inst_id = inst.get("id", "").split("/")[-1]
        snapshot = {
            "found": True,
            "name": inst.get("display_name", institution_name),
            "openalex_id": inst_id,
            "works_count": inst.get("works_count", 0),
            "cited_by_count": inst.get("cited_by_count", 0),
            "top_topics": [t.get("display_name") for t in (inst.get("topics") or [])[:8]],
            "top_authors": [],
        }
        w_params = {"filter": f"authorships.institutions.id:{inst_id}", "sort": "cited_by_count:desc", "per-page": 10}
        if subject_focus:
            w_params["search"] = subject_focus
        if api_key:
            w_params["api_key"] = api_key
        wr = requests.get("https://api.openalex.org/works", params=w_params, headers=headers, timeout=15)
        if wr.ok:
            seen_authors = []
            for w in wr.json().get("results", []):
                for auth in w.get("authorships", []):
                    a_name = (auth.get("author") or {}).get("display_name")
                    inst_ids = [i.get("id", "").split("/")[-1] for i in (auth.get("institutions") or [])]
                    if a_name and inst_id in inst_ids and a_name not in seen_authors:
                        seen_authors.append(a_name)
                    if len(seen_authors) >= 6:
                        break
                if len(seen_authors) >= 6:
                    break
            snapshot["top_authors"] = seen_authors
        return snapshot
    except Exception as e:
        return {"found": False, "query": institution_name, "error": str(e)}

def run_ai_sales_copilot(user_query: str, model_name: str = "gemini-3.5-flash-lite") -> tuple[str, dict, dict]:
    from google import genai
    from google.genai import types
    api_key = st.secrets.get("GEMINI_API_KEY", "")
    if not api_key:
        raise ValueError("GEMINI_API_KEY not found in Streamlit secrets.")
    client = genai.Client(api_key=api_key)
    intent_resp = client.models.generate_content(
        model=model_name,
        contents=(
            "Extract valid JSON with keys: 'institution', 'department_or_subject', 'persona', 'product', 'goal'. "
            f"Use empty string if not mentioned.\nQuery: {user_query}"
        ),
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    try:
        intent = json.loads(intent_resp.text)
    except Exception:
        intent = {"institution": "", "department_or_subject": "", "persona": "", "product": "", "goal": user_query}
    snapshot = _fetch_openalex_brief_snapshot(intent.get("institution", "").strip(), intent.get("department_or_subject", "").strip()) if intent.get("institution") else {"found": False}
    product_hint = intent.get("product", "")
    matched = "\n".join(f"- **{k}:** {v}" for k, v in PRODUCT_KNOWLEDGE_BASE.items() if k.lower() in product_hint.lower() or product_hint.lower() in k.lower())
    brief_prompt = (
        f"You are an iGroup India B2B academic/corporate e-resource sales strategist.\n"
        f"Query: {user_query}\nIntent: {json.dumps(intent)}\nOpenAlex Data: {json.dumps(snapshot)}\n"
        f"Product Notes: {matched or 'Use standard best practices; do not invent pricing.'}\n\n"
        "Write a crisp Markdown Sales Visit Brief with: 1. Account Snapshot (exact OpenAlex numbers only), "
        "2. Why This Matters to the Persona, 3. Data-Backed Talking Points, 4. Opening Pitch Script, "
        "5. 5 Smart Discovery Questions, 6. Likely Objections & Responses, 7. Recommended Next Step."
    )
    return client.models.generate_content(model=model_name, contents=brief_prompt).text, intent, snapshot

# ==================== HOMEPAGE ROUTING ====================
st.markdown(
    f'<div class="sub-header">High-speed benchmarking across {html.escape(active_country_name)} universities, corporate R&D labs, and national institutes (A–Z)</div>',
    unsafe_allow_html=True,
)

checked_ids = st.session_state["checked_inst_ids"]

if not checked_ids:
    st.info(
        f"👉 Tick 1 to 10 organizations in **Select {active_country_name} Orgs (Max 10)** on the left—or switch directly to **Upcoming Webinars & Conferences** below."
    )
    home_mode = st.radio(
        "Quick View",
        [f"🏢 Top 50 {active_country_name} Corporates", "📅 Webinars & Conferences", "🤖 AI Sales Copilot", "🎯 Journal & Competitor Leads"],
        horizontal=True,
        label_visibility="collapsed",
    )

    if home_mode == "🎯 Journal & Competitor Leads":
        from journal_competitor_finder import render_journal_competitor_finder
        render_journal_competitor_finder(
            default_country_code="IN",
            api_key=st.secrets.get("OPENALEX_API_KEY", ""),
        )

    elif home_mode == "📅 Webinars & Conferences":
        from datetime import datetime
        st.subheader(f"📅 Upcoming Webinars & Conferences — {active_country_name}")
        curr_yr = datetime.now().year
        year_options = ["All Upcoming", str(curr_yr), str(curr_yr + 1), str(curr_yr + 2)]
        segment_options = [
            "All iGroup Relevant",
            "Libraries & Information Science",
            "Academic & Faculty Research",
            "Corporate R&D & Industry",
        ]
        keyword_options = [
            "ALL",
            "Chemistry",
            "Life Sciences",
            "Biotechnology",
            "Pharma",
            "Medicine",
            "AI",
            "Computer Science",
            "Engineering",
            "Library Science",
            "Open Access",
            "Scholarly Publishing",
            "Materials Science",
            "Physics",
            "Environmental Science",
        ]

        c1, c2, c3 = st.columns([1.1, 0.9, 1.5])
        with c1:
            ev_type = st.selectbox("Event Type", ["All Events", "Conferences Only", "Webinars Only"], index=0, key="home_ev_type")
        with c2:
            selected_year = st.selectbox("Year", year_options, index=2, key="home_ev_year")
        with c3:
            audience_segment = st.selectbox(
                "Audience / Segment",
                segment_options,
                index=0,
                key="home_ev_segment",
                help="Filters out political/general news and targets academic, library, or corporate R&D events.",
            )

        k1, k2 = st.columns([2.2, 1.2])
        with k1:
            selected_keywords = st.multiselect(
                "Keywords (Multi-select)",
                options=keyword_options,
                default=["ALL"],
                key="home_ev_keywords",
                help="Keep ALL selected for every topic, or pick one or more subject keywords.",
            )
        with k2:
            custom_kw = st.text_input(
                "Custom Keyword (optional)",
                value="",
                placeholder="e.g., ACS, IEEE",
                key="home_ev_kw",
            )

        country_slug = active_country_name.lower().replace(" ", "-")
        st.link_button(
            "🌍 All Conference Alert",
            f"https://www.allconferencealert.com/{country_slug}.html",
            use_container_width=True,
        )

        if active_country_name.lower() == "india":
            st.caption("Official Indian Academic & Library Portals:")
            p1, p2, p3, p4, p5, p6 = st.columns(6)
            with p1:
                st.link_button("🏛️ INFLIBNET", "https://www.inflibnet.ac.in/training/", use_container_width=True)
            with p2:
                st.link_button("📜 UGC Notices", "https://www.ugc.gov.in/Notices", use_container_width=True)
            with p3:
                st.link_button("📚 ILA", "https://ilaindia.co.in/", use_container_width=True)
            with p4:
                st.link_button("📖 IASLIC", "https://www.iaslic1955.org.in/Default.aspx?PageId=76", use_container_width=True)
            with p5:
                st.link_button("🌐 DELNET", "http://delnet.in/latest-programmes.html", use_container_width=True)
            with p6:
                st.link_button("🔗 LIS Links", "https://www.lislinks.com/events/event/listByType?type=conference", use_container_width=True)

        st.divider()
        with st.spinner("Fetching iGroup-relevant webinar & conference announcements..."):
            rss_items = fetch_upcoming_events_rss(
                active_country_name,
                ev_type,
                tuple(selected_keywords) if selected_keywords else ("ALL",),
                custom_kw,
                selected_year,
                audience_segment,
            )

        if rss_items:
            active_label = (
                "ALL"
                if (not selected_keywords or "ALL" in selected_keywords) and not custom_kw.strip()
                else ", ".join([k for k in selected_keywords if k != "ALL"] + ([custom_kw.strip()] if custom_kw.strip() else []))
            )
            excel_bytes = build_events_excel_bytes(
                rss_items,
                active_country_name,
                ev_type,
                active_label,
                selected_year,
                audience_segment,
            )
            st.download_button(
                label=f"📥 Download Excel ({len(rss_items)} Relevant Events with Links)",
                data=excel_bytes,
                file_name=f"webinars_conferences_{country_slug}_{selected_year.replace(' ', '_').lower()}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
                key="home_ev_download",
            )
        else:
            st.info("No matching events found for the current filters.")
        st.stop()
    if home_mode == "🤖 AI Sales Copilot":
        st.subheader("🤖 AI Sales & Product Copilot")
        c1, c2 = st.columns([3, 1])
        with c1:
            copilot_query = st.text_area(
                "Ask in plain English:",
                placeholder="I am visiting IIT Delhi, meeting the HOD of Chemistry, pitching ACS In Focus eBooks...",
                height=95,
            )
        with c2:
            copilot_model = st.selectbox("AI Model", ["gemini-3.5-flash-lite", "gemini-3.8-flash"], index=0)
            run_copilot = st.button("✨ Generate Brief", type="primary", use_container_width=True)

        if run_copilot and copilot_query.strip():
            with st.spinner("Pulling live OpenAlex data and generating brief..."):
                try:
                    brief_md, intent, snapshot = run_ai_sales_copilot(copilot_query.strip(), copilot_model)
                    st.session_state["last_copilot_brief"] = brief_md
                    st.session_state["last_copilot_intent"] = intent
                    st.session_state["last_copilot_snapshot"] = snapshot
                except Exception as e:
                    st.error(f"Copilot error: {e}")

        if st.session_state.get("last_copilot_brief"):
            snap = st.session_state.get("last_copilot_snapshot", {})
            if snap.get("found"):
                st.success(
                    f"Matched **{snap.get('name')}** · "
                    f"**{snap.get('works_count', 0):,}** works · "
                    f"**{snap.get('cited_by_count', 0):,}** citations"
                )
            st.markdown(st.session_state["last_copilot_brief"])
            st.download_button(
                "📥 Download Brief (.md)",
                data=st.session_state["last_copilot_brief"].encode("utf-8"),
                file_name=f"iGroup_Sales_Brief_{(st.session_state.get('last_copilot_intent', {}).get('institution') or 'Account').replace(' ', '_')}.md",
                mime="text/markdown",
                use_container_width=True,
            )
        st.stop()
    active_view = "🏢 Top 50 Corporates"
else:
    selected_rows = df_all_insts[df_all_insts["id"].isin(checked_ids)].copy()
    id_to_meta = selected_rows.set_index("id").to_dict(orient="index")

    ordered_ids = [iid for iid in checked_ids if iid in id_to_meta]
    selected_names = []
    selected_ids = {}
    short_axis_map = {}
    type_map = {}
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
                "📰 News Tracker",
                "📅 Webinars & Conferences",
            ],
            horizontal=True,
        )


# =============================================================================
# STANDALONE VIEW: TOP 50 CORPORATES BY SECTOR (WORKS WITH OR WITHOUT SELECTION)
# =============================================================================
if active_view == "📅 Webinars & Conferences":
    from datetime import datetime
    st.subheader(f"📅 Upcoming Webinars & Conferences — {active_country_name}")
    curr_yr = datetime.now().year
    year_options = ["All Upcoming", str(curr_yr), str(curr_yr + 1), str(curr_yr + 2)]
    segment_options = [
        "All iGroup Relevant",
        "Libraries & Information Science",
        "Academic & Faculty Research",
        "Corporate R&D & Industry",
    ]
    keyword_options = [
        "ALL",
        "Chemistry",
        "Life Sciences",
        "Biotechnology",
        "Pharma",
        "Medicine",
        "AI",
        "Computer Science",
        "Engineering",
        "Library Science",
        "Open Access",
        "Scholarly Publishing",
        "Materials Science",
        "Physics",
        "Environmental Science",
    ]

    c1, c2, c3 = st.columns([1.1, 0.9, 1.5])
    with c1:
        ev_type = st.selectbox("Event Type", ["All Events", "Conferences Only", "Webinars Only"], index=0, key="tab_ev_type")
    with c2:
        selected_year = st.selectbox("Year", year_options, index=2, key="tab_ev_year")
    with c3:
        audience_segment = st.selectbox(
            "Audience / Segment",
            segment_options,
            index=0,
            key="tab_ev_segment",
            help="Filters out political/general news and targets academic, library, or corporate R&D events.",
        )

    k1, k2 = st.columns([2.2, 1.2])
    with k1:
        selected_keywords = st.multiselect(
            "Keywords (Multi-select)",
            options=keyword_options,
            default=["ALL"],
            key="tab_ev_keywords",
            help="Keep ALL selected for every topic, or pick one or more subject keywords.",
        )
    with k2:
        custom_kw = st.text_input(
            "Custom Keyword (optional)",
            value="",
            placeholder="e.g., ACS, IEEE",
            key="tab_ev_kw",
        )

    country_slug = active_country_name.lower().replace(" ", "-")
    st.link_button(
        "🌍 All Conference Alert",
        f"https://www.allconferencealert.com/{country_slug}.html",
        use_container_width=True,
    )

    if active_country_name.lower() == "india":
        st.caption("Official Indian Academic & Library Portals:")
        p1, p2, p3, p4, p5, p6 = st.columns(6)
        with p1:
            st.link_button("🏛️ INFLIBNET", "https://www.inflibnet.ac.in/training/", use_container_width=True)
        with p2:
            st.link_button("📜 UGC Notices", "https://www.ugc.gov.in/Notices", use_container_width=True)
        with p3:
            st.link_button("📚 ILA", "https://ilaindia.co.in/", use_container_width=True)
        with p4:
            st.link_button("📖 IASLIC", "https://www.iaslic1955.org.in/Default.aspx?PageId=76", use_container_width=True)
        with p5:
            st.link_button("🌐 DELNET", "http://delnet.in/latest-programmes.html", use_container_width=True)
        with p6:
            st.link_button("🔗 LIS Links", "https://www.lislinks.com/events/event/listByType?type=conference", use_container_width=True)

    st.divider()
    with st.spinner("Fetching iGroup-relevant webinar & conference announcements..."):
        rss_items = fetch_upcoming_events_rss(
            active_country_name,
            ev_type,
            tuple(selected_keywords) if selected_keywords else ("ALL",),
            custom_kw,
            selected_year,
            audience_segment,
        )

    if rss_items:
        active_label = (
            "ALL"
            if (not selected_keywords or "ALL" in selected_keywords) and not custom_kw.strip()
            else ", ".join([k for k in selected_keywords if k != "ALL"] + ([custom_kw.strip()] if custom_kw.strip() else []))
        )
        excel_bytes = build_events_excel_bytes(
            rss_items,
            active_country_name,
            ev_type,
            active_label,
            selected_year,
            audience_segment,
        )
        st.download_button(
            label=f"📥 Download Excel ({len(rss_items)} Relevant Events with Links)",
            data=excel_bytes,
            file_name=f"webinars_conferences_{country_slug}_{selected_year.replace(' ', '_').lower()}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
            key="tab_ev_download",
        )
        for ev in rss_items:
            with st.container(border=True):
                st.markdown(f"**[{ev['title']}]({ev['link']})**")
                st.caption(f"Relevance Score: {ev.get('relevance_score', 0)} • Source: {ev['source']} • {ev['pub_date']}")
    else:
        st.info("No recent announcements matched those strict iGroup filters right now. Try switching **Audience / Segment** to *All iGroup Relevant*, selecting **ALL** in Keywords, or using the **All Conference Alert** button above.")
    st.stop()

if active_view == "🏢 Top 50 Corporates":
    st.subheader(f"🏢 Top 50 {active_country_name} Corporate R&D Organizations by Industry Sector")
    st.caption(
        f"Search and rank {active_country_name}'s highest-publishing corporate R&D centers across IT/AI, Pharma/Biotech, Healthcare, Engineering, Chemicals/Energy, Agri-Business, and Finance."
    )

    df_corps = df_all_insts[df_all_insts["type_raw"] == "company"].copy() if not df_all_insts.empty else pd.DataFrame()

    if df_corps.empty:
        st.info(f"No corporate R&D organizations indexed under country code '{active_cc}' in OpenAlex.")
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
            placeholder="Type company name or city...",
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
            title=f"Top 15 {active_country_name} Corporates — {corp_sector_choice} ({corp_rank_metric})",
            yaxis=dict(autorange="reversed", automargin=True),
            height=450,
            margin=dict(t=45, b=20, l=10, r=45),
        )
        st.plotly_chart(fig_c50, use_container_width=True, config=PLOTLY_CONFIG)

        st.markdown(f"#### 📋 Top {len(df_top50_corps)} {active_country_name} Corporates ({corp_sector_choice})")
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
        st.dataframe(disp_c50, use_container_width=True, hide_index=True, height=460)

        col_cbtn1, col_cbtn2 = st.columns([1.2, 1.8])
        with col_cbtn1:
            st.download_button(
                label=f"⬇️ Download Top {len(disp_c50)} Corporates CSV",
                data=disp_c50.to_csv(index=False).encode("utf-8"),
                file_name=f"top_50_{active_cc}_corporates_by_sector.csv",
                mime="text/csv",
            )
        with col_cbtn2:
            corp_options = {
                f"#{r['Rank']} {r['name']} ({r['city'] or active_country_name})": r["id"]
                for _, r in df_top50_corps.iterrows()
            }
            add_corp_label = st.selectbox(
                "Quick-Add a Corporate to Active Analysis:",
                options=["Select a company from the Top 50 list..."] + list(corp_options.keys()),
                label_visibility="collapsed",
            )
            if add_corp_label != "Select a company from the Top 50 list...":
                cid_to_add = corp_options[add_corp_label]
                if cid_to_add not in st.session_state["checked_inst_ids"]:
                    if len(st.session_state["checked_inst_ids"]) < MAX_SELECTED_INSTITUTES:
                        st.session_state["checked_inst_ids"].append(cid_to_add)
                        st.session_state[f"chk_{cid_to_add}"] = True
                        st.rerun()
                    else:
                        st.warning(f"Maximum {MAX_SELECTED_INSTITUTES} organizations already selected.")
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
# ALL SELECTED ORGANIZATIONS KPI CARDS STRIP
# -----------------------------------------------------------------------------
st.markdown(
    f"##### 📊 Key Performance Metrics Across All **{len(selected_names)}** Selected Organization(s) in {active_country_name} "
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

        with row_cols[offset]:
            with st.container(border=True):
                badge = "⭐ " if is_focus else ""
                st.markdown(
                    f"**{badge}{org_n}** &nbsp;·&nbsp; Rank #{idx + 1} of {len(ranked_live)} &nbsp;·&nbsp; Academic"
                )
                m1, m2, m3, m4 = st.columns(4)
                m1.metric(
                    f"Output ({year_range[0]}–{year_range[1]})",
                    f"{w_cnt:,}",
                    f"All-time: {all_w:,}",
                    delta_color="off",
                )
                m2.metric(
                    "Cohort Share",
                    f"{share_p:.1f}%",
                    f"of {total_group_works:,} total",
                    delta_color="off",
                )
                m3.metric(
                    "Open Access",
                    f"{oa_pct:.1f}%",
                    f"{oa_cnt:,} OA works",
                    delta_color="off",
                )
                m4.metric(
                    "h-index / Impact",
                    f"{h_idx}",
                    f"{cites_2yr:.2f} cites/paper",
                    delta_color="off",
                )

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
                legend=dict(orientation="v", yanchor="middle", y=0.5, xanchor="left", x=1.02, font=dict(size=11)),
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
                legend=dict(title="", orientation="h", yanchor="top", y=-0.18, xanchor="center", x=0.5, font=dict(size=11)),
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
                color_discrete_map={"Open Access": "#10B981", "Closed / Toll Access": "#64748B"},
            )
            fig_oa.update_traces(hovertemplate="<b>%{customdata[0]}</b><br>%{data.name}: %{y:,}<extra></extra>")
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
            file_name=f"{active_cc}_institutional_benchmarking_summary.csv",
            mime="text/csv",
        )

    render_institution_self_citation_panel(
        inst_name=target_short,
        inst_id=selected_ids[target_short],
        year_range=year_range,
        include_children=include_children,
        issn_filter_str=issn_filter_str,
        api_key_str=current_api_key,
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
            fig_hm.update_layout(height=500, margin=dict(t=20, b=40, l=10, r=10), xaxis_tickangle=-25)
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
            fig_sub_bar.update_traces(hovertemplate="<b>%{customdata[0]}</b><br>Field: %{x}<br>Works: %{y:,}<extra></extra>")
            fig_sub_bar.update_layout(
                xaxis_title="",
                yaxis_title="Publications",
                xaxis_tickangle=-25,
                legend=dict(title="", orientation="h", yanchor="top", y=-0.25, xanchor="center", x=0.5),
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
                file_name=f"{active_cc}_subject_wise_comparative.csv",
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
                fig_target_pie.update_traces(textposition="inside", textinfo="percent", insidetextorientation="horizontal")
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
                fig_sf.update_traces(hovertemplate="<b>%{customdata[0]}</b><br>Subfield: %{y}<br>Works: %{x:,}<extra></extra>")
                fig_sf.update_layout(
                    yaxis=dict(autorange="reversed", title=""),
                    xaxis_title="Publications",
                    height=460,
                    legend=dict(title="", orientation="h", yanchor="top", y=-0.15, xanchor="center", x=0.5),
                    margin=dict(t=20, b=90),
                )
                st.plotly_chart(fig_sf, use_container_width=True, config=PLOTLY_CONFIG)
    else:
        st.warning("No subject metadata returned for the current filters.")


# =============================================================================
# VIEW 3: JOURNALS, PUBLISHERS & CITED CONTENT CONSUMPTION
# =============================================================================
elif active_view == "📚 Journals & Publishers":
    st.subheader(f"📚 Publishing Output & Cited Content Demand ({target_short})")
    st.caption(
        "Shows both where researchers publish (outgoing authorship) AND which publishers/journals they cite most in their reference lists (incoming content consumption)—matched against your Catalog ISSNs."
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

    with st.spinner("Analyzing outgoing publishing venues, publishers & incoming cited bibliographies..."):
        vp_results = {}
        pub_frames = []
        with ThreadPoolExecutor(max_workers=min(10, len(selected_names))) as pool:
            futures = [pool.submit(_fetch_vp, cn, iid) for cn, iid in selected_ids.items()]
            for fut in as_completed(futures):
                cn, df_v, df_p = fut.result()
                vp_results[cn] = df_v
                if not df_p.empty:
                    pub_frames.append(df_p)

        df_cited_pubs_org, df_cited_venues_org, cited_sample_cnt = fetch_cited_publishers_for_institution(
            selected_ids[target_short],
            year_range,
            include_children,
            issn_filter_str=issn_filter_str,
            sample_size=150,
            api_key_str=current_api_key,
        )

    def _check_fit(row):
        v_issns = set(row.get("All_ISSNs") or [])
        if row.get("ISSN") and row["ISSN"] != "—":
            v_issns.add(str(row["ISSN"]).upper())
        if not catalog_issn_set:
            return "Upload Catalog ISSNs"
        return "✅ In Your Catalog" if (v_issns & catalog_issn_set) else "Prospect / Whitespace"

    # --- SECTION A: OUTGOING PUBLISHING ---
    st.markdown("### 📤 Part 1: Outgoing Authorship (Where Researchers Publish)")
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
            fig_pub_live.update_traces(hovertemplate="<b>%{customdata[0]}</b><br>Publisher: %{y}<br>Works: %{x:,}<extra></extra>")
            fig_pub_live.update_layout(
                yaxis=dict(autorange="reversed", title="", automargin=True),
                xaxis_title="Publications",
                height=420,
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
            df_target_venues["Catalog Fit"] = df_target_venues.apply(_check_fit, axis=1)
            if catalog_issn_set:
                match_cnt = int((df_target_venues["Catalog Fit"] == "✅ In Your Catalog").sum())
                st.success(
                    f"Catalog Match: **{match_cnt} of Top {len(df_target_venues)}** publishing venues match your uploaded ISSNs."
                )

            disp_venues = df_target_venues.drop(columns=["Source_ID", "All_ISSNs"])
            st.dataframe(disp_venues, use_container_width=True, hide_index=True, height=370)
            st.download_button(
                label=f"⬇️ Download Top Publishing Venues ({short_axis_map[target_short]}) CSV",
                data=disp_venues.to_csv(index=False).encode("utf-8"),
                file_name=f"top_publishing_venues_{selected_ids[target_short]}.csv",
                mime="text/csv",
            )
        else:
            st.info("No publishing venue records returned for this organization.")

    # --- SECTION B: INCOMING CITED CONTENT CONSUMPTION ---
    st.divider()
    st.markdown(
        f"### 📥 Part 2: Incoming Content Consumption — Most Cited Publishers & Journals ({short_axis_map[target_short]})"
    )
    st.caption(
        f"Analyzes the bibliography reference lists (`referenced_works`) of {cited_sample_cnt} recent publications from **{target_short}** to show which publishers and journals their researchers read and cite most."
    )

    col_cp1, col_cp2 = st.columns([1.05, 1.15])
    with col_cp1:
        st.markdown("#### 🏛️ Top Publishers Cited in Reference Lists")
        if not df_cited_pubs_org.empty:
            fig_cpub_live = px.bar(
                df_cited_pubs_org.head(12),
                x="Citations in Bibliographies",
                y="Publisher",
                orientation="h",
                text="Citations in Bibliographies",
                color_discrete_sequence=["#0D9488"],
            )
            fig_cpub_live.update_traces(textposition="outside")
            fig_cpub_live.update_layout(
                yaxis=dict(autorange="reversed", title="", automargin=True),
                xaxis_title="Cited References Count",
                height=420,
                margin=dict(t=20, b=30, l=10, r=40),
            )
            st.plotly_chart(fig_cpub_live, use_container_width=True, config=PLOTLY_CONFIG)
        else:
            st.info("No bibliography reference data available for this organization.")

    with col_cp2:
        st.markdown(f"#### 📚 Top 25 Cited Journals & Book Series ({short_axis_map[target_short]})")
        if not df_cited_venues_org.empty:
            df_cv_disp = df_cited_venues_org.copy()
            df_cv_disp["Catalog Fit"] = df_cv_disp.apply(_check_fit, axis=1)
            if catalog_issn_set:
                cmatch_cnt = int((df_cv_disp["Catalog Fit"] == "✅ In Your Catalog").sum())
                st.success(
                    f"Demand Match: **{cmatch_cnt} of Top {len(df_cv_disp)}** most-cited journals are in your Catalog ISSNs."
                )
            df_cv_clean = df_cv_disp.drop(columns=["All_ISSNs"])
            st.dataframe(df_cv_clean, use_container_width=True, hide_index=True, height=370)
            st.download_button(
                label=f"⬇️ Download Most Cited Journals ({short_axis_map[target_short]}) CSV",
                data=df_cv_clean.to_csv(index=False).encode("utf-8"),
                file_name=f"most_cited_journals_{selected_ids[target_short]}.csv",
                mime="text/csv",
            )
        else:
            st.info("No cited journal records available.")


# =============================================================================
# VIEW 4: TOP RESEARCHERS DIRECTORY + INDIVIDUAL CITED PUBLISHERS INSPECTOR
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
        disp_authors = df_authors.drop(columns=["Author_ID"])
        st.dataframe(
            disp_authors,
            use_container_width=True,
            hide_index=True,
            height=500,
            column_config={
                "ORCID": st.column_config.LinkColumn("ORCID", display_text="ORCID ↗"),
                "Faculty Lookup": st.column_config.LinkColumn("Directory Search", display_text="Find Email ↗"),
                "OpenAlex Profile": st.column_config.LinkColumn("OpenAlex Profile", display_text="View Profile ↗"),
            },
        )
        st.download_button(
            label=f"⬇️ Download Top {len(disp_authors)} Researchers ({author_inst_clean}) CSV",
            data=disp_authors.to_csv(index=False).encode("utf-8"),
            file_name=f"top_{len(disp_authors)}_authors_{author_inst_id}.csv",
            mime="text/csv",
        )

        # --- INDIVIDUAL RESEARCHER CITED PUBLISHERS & CONTENT CONSUMPTION ---
        st.divider()
        st.markdown("#### 🔍 Individual Researcher Content Consumption (Most Cited Publishers & Journals)")
        st.caption(
            "Select any researcher above to inspect which publishers and journals they cite most across their recent bibliographies."
        )
        author_choice_map = {
            f"#{r['Rank']} {r['Author Name']} (h-index: {r['h-index']})": (r["Author_ID"], r["Author Name"])
            for _, r in df_authors.iterrows()
        }
        chosen_author_label = st.selectbox(
            "Select Researcher to Inspect Cited Publishers:",
            options=["Choose a researcher from the list above..."] + list(author_choice_map.keys()),
        )
        if chosen_author_label != "Choose a researcher from the list above...":
            sel_aid, sel_aname = author_choice_map[chosen_author_label]
            with st.spinner(f"Scanning {sel_aname}'s bibliography reference lists..."):
                df_acpubs, df_acvenues, a_sample_cnt = fetch_cited_publishers_for_author(
                    sel_aid, sample_size=80, api_key_str=current_api_key
                )
            if not df_acpubs.empty:
                st.caption(f"Analyzed {a_sample_cnt} recent works authored by **{sel_aname}**.")
                ac1, ac2 = st.columns([1.0, 1.2])
                with ac1:
                    fig_ac = px.bar(
                        df_acpubs.head(10),
                        x="Citations in Bibliographies",
                        y="Publisher",
                        orientation="h",
                        text="Citations in Bibliographies",
                        color_discrete_sequence=["#2563EB"],
                    )
                    fig_ac.update_traces(textposition="outside")
                    fig_ac.update_layout(
                        title=f"Top Publishers Cited by {sel_aname}",
                        yaxis=dict(autorange="reversed", title="", automargin=True),
                        height=380,
                        margin=dict(t=40, b=20, l=10, r=35),
                    )
                    st.plotly_chart(fig_ac, use_container_width=True, config=PLOTLY_CONFIG)
                with ac2:
                    st.markdown(f"**Top Journals & Book Series Cited by {sel_aname}**")
                    st.dataframe(
                        df_acvenues.drop(columns=["All_ISSNs"]),
                        use_container_width=True,
                        hide_index=True,
                        height=350,
                    )
            else:
                st.info(f"No bibliography reference links indexed for {sel_aname}.")

        if chosen_author_label != "Choose a researcher from the list above...":
            sel_aid_sc, sel_aname_sc = author_choice_map[chosen_author_label]
            render_author_self_citation_panel(
                author_short_id=sel_aid_sc,
                author_name=sel_aname_sc,
                api_key_str=current_api_key,
            )
    else:
        st.info("No authors found for this organization and subject combination.")


# =============================================================================
# VIEW 5: COMPREHENSIVE EXECUTIVE SALES VISIT BRIEFING REPORT
# =============================================================================
elif active_view == "📄 Sales Visit Report":
    st.subheader("📄 Comprehensive Executive Visit Briefing Dossier")
    st.caption(
        "Combines all active filters, multi-organization KPI snapshots, interactive/printable charts, subject-wise bifurcation, subfield drill-down, outgoing publishers, and incoming cited publishers/journals—without individual researcher names."
    )

    rep_col1, rep_col2 = st.columns(2)
    with rep_col1:
        prepared_by_input = st.text_input(
            "Prepared By (Your Name / Organization):",
            value="iGroup Institutional Outreach & Research Intelligence Team",
        )
    with rep_col2:
        visit_purpose_input = st.text_input(
            "Meeting / Visit Subtitle:",
            value=f"{active_country_name} Executive Research Benchmarking & Institutional Engagement Briefing",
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

    with st.spinner("Generating multi-filter charts, subject bifurcation, publisher mix & cited content report..."):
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
                futures = [pool.submit(_fetch_filtered_bundle, cn, selected_ids[cn]) for cn in rep_selected_orgs]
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

        df_rep_cpubs, df_rep_cvenues, rep_cited_sample = fetch_cited_publishers_for_institution(
            selected_ids[effective_target],
            year_range,
            include_children,
            issn_filter_str=issn_filter_str,
            field_id_filter=active_field_id,
            sample_size=150,
            api_key_str=current_api_key,
        )

        active_filters_list = [
            f"Country: {active_country_name} ({active_cc})",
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
            df_cited_pubs_target=df_rep_cpubs,
            df_cited_venues_target=df_rep_cvenues,
            cited_sample_count=rep_cited_sample,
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
        file_name=f"{active_cc}_Executive_Research_Briefing_{safe_slug}.html",
        mime="text/html",
        type="primary",
    )

    st.markdown("#### 👁️ Live Interactive Report Preview")
    st.components.v1.html(report_html_str, height=960, scrolling=True)


# =============================================================================
# VIEW 6: STRATEGIC R&D FOCUS, DATASETS/STANDARDS & PATENTS REPORT
# =============================================================================
elif active_view == "🚀 Strategic R&D Focus":
    st.subheader(f"🚀 Strategic R&D Focus & Commercial Investment Signals: {target_short}")
    st.caption(
        "Dedicated intelligence report tracking where an organization is actively focusing its R&D—using OpenAlex's 4,516-topic velocity, supporting DOI citations, non-journal datasets & technical standards, global patent assignee lookups, acknowledged grant funders, and external R&D partners."
    )

    rd_col1, rd_col2, rd_col3 = st.columns([1.05, 1.0, 1.05])
    with rd_col1:
        rd_org = st.selectbox(
            "Select Target Organization to Analyze:",
            options=selected_names,
            index=selected_names.index(target_short) if target_short in selected_names else 0,
        )

    rd_inst_id = selected_ids[rd_org]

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
            value="iGroup Strategic Research Intelligence & Product Advisory Team",
        )

    rd_field_id = rd_field_opts[rd_field_choice]

    with st.spinner(f"Analyzing niche topic acceleration, datasets/standards, grant funders & R&D partners for {rd_org}..."):
        rd_details = fetch_institution_details(rd_inst_id, current_api_key)
        rd_bundle = fetch_strategic_rd_intelligence(
            rd_inst_id,
            year_range,
            include_children,
            issn_filter_str=issn_filter_str,
            field_id_filter=rd_field_id,
            api_key_str=current_api_key,
        )
        rd_report_html = build_strategic_rd_report_html(
            target_org=rd_org,
            target_category=type_map[rd_org],
            target_details=rd_details,
            intel_bundle=rd_bundle,
            year_range=year_range,
            include_children=include_children,
            field_scope_label=rd_field_choice,
            prepared_by=rd_prepared_by.strip() or "Strategic Research Intelligence Team",
        )

    rd_slug = re.sub(r"[^A-Za-z0-9]+", "_", rd_org).strip("_")[:40]
    st.download_button(
        label=f"📥 Download Strategic R&D Focus Report — {rd_org} (Print / PDF Ready)",
        data=rd_report_html.encode("utf-8"),
        file_name=f"{active_cc}_Strategic_RD_Focus_{rd_slug}.html",
        mime="text/html",
        type="primary",
    )

    st.markdown("#### 👁️ Live Strategic R&D Intelligence Preview")
    st.components.v1.html(rd_report_html, height=960, scrolling=True)
elif active_view == "📰 News Tracker":
    render_news_tracker_view(
        selected_names=selected_names,
        target_short=target_short,
        core_results=core_results,
        active_country_name=active_country_name,
        active_cc=active_cc,
    )
