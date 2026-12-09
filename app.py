import os
import re
import time
import requests
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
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
        font-size: 2.0rem;
        font-weight: 700;
        color: #1E3A8A;
        margin-bottom: 0.2rem;
    }
    .sub-header {
        font-size: 1.05rem;
        color: #475569;
        margin-bottom: 1.2rem;
    }
    div[data-testid="stMetric"] {
        background-color: #F8FAFC;
        border: 1px solid #E2E8F0;
        padding: 14px 18px;
        border-radius: 10px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

BASE_URL = "https://api.openalex.org"

# Curated quick-start Indian institutions (Verified OpenAlex Institution IDs)
PRESET_INSTITUTES = {
    "Indian Institute of Science (IISc Bengaluru)": "I59270414",
    "Indian Institute of Technology Delhi (IIT Delhi)": "I68891433",
    "Indian Institute of Technology Bombay (IIT Bombay)": "I162827531",
    "Indian Institute of Technology Madras (IIT Madras)": "I24676775",
    "Indian Institute of Technology Kanpur (IIT Kanpur)": "I94234084",
    "Indian Institute of Technology Kharagpur (IIT Kharagpur)": "I145894827",
    "University of Delhi": "I110166357",
    "Jawaharlal Nehru University (JNU)": "I152429107",
    "All India Institute of Medical Sciences (AIIMS New Delhi)": "I63739035",
    "Banaras Hindu University (BHU)": "I91357014",
    "Panjab University": "I51452335",
    "IISER Pune": "I149521062",
}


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


def oa_get(endpoint: str, params: dict) -> dict:
    """Wrapper for OpenAlex REST API with polite retries and optional API key."""
    url = f"{BASE_URL}{endpoint}"
    req_params = dict(params)
    api_key = get_api_key()
    if api_key:
        req_params["api_key"] = api_key
    else:
        req_params.setdefault("mailto", "research-analytics@example.org")

    for attempt in range(3):
        try:
            resp = requests.get(url, params=req_params, timeout=25)
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 429:
                time.sleep(1.2 * (attempt + 1))
                continue
            resp.raise_for_status()
        except requests.RequestException:
            if attempt == 2:
                return {}
            time.sleep(0.8)
    return {}


@st.cache_data(ttl=3600, show_spinner=False)
def search_indian_institutions(query: str) -> dict:
    """Search OpenAlex for institutions in India matching query."""
    if not query or len(query.strip()) < 2:
        return {}
    data = oa_get(
        "/institutions",
        {
            "search": query.strip(),
            "filter": "country_code:IN",
            "per_page": 20,
            "select": "id,display_name,ror,works_count,cited_by_count,geo",
        },
    )
    results = {}
    for item in data.get("results", []):
        short_id = item["id"].replace("https://openalex.org/", "")
        city = (item.get("geo") or {}).get("city", "")
        label = f"{item['display_name']} ({city})" if city else item["display_name"]
        results[label] = short_id
    return results


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_institution_details(inst_id: str) -> dict:
    data = oa_get(
        f"/institutions/{inst_id}",
        {
            "select": "id,display_name,ror,homepage_url,works_count,cited_by_count,summary_stats,geo,associated_institutions"
        },
    )
    return data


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
    inst_id: str, year_range: tuple, include_children: bool, issn_filter_str: str = ""
) -> pd.DataFrame:
    f_str = build_works_filter(inst_id, year_range, include_children, issn_filter_str)
    data = oa_get(
        "/works",
        {
            "filter": f_str,
            "group_by": "publication_year",
            "per_page": 200,
        },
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
    inst_id: str, year_range: tuple, include_children: bool, issn_filter_str: str = ""
) -> dict:
    f_str = build_works_filter(inst_id, year_range, include_children, issn_filter_str)
    data = oa_get(
        "/works",
        {
            "filter": f_str,
            "group_by": "open_access.is_oa",
        },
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


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_top_authors(
    inst_id: str,
    sort_metric: str = "summary_stats.h_index:desc",
    topic_field_id: str = "",
    limit: int = 50,
) -> pd.DataFrame:
    filters = [f"last_known_institutions.id:{inst_id}"]
    if topic_field_id:
        filters.append(f"topics.field.id:{topic_field_id}")

    data = oa_get(
        "/authors",
        {
            "filter": ",".join(filters),
            "sort": sort_metric,
            "per_page": limit,
            "select": "id,display_name,orcid,works_count,cited_by_count,summary_stats,topics,last_known_institutions",
        },
    )
    rows = []
    for idx, author in enumerate(data.get("results", []), start=1):
        stats = author.get("summary_stats") or {}
        topics = [t.get("display_name", "") for t in (author.get("topics") or [])[:3]]
        orcid_raw = author.get("orcid") or ""
        orcid_clean = orcid_raw.replace("https://orcid.org/", "") if orcid_raw else "—"
        oa_url = author.get("id", "")

        rows.append(
            {
                "Rank": idx,
                "Author Name": author.get("display_name", "Unknown"),
                "h-index": int(stats.get("h_index") or 0),
                "i10-index": int(stats.get("i10_index") or 0),
                "Total Works": int(author.get("works_count") or 0),
                "Total Citations": int(author.get("cited_by_count") or 0),
                "2-Yr Mean Citedness": round(float(stats.get("2yr_mean_citedness") or 0.0), 2),
                "Top Research Topics": ", ".join(topics) if topics else "—",
                "ORCID": orcid_clean,
                "OpenAlex Profile": oa_url,
            }
        )
    return pd.DataFrame(rows)


def parse_uploaded_issns(uploaded_file) -> str:
    """Extract up to 50 valid ISSNs from an uploaded CSV/TXT for API filtering."""
    if uploaded_file is None:
        return ""
    raw_text = uploaded_file.getvalue().decode("utf-8", errors="ignore")
    found = re.findall(r"\b\d{4}-\d{3}[\dXx]\b", raw_text)
    unique_issns = list(dict.fromkeys([x.upper() for x in found]))[:50]
    return "|".join(unique_issns)


# -----------------------------------------------------------------------------
# SIDEBAR CONTROLS
# -----------------------------------------------------------------------------
with st.sidebar:
    st.header("🏛️ Institute & Filter Setup")

    # Search live Indian institutes
    search_term = st.text_input(
        "🔍 Search Any Indian Institute (OpenAlex)",
        placeholder="e.g., Amity, VIT, Manipal, CSIR, Anna Univ...",
    )
    dynamic_matches = search_indian_institutions(search_term) if search_term else {}

    all_inst_options = {**PRESET_INSTITUTES, **dynamic_matches}
    option_names = list(all_inst_options.keys())

    target_name = st.selectbox(
        "🎯 Primary Institute (Dean Showcase)",
        options=option_names,
        index=1 if len(option_names) > 1 else 0,  # Default: IIT Delhi
    )

    default_peers = [
        name
        for name in [
            "Indian Institute of Science (IISc Bengaluru)",
            "Indian Institute of Technology Bombay (IIT Bombay)",
            "Indian Institute of Technology Madras (IIT Madras)",
        ]
        if name != target_name and name in option_names
    ][:3]

    peer_names = st.multiselect(
        "⚖️ Peer / Competitor Institutes (Up to 5)",
        options=[n for n in option_names if n != target_name],
        default=default_peers,
        max_selections=5,
    )

    st.divider()
    year_range = st.slider(
        "📅 Publication Window",
        min_value=2010,
        max_value=2026,
        value=(2018, 2026),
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
            "API Key (for higher rate limits)",
            type="password",
            key="user_api_key",
        )


# -----------------------------------------------------------------------------
# MAIN DASHBOARD HEADER & DATA FETCHING
# -----------------------------------------------------------------------------
st.markdown(
    '<div class="main-header">📊 Indian Institutional Research Intelligence Portal</div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="sub-header">Executive benchmarking, subject-level competitive share, and Top-50 researcher analytics powered by OpenAlex</div>',
    unsafe_allow_html=True,
)

selected_names = [target_name] + peer_names
selected_ids = {name: all_inst_options[name] for name in selected_names}
target_id = selected_ids[target_name]

with st.spinner("Fetching live bibliometric intelligence from OpenAlex..."):
    yearly_frames = []
    oa_rows = []
    summary_rows = []

    for name, iid in selected_ids.items():
        details = fetch_institution_details(iid)
        df_yr = fetch_yearly_output(iid, year_range, include_children, issn_filter_str)
        oa_dict = fetch_oa_breakdown(iid, year_range, include_children, issn_filter_str)

        period_works = int(df_yr["Works"].sum()) if not df_yr.empty else 0
        oa_count = oa_dict["Open Access"]
        oa_pct = round((oa_count / period_works * 100), 1) if period_works > 0 else 0.0
        stats = details.get("summary_stats") or {}

        if not df_yr.empty:
            df_yr = df_yr.copy()
            df_yr["Institute"] = name
            yearly_frames.append(df_yr)

        oa_rows.append(
            {
                "Institute": name,
                "Open Access": oa_count,
                "Closed / Toll Access": oa_dict["Closed / Toll Access"],
            }
        )

        summary_rows.append(
            {
                "Institute": name,
                "OpenAlex ID": iid,
                "Period Works": period_works,
                "Open Access Works": oa_count,
                "OA Share (%)": oa_pct,
                "All-Time Works": int(details.get("works_count") or 0),
                "All-Time Citations": int(details.get("cited_by_count") or 0),
                "Institute h-index": int(stats.get("h_index") or 0),
                "2-Yr Mean Citedness": round(float(stats.get("2yr_mean_citedness") or 0.0), 2),
            }
        )

df_summary = pd.DataFrame(summary_rows)
df_all_years = pd.concat(yearly_frames, ignore_index=True) if yearly_frames else pd.DataFrame()
df_oa = pd.DataFrame(oa_rows)

total_group_works = int(df_summary["Period Works"].sum())
target_row = df_summary[df_summary["Institute"] == target_name].iloc[0]
target_works = int(target_row["Period Works"])
target_share_pct = round((target_works / total_group_works * 100), 1) if total_group_works > 0 else 0.0
peer_only = df_summary[df_summary["Institute"] != target_name]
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
    label=f"📄 {target_name.split('(')[0].strip()} Output ({year_range[0]}–{year_range[1]})",
    value=f"{target_works:,}",
    delta=f"{delta_vs_peer:+.1f}% vs. Peer Avg" if not peer_only.empty else "Baseline",
)
k2.metric(
    label="🥧 Share of Selected Group Output",
    value=f"{target_share_pct}%",
    delta=f"Out of {total_group_works:,} group papers",
    delta_color="off",
)
k3.metric(
    label="🔓 Open Access Share",
    value=f"{target_row['OA Share (%)']}%",
    delta=f"{int(target_row['Open Access Works']):,} OA works",
    delta_color="normal",
)
k4.metric(
    label="🏆 Institutional h-index / 2-Yr Impact",
    value=f"{target_row['Institute h-index']}",
    delta=f"{target_row['2-Yr Mean Citedness']} cites/paper (2-yr)",
    delta_color="off",
)

