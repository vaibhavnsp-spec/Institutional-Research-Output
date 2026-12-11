import os
import re
import json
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


@st.cache_data(ttl=21600, show_spinner=False)
def fetch_all_active_indian_institutions(api_key_str: str = "") -> pd.DataFrame:
    """
    Fetch ALL Indian organizations (Academic, Corporate, Government, Healthcare, etc.)
    in OpenAlex with >= 1 research work (filter=country_code:IN,works_count:>0), sorted A -> Z.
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
        raw_type = (item.get("type") or "other").strip().lower()
        type_label = TYPE_DISPLAY_LABELS.get(raw_type, raw_type.title())

        base_label = f"{name} — {city}" if city else name
        records.append(
            {
                "id": short_id,
                "name": name,
                "city": city,
                "type_raw": raw_type,
                "type_label": type_label,
                "label": f"{base_label} [{type_label}]",
                "works_count": works_cnt,
            }
        )

    if api_key_str:
        cursor = "*"
        while cursor:
            data = oa_get(
                "/institutions",
                {
                    "filter": "country_code:IN,works_count:>0",
                    "per_page": 200,
                    "cursor": cursor,
                    "select": "id,display_name,geo,works_count,type",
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
                    "select": "id,display_name,geo,works_count,type",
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
    return ",".join(filters)


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_yearly_output(
    inst_id: str,
    year_range: tuple,
    include_children: bool,
    issn_filter_str: str = "",
    api_key_str: str = "",
) -> pd.DataFrame:
    f_str = build_works_filter(inst_id, year_range, include_children, issn_filter_str)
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
) -> dict:
    f_str = build_works_filter(inst_id, year_range, include_children, issn_filter_str)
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
    f_str = build_works_filter(inst_id, year_range, include_children, issn_filter_str)
    if field_id_filter:
        f_str += f",primary_topic.field.id:{field_id_filter}"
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
# EXECUTIVE SALES VISIT BRIEFING REPORT GENERATOR (WITH EMBEDDED PLOTLY CHARTS)
# -----------------------------------------------------------------------------
def build_executive_visit_report_html(
    selected_names: list,
    target_org: str,
    df_summary: pd.DataFrame,
    df_all_years: pd.DataFrame,
    df_oa: pd.DataFrame,
    df_fields_all: pd.DataFrame,
    df_authors_report: pd.DataFrame,
    year_range: tuple,
    total_group_works: int,
    prepared_by: str = "Institutional Outreach & Research Intelligence Team",
    visit_purpose: str = "Executive Research Benchmarking & Institutional Engagement Briefing",
) -> str:
    """Builds an executive print-ready HTML/PDF briefing report with embedded Plotly charts and all selected organizations."""
    esc = html.escape
    today_str = datetime.now().strftime("%d %B %Y")
    num_orgs = len(selected_names)

    target_row = df_summary[df_summary["Organization"] == target_org].iloc[0]
    target_works = int(target_row["Period Works"])
    target_oa_pct = float(target_row["OA Share (%)"])
    target_h = int(target_row["h-index"])
    target_2yr = float(target_row["2-Yr Mean Citedness"])
    target_cat = str(target_row["Category"])
    target_share = round((target_works / total_group_works * 100), 1) if total_group_works > 0 else 0.0

    ranked_summary = df_summary.sort_values("Period Works", ascending=False).reset_index(drop=True)
    target_rank = int(ranked_summary[ranked_summary["Organization"] == target_org].index[0]) + 1

    # Header Title & Badges: Show ALL selected organizations when > 1
    if num_orgs == 1:
        hero_title = esc(target_org)
        hero_badges_html = f'<span class="org-pill focus-org">{esc(target_org)} ({esc(target_cat)})</span>'
    else:
        hero_title = f"Comparative Research Intelligence Briefing ({num_orgs} Organizations)"
        pills = []
        for org_n in selected_names:
            is_focus = org_n == target_org
            cls = "org-pill focus-org" if is_focus else "org-pill"
            star = "★ Focus: " if is_focus else ""
            pills.append(f'<span class="{cls}">{star}{esc(org_n)}</span>')
        hero_badges_html = "".join(pills)

    # Dynamic talking points
    df_t_yr = df_all_years[df_all_years["Institute"] == target_org].sort_values("Year")
    growth_insight = "Steady scholarly output maintained across the selected evaluation period."
    if len(df_t_yr) >= 2:
        first_yr = int(df_t_yr.iloc[0]["Year"])
        first_cnt = int(df_t_yr.iloc[0]["Works"])
        last_idx = -2 if (int(df_t_yr.iloc[-1]["Year"]) == datetime.now().year and len(df_t_yr) >= 3) else -1
        last_yr = int(df_t_yr.iloc[last_idx]["Year"])
        last_cnt = int(df_t_yr.iloc[last_idx]["Works"])
        if first_cnt > 0 and last_yr > first_yr:
            pct_chg = round(((last_cnt - first_cnt) / first_cnt) * 100, 1)
            direction = "expanded" if pct_chg >= 0 else "shifted"
            growth_insight = (
                f"<strong>{esc(target_org)}</strong> annual output {direction} by <strong>{pct_chg:+.1f}%</strong> "
                f"(from {first_cnt:,} works in {first_yr} to {last_cnt:,} works in {last_yr})."
            )

    df_target_fields = (
        df_fields_all[df_fields_all["Institute"] == target_org].sort_values("Works", ascending=False)
        if not df_fields_all.empty
        else pd.DataFrame()
    )

    top_domain_insight = "Multi-disciplinary research portfolio across core science and engineering fields."
    if not df_target_fields.empty and target_works > 0:
        top_f = df_target_fields.iloc[0]
        top_f_name = str(top_f["Subject"])
        top_f_cnt = int(top_f["Works"])
        top_f_share = round((top_f_cnt / target_works) * 100, 1)
        second_f_txt = ""
        if len(df_target_fields) > 1:
            sec_f = df_target_fields.iloc[1]
            second_f_txt = f", followed by <strong>{esc(str(sec_f['Subject']))}</strong> ({int(sec_f['Works']):,} works)"
        top_domain_insight = (
            f"Primary research stronghold at {esc(target_org)} is <strong>{esc(top_f_name)}</strong> "
            f"({top_f_cnt:,} publications, <strong>{top_f_share}%</strong> of output){second_f_txt}."
        )

    oa_insight = (
        f"<strong>{target_oa_pct}%</strong> of {esc(target_org)} publications are Open Access—indicating high global visibility "
        "and strong faculty engagement with international publishing."
        if target_oa_pct >= 35.0
        else f"<strong>{target_oa_pct}%</strong> of {esc(target_org)} output is Open Access, while <strong>{round(100 - target_oa_pct, 1)}%</strong> "
        "is published in subscription/hybrid journals where library access directly supports faculty output."
    )

    peer_insight = (
        f"<strong>{esc(target_org)}</strong> ranks <strong>#{target_rank} of {num_orgs}</strong> selected organizations with "
        f"<strong>{target_share}%</strong> share of the cohort's combined <strong>{total_group_works:,}</strong> publications."
        if num_orgs > 1
        else f"Generated <strong>{target_works:,}</strong> indexed publications during {year_range[0]}–{year_range[1]} "
        f"with an institutional <em>h</em>-index of <strong>{target_h}</strong>."
    )

    # -------------------------------------------------------------------------
    # BUILD EMBEDDED PLOTLY CHARTS (JSON SPECS RENDERED IN BROWSER & PDF)
    # -------------------------------------------------------------------------
    # Chart 1: Peer Cohort Share Donut Chart
    fig_pie = px.pie(
        ranked_summary,
        names="ShortName",
        values="Period Works",
        hole=0.42,
        color_discrete_sequence=CHART_COLORS,
    )
    pull_vals = [0.07 if org == target_org else 0.0 for org in ranked_summary["Organization"]]
    fig_pie.update_traces(
        pull=pull_vals,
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

    # Chart 2: Year-over-Year Trajectory Line Graph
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

    # Chart 3: Open Access vs Subscription Mix Stacked Bar Chart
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

    # Chart 4: Top Research Subjects Bar Chart (Grouped across cohort if >1, or Focus Org top 10)
    if not df_fields_all.empty:
        top8_subjects = (
            df_fields_all.groupby("Subject")["Works"]
            .sum()
            .sort_values(ascending=False)
            .head(8)
            .index.tolist()
        )
        df_sub_chart = df_fields_all[df_fields_all["Subject"].isin(top8_subjects)]
        fig_subj = px.bar(
            df_sub_chart,
            x="Works",
            y="Subject",
            color="ShortName",
            orientation="h",
            barmode="group" if num_orgs <= 5 else "stack",
            color_discrete_sequence=CHART_COLORS,
        )
        fig_subj.update_layout(
            yaxis=dict(autorange="reversed", title="", tickfont=dict(size=10)),
            xaxis_title="Publications",
            legend=dict(title="", orientation="h", yanchor="top", y=-0.22, xanchor="center", x=0.5, font=dict(size=9.5)),
            margin=dict(t=15, b=75, l=10, r=15),
            height=320,
            paper_bgcolor="white",
            plot_bgcolor="#F8FAFC",
        )
    else:
        fig_subj = px.bar(title="No subject data available")
    subj_json = fig_subj.to_json()

    # Scorecard table rows
    scorecard_rows_html = ""
    for idx, r in ranked_summary.iterrows():
        org_n = str(r["Organization"])
        is_target = org_n == target_org
        tr_style = 'style="background:#EFF6FF;font-weight:600;"' if is_target else ""
        w_cnt = int(r["Period Works"])
        share_p = round((w_cnt / total_group_works * 100), 1) if total_group_works > 0 else 0.0
        star_tag = "★ " if is_target else ""
        scorecard_rows_html += f"""
        <tr {tr_style}>
            <td>{idx+1}</td>
            <td>{star_tag}{esc(org_n)}</td>
            <td>{esc(str(r['Category']))}</td>
            <td style="text-align:right;">{w_cnt:,}</td>
            <td style="text-align:right;">{share_p}%</td>
            <td style="text-align:right;">{r['OA Share (%)']}%</td>
            <td style="text-align:center;">{int(r['h-index'])}</td>
            <td style="text-align:right;">{r['2-Yr Mean Citedness']}</td>
        </tr>
        """

    # Key Researchers table rows
    author_rows_html = ""
    if not df_authors_report.empty:
        for _, ar in df_authors_report.iterrows():
            email_val = str(ar.get("Email (from Publications)", "—"))
            email_cell = (
                f'<a href="mailto:{esc(email_val)}" style="color:#1D4ED8;text-decoration:none;">{esc(email_val)}</a>'
                if "@" in email_val
                else "—"
            )
            org_col_html = f"<td>{esc(str(ar['Organization']))}</td>" if "Organization" in ar else ""
            author_rows_html += f"""
            <tr>
                <td style="text-align:center;">{int(ar['Rank'])}</td>
                <td><strong>{esc(str(ar['Author Name']))}</strong></td>
                {org_col_html}
                <td>{email_cell}</td>
                <td style="text-align:center;"><strong>{int(ar['h-index'])}</strong></td>
                <td style="text-align:right;">{int(ar['Total Citations']):,}</td>
                <td>{esc(str(ar['Top Research Topics']))}</td>
            </tr>
            """
    else:
        author_rows_html = '<tr><td colspan="7" style="text-align:center;color:#64748B;">No author records available.</td></tr>'

    author_org_th = "<th>Organization</th>" if "Organization" in df_authors_report.columns else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>Executive Research Intelligence Briefing — {esc(target_org)}</title>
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
    max-width: 1020px;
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
    max-width: 1020px;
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
    margin-bottom: 14px;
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
  .hero-meta {{
    padding-top: 10px;
    border-top: 1px solid rgba(255,255,255,0.22);
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    color: #E0F2FE;
  }}
  .content {{ padding: 24px 32px; }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 12px;
    margin-bottom: 20px;
  }}
  .kpi-card {{
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-top: 4px solid #1D4ED8;
    border-radius: 8px;
    padding: 12px 14px;
  }}
  .kpi-title {{
    font-size: 10.5px;
    font-weight: 600;
    color: #64748B;
    text-transform: uppercase;
    letter-spacing: 0.4px;
  }}
  .kpi-val {{
    font-size: 22px;
    font-weight: 800;
    color: #0F172A;
    margin: 3px 0;
  }}
  .kpi-sub {{
    font-size: 11.5px;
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
    margin: 20px 0 10px 0;
    border-bottom: 2px solid #E2E8F0;
    padding-bottom: 5px;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 11.5px;
    margin-bottom: 18px;
  }}
  th {{
    background: #1E3A8A;
    color: #FFFFFF;
    text-align: left;
    padding: 7px 9px;
    font-weight: 600;
  }}
  td {{
    padding: 6px 9px;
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
    .page-break {{ page-break-before: always; }}
    .chart-card {{ break-inside: avoid; }}
  }}
</style>
</head>
<body>
  <div class="print-toolbar">
    <span><strong>Executive Research Intelligence Briefing</strong> — Interactive charts & print-ready PDF layout</span>
    <button class="print-btn" onclick="window.print()">🖨️ Print / Save as PDF</button>
  </div>

  <div class="sheet">
    <div class="hero">
      <h1>{hero_title}</h1>
      <p class="hero-sub">{esc(visit_purpose)} • Evaluation Window: <strong>{year_range[0]}–{year_range[1]}</strong></p>
      <div class="org-pills">{hero_badges_html}</div>
      <div class="hero-meta">
        <span>Prepared by: <strong>{esc(prepared_by)}</strong></span>
        <span>Date: <strong>{today_str}</strong> • Source: OpenAlex ROR-Linked Index</span>
      </div>
    </div>

    <div class="content">
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-title">{esc(compact_axis_name(target_org, 22))} Output</div>
          <div class="kpi-val">{target_works:,}</div>
          <div class="kpi-sub">All-time: {int(target_row['All-Time Works']):,} works</div>
        </div>
        <div class="kpi-card" style="border-top-color:#0D9488;">
          <div class="kpi-title">Cohort Output Share</div>
          <div class="kpi-val">{target_share}%</div>
          <div class="kpi-sub">Rank #{target_rank} of {num_orgs} selected</div>
        </div>
        <div class="kpi-card" style="border-top-color:#16A34A;">
          <div class="kpi-title">Open Access Rate</div>
          <div class="kpi-val">{target_oa_pct}%</div>
          <div class="kpi-sub">{int(target_row['Open Access Works']):,} OA publications</div>
        </div>
        <div class="kpi-card" style="border-top-color:#D97706;">
          <div class="kpi-title">Institutional h-index</div>
          <div class="kpi-val">{target_h}</div>
          <div class="kpi-sub">{target_2yr} cites/paper (2-yr mean)</div>
        </div>
      </div>

      <div class="talking-box">
        <h3>💡 Executive Insights & Campus / Client Visit Talking Points</h3>
        <ul>
          <li>{peer_insight}</li>
          <li>{growth_insight}</li>
          <li>{top_domain_insight}</li>
          <li>{oa_insight}</li>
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
          <h3>🔬 Top Research Fields Comparison</h3>
          <div id="chart_subj" style="width:100%;height:320px;"></div>
        </div>
      </div>

      <div class="page-break"></div>
      <h2 class="sec-head">📋 Complete Peer Scorecard Comparison ({year_range[0]}–{year_range[1]})</h2>
      <table>
        <thead>
          <tr>
            <th style="width:40px;">#</th>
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

      <h2 class="sec-head">🎓 Key High-Impact Researchers & Contacts</h2>
      <table>
        <thead>
          <tr>
            <th style="text-align:center;width:45px;">Rank</th>
            <th>Researcher Name</th>
            {author_org_th}
            <th>Corresponding Email</th>
            <th style="text-align:center;width:65px;">h-index</th>
            <th style="text-align:right;width:85px;">Citations</th>
            <th>Primary Research Domains</th>
          </tr>
        </thead>
        <tbody>
          {author_rows_html}
        </tbody>
      </table>

      <div class="footer-note">
        <span>Data powered by OpenAlex (ROR-verified institutional roll-up).</span>
        <span>Generated on {today_str} for executive institutional engagement.</span>
      </div>
    </div>
  </div>

<script>
  const cfg = {{responsive: true, displayModeBar: false}};
  const pieSpec = {pie_json};
  const lineSpec = {line_json};
  const oaSpec = {oa_json};
  const subjSpec = {subj_json};

  Plotly.newPlot('chart_pie', pieSpec.data, pieSpec.layout, cfg);
  Plotly.newPlot('chart_line', lineSpec.data, lineSpec.layout, cfg);
  Plotly.newPlot('chart_oa', oaSpec.data, oaSpec.layout, cfg);
  Plotly.newPlot('chart_subj', subjSpec.data, subjSpec.layout, cfg);
</script>
</body>
</html>"""