st.divider()

# -----------------------------------------------------------------------------
# MAIN TABS
# -----------------------------------------------------------------------------
tab1, tab2, tab3 = st.tabs(
    [
        "📈 Executive Share & Trends",
        "🔬 Subject-Wise Comparative",
        "🎓 Top 50 Researchers (Per Institute)",
    ]
)

# =============================================================================
# TAB 1: EXECUTIVE SHARE & TRENDS (PIE CHART, LINE GRAPH, OA STACKED BAR)
# =============================================================================
with tab1:
    c_left, c_right = st.columns([1.05, 1.35])

    with c_left:
        st.subheader("🥧 Share of Research Output")
        if total_group_works > 0:
            pull_values = [0.08 if inst == target_name else 0.0 for inst in df_summary["Institute"]]
            fig_pie = px.pie(
                df_summary,
                names="Institute",
                values="Period Works",
                hole=0.42,
                color_discrete_sequence=px.colors.qualitative.Bold,
            )
            fig_pie.update_traces(
                pull=pull_values,
                textposition="inside",
                textinfo="percent+label",
                hovertemplate="<b>%{label}</b><br>Publications: %{value:,}<br>Share: %{percent}<extra></extra>",
            )
            fig_pie.update_layout(
                showlegend=False,
                margin=dict(t=20, b=20, l=10, r=10),
                height=400,
            )
            st.plotly_chart(fig_pie, use_container_width=True)
        else:
            st.info("No works found for the selected filters.")

    with c_right:
        st.subheader("📉 Year-over-Year Publication Trajectory")
        if not df_all_years.empty:
            fig_line = px.line(
                df_all_years,
                x="Year",
                y="Works",
                color="Institute",
                markers=True,
                color_discrete_sequence=px.colors.qualitative.Bold,
            )
            fig_line.update_traces(line=dict(width=3), marker=dict(size=8))
            fig_line.update_layout(
                xaxis=dict(dtick=1),
                yaxis_title="Publications Count",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                margin=dict(t=40, b=20, l=10, r=10),
                height=400,
                hovermode="x unified",
            )
            st.plotly_chart(fig_line, use_container_width=True)
        else:
            st.info("Insufficient yearly data to plot trend lines.")

    c_oa, c_tbl = st.columns([1, 1.4])
    with c_oa:
        st.subheader("🔓 Open Access vs. Subscription Mix")
        if not df_oa.empty:
            df_oa_melt = df_oa.melt(
                id_vars="Institute",
                value_vars=["Open Access", "Closed / Toll Access"],
                var_name="Access Model",
                value_name="Publications",
            )
            fig_oa = px.bar(
                df_oa_melt,
                x="Institute",
                y="Publications",
                color="Access Model",
                barmode="stack",
                color_discrete_map={
                    "Open Access": "#10B981",
                    "Closed / Toll Access": "#64748B",
                },
            )
            fig_oa.update_layout(
                xaxis_title="",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                margin=dict(t=40, b=20, l=10, r=10),
                height=340,
            )
            st.plotly_chart(fig_oa, use_container_width=True)

    with c_tbl:
        st.subheader("📋 Executive Summary Scorecard")
        display_summary = df_summary.drop(columns=["OpenAlex ID"]).copy()
        display_summary["Share of Group (%)"] = display_summary["Period Works"].apply(
            lambda w: round((w / total_group_works * 100), 1) if total_group_works > 0 else 0.0
        )
        st.dataframe(display_summary, use_container_width=True, hide_index=True, height=280)
        st.download_button(
            label="⬇️ Download Executive Comparison (CSV)",
            data=display_summary.to_csv(index=False).encode("utf-8"),
            file_name="institutional_benchmarking_summary.csv",
            mime="text/csv",
        )


# =============================================================================
# TAB 2: SUBJECT-WISE COMPARATIVE (GROUPED BAR, RADAR/SUBFIELD DRILLDOWN)
# =============================================================================
with tab2:
    st.subheader("🔬 Broad Academic Field Comparison")
    subject_frames = []
    for name, iid in selected_ids.items():
        df_sub = fetch_subject_breakdown(
            iid,
            year_range,
            include_children,
            level="primary_topic.field.id",
            issn_filter_str=issn_filter_str,
        )
        if not df_sub.empty:
            df_sub["Institute"] = name
            subject_frames.append(df_sub)

    if subject_frames:
        df_fields_all = pd.concat(subject_frames, ignore_index=True)

        # Top 12 fields across the group for clean visual comparison
        top_field_names = (
            df_fields_all.groupby("Subject")["Works"]
            .sum()
            .sort_values(ascending=False)
            .head(12)
            .index.tolist()
        )
        df_top_fields = df_fields_all[df_fields_all["Subject"].isin(top_field_names)]

        fig_sub_bar = px.bar(
            df_top_fields,
            x="Subject",
            y="Works",
            color="Institute",
            barmode="group",
            color_discrete_sequence=px.colors.qualitative.Bold,
        )
        fig_sub_bar.update_layout(
            xaxis_title="",
            yaxis_title="Publications",
            xaxis_tickangle=-25,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            height=450,
            margin=dict(t=40, b=40),
        )
        st.plotly_chart(fig_sub_bar, use_container_width=True)

        # Pivot table showing Target Institute Share in every field
        pivot_fields = (
            df_fields_all.pivot_table(
                index="Subject", columns="Institute", values="Works", fill_value=0, aggfunc="sum"
            )
            .reset_index()
        )
        inst_cols = [c for c in selected_names if c in pivot_fields.columns]
        pivot_fields["Group Total"] = pivot_fields[inst_cols].sum(axis=1)
        if target_name in pivot_fields.columns:
            pivot_fields[f"{target_name.split('(')[0].strip()} Share (%)"] = (
                pivot_fields[target_name] / pivot_fields["Group Total"] * 100
            ).round(1)
        pivot_fields = pivot_fields.sort_values("Group Total", ascending=False)

        col_s1, col_s2 = st.columns([1.35, 1.0])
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
            st.markdown("#### 🎯 Target Institute Subject Distribution")
            df_target_fields = df_fields_all[df_fields_all["Institute"] == target_name].sort_values(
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
                fig_target_pie.update_traces(textposition="inside", textinfo="percent+label")
                fig_target_pie.update_layout(
                    showlegend=False, height=380, margin=dict(t=10, b=10, l=10, r=10)
                )
                st.plotly_chart(fig_target_pie, use_container_width=True)

        # Subfield Drill-Down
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
            sub_drill_frames = []
            for name, iid in selected_ids.items():
                df_sf = fetch_subject_breakdown(
                    iid,
                    year_range,
                    include_children,
                    level="primary_topic.subfield.id",
                    field_id_filter=chosen_fid,
                    issn_filter_str=issn_filter_str,
                )
                if not df_sf.empty:
                    df_sf["Institute"] = name
                    sub_drill_frames.append(df_sf)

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
                    color="Institute",
                    orientation="h",
                    barmode="group",
                    color_discrete_sequence=px.colors.qualitative.Bold,
                )
                fig_sf.update_layout(
                    yaxis=dict(autorange="reversed", title=""),
                    xaxis_title="Publications",
                    height=420,
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                )
                st.plotly_chart(fig_sf, use_container_width=True)
    else:
        st.warning("No subject metadata returned for the current filters.")