# -----------------------------------------------------------------------------
# SESSION STATE FOR CHECKBOX SELECTION (MAX 10)
# -----------------------------------------------------------------------------
if "checked_inst_ids" not in st.session_state:
    st.session_state["checked_inst_ids"] = []


# -----------------------------------------------------------------------------
# SIDEBAR: CATEGORY FILTER + SINGLE ALPHABETICAL CHECKBOX DROPDOWN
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

    if allowed_types and not df_all_insts.empty:
        df_category_filtered = df_all_insts[df_all_insts["type_raw"].isin(allowed_types)].copy()
    else:
        df_category_filtered = df_all_insts.copy()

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
            f"Showing **{total_in_category:,}** organizations in selected category (A → Z). Check up to **{MAX_SELECTED_INSTITUTES}**."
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
            if st.button("Clear", use_container_width=True):
                st.session_state["checked_inst_ids"] = []
                st.rerun()

        if selected_count >= MAX_SELECTED_INSTITUTES:
            st.warning(f"Maximum {MAX_SELECTED_INSTITUTES} organizations selected. Uncheck one to add another.")

        if quick_filter.strip():
            mask = df_category_filtered["label"].str.contains(quick_filter.strip(), case=False, na=False)
            view_df = df_category_filtered[mask].copy()
        else:
            view_df = df_category_filtered.copy()

        checked_set = set(st.session_state["checked_inst_ids"])
        if checked_set:
            checked_rows = df_all_insts[df_all_insts["id"].isin(checked_set)]
            unchecked_rows = view_df[~view_df["id"].isin(checked_set)]
            display_df = pd.concat([checked_rows, unchecked_rows], ignore_index=True)
        else:
            display_df = view_df.reset_index(drop=True)

        editor_df = pd.DataFrame(
            {
                "Select": display_df["id"].isin(checked_set),
                "Organization (A–Z)": display_df["label"],
                "Works": display_df["works_count"],
                "id": display_df["id"],
            }
        )

        edited_df = st.data_editor(
            editor_df,
            hide_index=True,
            use_container_width=True,
            height=360,
            disabled=["Organization (A–Z)", "Works", "id"],
            column_order=["Select", "Organization (A–Z)", "Works"],
            column_config={
                "Select": st.column_config.CheckboxColumn(
                    "✓",
                    help="Check up to 10 organizations",
                    default=False,
                    width="small",
                ),
                "Organization (A–Z)": st.column_config.TextColumn(
                    "Organization (Alphabetical)",
                    width="large",
                ),
                "Works": st.column_config.NumberColumn(
                    "Papers",
                    format="%d",
                    width="small",
                ),
            },
            key="inst_checkbox_editor",
        )

        newly_checked_ids = edited_df.loc[edited_df["Select"], "id"].tolist()
        if len(newly_checked_ids) > MAX_SELECTED_INSTITUTES:
            st.toast(f"Limit reached: Maximum {MAX_SELECTED_INSTITUTES} organizations allowed.", icon="⚠️")
            st.rerun()
        elif set(newly_checked_ids) != checked_set:
            ordered_updated = [i for i in st.session_state["checked_inst_ids"] if i in newly_checked_ids]
            for i in newly_checked_ids:
                if i not in ordered_updated:
                    ordered_updated.append(i)
            st.session_state["checked_inst_ids"] = ordered_updated
            st.rerun()

    col_meta1, col_meta2 = st.columns([2.2, 1])
    with col_meta1:
        st.caption(f"📚 **{total_in_category:,}** in category ({total_all:,} total in India)")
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

    with st.expander("🔑 Optional: OpenAlex API Key"):
        st.text_input(
            "API Key (press Enter, then click Refresh)",
            type="password",
            key="user_api_key",
        )


# -----------------------------------------------------------------------------
# MAIN DASHBOARD HEADER & EMPTY-STATE PROMPT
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

if not checked_ids:
    st.info(
        "👈 Choose an **Organization Category** (or keep All Organizations) in the left sidebar, open **Select Organizations (Max 10)**, and tick checkboxes for 1 to 10 organizations to generate comparative charts, subject breakdowns, Top Researchers, and printable Executive Visit Reports."
    )
    st.stop()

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
    type_map[full_n] = meta["type_label"]

top_ctrl1, top_ctrl2 = st.columns([1.3, 1.7])
with top_ctrl1:
    if len(selected_names) > 1:
        target_short = st.selectbox(
            "🎯 Highlighted Focus Organization (for Report & KPIs):",
            options=selected_names,
            index=0,
        )
    else:
        target_short = selected_names[0]

with top_ctrl2:
    active_view = st.radio(
        "🧭 Analytics View:",
        options=[
            "📈 Executive Share & Trends",
            "🔬 Subject-Wise Comparative",
            "🎓 Top Researchers Directory",
            "📄 Sales Visit Briefing Report",
        ],
        horizontal=True,
    )

# -----------------------------------------------------------------------------
# PARALLEL CORE DATA FETCHING (FAST FOR UP TO 10 ORGANIZATIONS)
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
target_row = df_summary[df_summary["Organization"] == target_short].iloc[0]
target_works = int(target_row["Period Works"])
target_share_pct = round((target_works / total_group_works * 100), 1) if total_group_works > 0 else 0.0
peer_only = df_summary[df_summary["Organization"] != target_short]
peer_avg_works = int(peer_only["Period Works"].mean()) if not peer_only.empty else target_works
delta_vs_peer = (
    round(((target_works - peer_avg_works) / peer_avg_works * 100), 1)
    if peer_avg_works > 0
    else 0.0
)