# =============================================================================
# TAB 3: TOP 50 RESEARCHERS (PER INSTITUTE)
# =============================================================================
with tab3:
    st.subheader("🎓 Top 50 Affiliated Researchers Leaderboard")
    a_col1, a_col2, a_col3 = st.columns([1.3, 1.0, 1.0])

    with a_col1:
        author_inst_name = st.selectbox(
            "Select Institute to View Top 50 Authors:",
            options=selected_names,
            index=0,
        )
    with a_col2:
        rank_by = st.selectbox(
            "Rank Researchers By:",
            options={
                "h-index (Highest First)": "summary_stats.h_index:desc",
                "Total Citations (Highest First)": "cited_by_count:desc",
                "Total Works (Highest First)": "works_count:desc",
            }.keys(),
        )
        sort_param = {
            "h-index (Highest First)": "summary_stats.h_index:desc",
            "Total Citations (Highest First)": "cited_by_count:desc",
            "Total Works (Highest First)": "works_count:desc",
        }[rank_by]

    with a_col3:
        # Optional field filter for authors
        field_filter_options = {"All Subjects / Departments": ""}
        if subject_frames:
            for s_name, s_id in field_map.items():
                field_filter_options[s_name] = s_id
        selected_author_field = st.selectbox(
            "Filter Researchers by Subject:",
            options=list(field_filter_options.keys()),
        )

    author_inst_id = selected_ids[author_inst_name]
    author_field_id = field_filter_options[selected_author_field]

    with st.spinner(f"Loading Top 50 researchers for {author_inst_name}..."):
        df_authors = fetch_top_authors(
            author_inst_id,
            sort_metric=sort_param,
            topic_field_id=author_field_id,
            limit=50,
        )

    if not df_authors.empty:
        # Horizontal bar chart of Top 15 authors for presentation impact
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
            hover_data=["h-index", "i10-index", "Total Works", "Total Citations", "Top Research Topics"],
        )
        fig_authors.update_traces(textposition="outside")
        fig_authors.update_layout(
            title=f"Top 15 Researchers at {author_inst_name} ({rank_by})",
            yaxis=dict(autorange="reversed", title=""),
            height=460,
            margin=dict(t=45, b=20, l=10, r=40),
        )
        st.plotly_chart(fig_authors, use_container_width=True)

        st.markdown(f"#### 📋 Complete Top {len(df_authors)} Researchers Directory")
        st.dataframe(
            df_authors,
            use_container_width=True,
            hide_index=True,
            height=500,
            column_config={
                "OpenAlex Profile": st.column_config.LinkColumn(
                    "OpenAlex Profile", display_text="View Profile ↗"
                ),
            },
        )
        st.download_button(
            label=f"⬇️ Download Top {len(df_authors)} Authors ({author_inst_name}) CSV",
            data=df_authors.to_csv(index=False).encode("utf-8"),
            file_name=f"top_50_authors_{author_inst_id}.csv",
            mime="text/csv",
        )
    else:
        st.info("No authors found for this institution and subject combination.")