# -----------------------------------------------------------------------------
# TOP EXECUTIVE KPI STRIP
# -----------------------------------------------------------------------------
k1, k2, k3, k4 = st.columns(4)
k1.metric(
    label=f"📄 {short_axis_map[target_short]} ({year_range[0]}–{year_range[1]})",
    value=f"{target_works:,}",
    delta=f"{delta_vs_peer:+.1f}% vs. Peer Avg" if not peer_only.empty else f"{target_row['Category']} Sector",
)
k2.metric(
    label=f"🥧 Share Across {len(selected_names)} Org(s)",
    value=f"{target_share_pct}%",
    delta=f"Out of {total_group_works:,} total papers",
    delta_color="off",
)
k3.metric(
    label="🔓 Open Access Share",
    value=f"{target_row['OA Share (%)']}%",
    delta=f"{int(target_row['Open Access Works']):,} OA works",
    delta_color="normal",
)
k4.metric(
    label="🏆 Organizational h-index / 2-Yr Impact",
    value=f"{target_row['h-index']}",
    delta=f"{target_row['2-Yr Mean Citedness']} cites/paper (2-yr)",
    delta_color="off",
)

st.divider()

# =============================================================================
# VIEW 1: EXECUTIVE SHARE & TRENDS
# =============================================================================
if active_view == "📈 Executive Share & Trends":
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
# VIEW 2: SUBJECT-WISE COMPARATIVE
# =============================================================================
elif active_view == "🔬 Subject-Wise Comparative":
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
# VIEW 3: TOP RESEARCHERS DIRECTORY (50 / 100 / 200 / 500 + EMAILS)
# =============================================================================
elif active_view == "🎓 Top Researchers Directory":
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
# VIEW 4: EXECUTIVE SALES VISIT BRIEFING REPORT (PRINTABLE / PDF DOSSIER)
# =============================================================================
elif active_view == "📄 Sales Visit Briefing Report":
    st.subheader("📄 Executive Campus / Client Visit Briefing Dossier")
    st.caption(
        "Includes all selected organizations in the header, 4 embedded interactive/printable charts (Cohort Share Donut, YoY Trend Line, Open Access Mix, and Top Research Fields), executive talking points, and key researchers with emails."
    )

    rep_col1, rep_col2, rep_col3 = st.columns([1.1, 1.1, 1.0])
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
    with rep_col3:
        author_scope = st.selectbox(
            "Researchers Table Scope:",
            options=[
                f"Top 15 at Focus Org ({short_axis_map[target_short]})",
                "Top 5 per Selected Organization",
            ],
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

    with st.spinner("Compiling full multi-organization charts & researcher contacts for report..."):
        # Fetch subject breakdowns for ALL selected organizations in parallel
        rep_subject_frames = []
        with ThreadPoolExecutor(max_workers=min(10, len(selected_names))) as pool:
            futures = [pool.submit(_fetch_field_for_rep, cn, iid) for cn, iid in selected_ids.items()]
            for fut in as_completed(futures):
                res_df = fut.result()
                if not res_df.empty:
                    rep_subject_frames.append(res_df)
        df_rep_fields_all = pd.concat(rep_subject_frames, ignore_index=True) if rep_subject_frames else pd.DataFrame()

        # Fetch authors based on user's chosen scope
        if author_scope.startswith("Top 15"):
            df_rep_authors = fetch_top_authors(
                selected_ids[target_short],
                inst_display_name=target_short,
                sort_metric="summary_stats.h_index:desc",
                limit=15,
                extract_emails=True,
                api_key_str=current_api_key,
            )
        else:
            all_org_author_frames = []
            for cn in selected_names:
                df_a = fetch_top_authors(
                    selected_ids[cn],
                    inst_display_name=cn,
                    sort_metric="summary_stats.h_index:desc",
                    limit=5,
                    extract_emails=True,
                    api_key_str=current_api_key,
                )
                if not df_a.empty:
                    df_a = df_a.copy()
                    df_a.insert(2, "Organization", short_axis_map[cn])
                    all_org_author_frames.append(df_a)
            df_rep_authors = pd.concat(all_org_author_frames, ignore_index=True) if all_org_author_frames else pd.DataFrame()

        report_html_str = build_executive_visit_report_html(
            selected_names=selected_names,
            target_org=target_short,
            df_summary=df_summary,
            df_all_years=df_all_years,
            df_oa=df_oa,
            df_fields_all=df_rep_fields_all,
            df_authors_report=df_rep_authors,
            year_range=year_range,
            total_group_works=total_group_works,
            prepared_by=prepared_by_input.strip() or "Research Intelligence Team",
            visit_purpose=visit_purpose_input.strip() or "Executive Research Benchmarking Briefing",
        )

    safe_slug = re.sub(r"[^A-Za-z0-9]+", "_", target_short).strip("_")[:40]
    st.download_button(
        label=f"📥 Download Complete Executive Visit Report ({len(selected_names)} Org(s) — Print / PDF Ready)",
        data=report_html_str.encode("utf-8"),
        file_name=f"Executive_Research_Briefing_{safe_slug}.html",
        mime="text/html",
        type="primary",
    )

    st.markdown("#### 👁️ Live Interactive Report Preview")
    st.components.v1.html(report_html_str, height=840, scrolling=True)
