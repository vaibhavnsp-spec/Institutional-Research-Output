import io
import re
from datetime import datetime
from collections import Counter
import pandas as pd
import requests
import streamlit as st

OPENALEX_BASE = "https://api.openalex.org"

IGROUP_COUNTRIES = {
    "India (IN)": "IN",
    "Thailand (TH)": "TH",
    "Singapore (SG)": "SG",
    "Malaysia (MY)": "MY",
    "Indonesia (ID)": "ID",
    "Philippines (PH)": "PH",
    "Vietnam (VN)": "VN",
    "Taiwan (TW)": "TW",
    "South Korea (KR)": "KR",
    "Japan (JP)": "JP",
    "Australia (AU)": "AU",
    "Hong Kong (HK)": "HK",
    "All Countries (Global)": "ALL",
}


def _oa_get(url: str, params: dict | None = None, api_key: str = "", timeout: int = 25):
    p = dict(params or {})
    if api_key.strip():
        p["api_key"] = api_key.strip()
    resp = requests.get(url, params=p, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def _normalize_id(oa_id: str) -> str:
    return oa_id.rstrip("/").split("/")[-1] if oa_id else ""


@st.cache_data(ttl=21600, show_spinner=False)
def resolve_journal_candidates(query: str, api_key: str = "") -> list[dict]:
    """Resolves an ISSN directly or returns up to 8 matching journals by name."""
    q = query.strip()
    if not q:
        return []

    # Direct ISSN match (e.g., 0036-8075 or 00368075)
    issn_match = re.fullmatch(r"(\d{4})-?(\d{3}[\dXx])", q)
    if issn_match:
        issn = f"{issn_match.group(1)}-{issn_match.group(2).upper()}"
        try:
            data = _oa_get(f"{OPENALEX_BASE}/sources/issn:{issn}", api_key=api_key)
            return [_format_source(data)]
        except requests.RequestException:
            return []

    data = _oa_get(
        f"{OPENALEX_BASE}/sources",
        params={"search": q, "filter": "type:journal", "per-page": 8},
        api_key=api_key,
    )
    return [_format_source(s) for s in data.get("results", [])]


def _format_source(s: dict) -> dict:
    return {
        "id": _normalize_id(s.get("id", "")),
        "name": s.get("display_name", "Unknown Journal"),
        "issn_l": s.get("issn_l") or "",
        "publisher": s.get("host_organization_name") or "—",
        "works_count": s.get("works_count", 0),
        "cited_by_count": s.get("cited_by_count", 0),
        "is_oa": "Yes" if s.get("is_oa") else "No",
    }


@st.cache_data(ttl=21600, show_spinner=False)
def fetch_top_competitor_journals(
    source_id: str, start_year: int, end_year: int, top_n: int = 5, api_key: str = ""
) -> list[dict]:
    """Finds global competitor journals sharing the target journal's primary subfield."""
    # 1. Identify target journal's dominant subfield in the selected window
    topic_data = _oa_get(
        f"{OPENALEX_BASE}/works",
        params={
            "filter": f"primary_location.source.id:{source_id},publication_year:{start_year}-{end_year}",
            "group_by": "primary_topic.subfield.id",
            "per-page": 5,
        },
        api_key=api_key,
    )
    groups = topic_data.get("group_by", [])
    if not groups:
        return []
    subfield_id = _normalize_id(groups[0].get("key", ""))
    if not subfield_id:
        return []

    # 2. Find the top journals publishing in that same subfield globally
    peer_data = _oa_get(
        f"{OPENALEX_BASE}/works",
        params={
            "filter": f"primary_topic.subfield.id:{subfield_id},primary_location.source.type:journal,publication_year:{start_year}-{end_year}",
            "group_by": "primary_location.source.id",
            "per-page": 25,
        },
        api_key=api_key,
    )
    peer_ids = []
    for g in peer_data.get("group_by", []):
        sid = _normalize_id(g.get("key", ""))
        if sid and sid != source_id:
            peer_ids.append(sid)
        if len(peer_ids) >= top_n:
            break

    if not peer_ids:
        return []

    # 3. Fetch metadata for those top 5 competitor journals in one call
    src_data = _oa_get(
        f"{OPENALEX_BASE}/sources",
        params={"filter": f"openalex:{'|'.join(peer_ids)}", "per-page": top_n},
        api_key=api_key,
    )
    src_map = {_normalize_id(s.get("id", "")): _format_source(s) for s in src_data.get("results", [])}
    return [src_map[pid] for pid in peer_ids if pid in src_map]


@st.cache_data(ttl=21600, show_spinner=False)
def fetch_citing_institutes_for_journal(
    source_id: str,
    start_year: int,
    end_year: int,
    country_code: str = "IN",
    sample_size: int = 300,
    api_key: str = "",
) -> pd.DataFrame:
    """
    Pulls top-cited papers from a journal in [start_year, end_year],
    then batches cites:W1|W2|... (max 100 per call) grouped by institution.
    """
    per_page = 100
    pages = max(1, sample_size // per_page)
    work_ids = []

    for page in range(1, pages + 1):
        data = _oa_get(
            f"{OPENALEX_BASE}/works",
            params={
                "filter": f"primary_location.source.id:{source_id},publication_year:{start_year}-{end_year}",
                "sort": "cited_by_count:desc",
                "select": "id",
                "per-page": per_page,
                "page": page,
            },
            api_key=api_key,
        )
        results = data.get("results", [])
        if not results:
            break
        work_ids.extend([_normalize_id(w.get("id", "")) for w in results if w.get("id")])
        if len(results) < per_page:
            break

    if not work_ids:
        return pd.DataFrame()

    inst_counts = Counter()
    inst_names = {}

    # OpenAlex allows up to 100 OR (|) IDs per filter
    for i in range(0, len(work_ids), 100):
        batch = work_ids[i : i + 100]
        flt = f"cites:{'|'.join(batch)},publication_year:{start_year}-{end_year}"
        if country_code != "ALL":
            flt += f",institutions.country_code:{country_code}"

        gdata = _oa_get(
            f"{OPENALEX_BASE}/works",
            params={
                "filter": flt,
                "group_by": "authorships.institutions.id",
                "per-page": 100,
            },
            api_key=api_key,
        )
        for g in gdata.get("group_by", []):
            iid = _normalize_id(g.get("key", ""))
            if not iid:
                continue
            inst_counts[iid] += g.get("count", 0)
            inst_names[iid] = g.get("key_display_name") or iid

    if not inst_counts:
        return pd.DataFrame()

    rows = [
        {"Institution ID": iid, "Institution": inst_names[iid], "Citing Papers": cnt}
        for iid, cnt in inst_counts.most_common(50)
    ]
    df = pd.DataFrame(rows)
    total = df["Citing Papers"].sum()
    df["Share (%)"] = (df["Citing Papers"] / total * 100).round(1) if total else 0.0
    df.insert(0, "Rank", range(1, len(df) + 1))
    return df

@st.cache_data(ttl=21600, show_spinner=False)
def fetch_citing_papers_evidence(
    source_id: str,
    start_year: int,
    end_year: int,
    country_code: str = "IN",
    institution_id: str = "",
    sample_size: int = 300,
    max_papers: int = 50,
    api_key: str = "",
) -> pd.DataFrame:
    per_page = 100
    pages = max(1, sample_size // per_page)
    work_ids = []

    for page in range(1, pages + 1):
        data = _oa_get(
            f"{OPENALEX_BASE}/works",
            params={
                "filter": f"primary_location.source.id:{source_id},publication_year:{start_year}-{end_year}",
                "sort": "cited_by_count:desc",
                "select": "id",
                "per-page": per_page,
                "page": page,
            },
            api_key=api_key,
        )
        results = data.get("results", [])
        if not results:
            break
        work_ids.extend([_normalize_id(w.get("id", "")) for w in results if w.get("id")])
        if len(results) < per_page:
            break

    if not work_ids:
        return pd.DataFrame()

    rows = []
    seen_ids = set()

    for i in range(0, len(work_ids), 100):
        batch = work_ids[i : i + 100]
        flt = f"cites:{'|'.join(batch)},publication_year:{start_year}-{end_year}"
        if country_code != "ALL":
            flt += f",institutions.country_code:{country_code}"
        if institution_id:
            flt += f",authorships.institutions.id:{institution_id}"

        pdata = _oa_get(
            f"{OPENALEX_BASE}/works",
            params={
                "filter": flt,
                "sort": "publication_year:desc",
                "select": "id,title,publication_year,doi,authorships",
                "per-page": min(max_papers, 100),
            },
            api_key=api_key,
        )

        for w in pdata.get("results", []):
            wid = _normalize_id(w.get("id", ""))
            if wid in seen_ids:
                continue
            seen_ids.add(wid)
        title = (w.get("title") or "Untitled").strip()
        year = w.get("publication_year") or ""
        link = w.get("doi") or w.get("id") or ""

        authors_list = []
        target_inst_names = set()
        for a in w.get("authorships", []):
            name = (a.get("author") or {}).get("display_name")
            if name:
                authors_list.append(name)
            for inst in a.get("institutions", []):
                iid = _normalize_id(inst.get("id", ""))
                if not institution_id or iid == institution_id:
                    if inst.get("display_name"):
                        target_inst_names.add(inst["display_name"])

        rows.append(
            {
                "Paper Title": title,
                "Year": year,
                "Authors": ", ".join(authors_list[:10]) + (" et al." if len(authors_list) > 10 else ""),
                "Citing Institution(s)": ", ".join(sorted(target_inst_names)[:3]) or "—",
                "Paper Link": link,
            }
        )

    return pd.DataFrame(rows)
def render_journal_competitor_finder(default_country_code: str = "IN", api_key: str = ""):
    st.subheader("🎯 Journal & Competitor Reverse-Citation Lead Finder")
    st.caption(
        "Enter any journal name or ISSN to see which institutions cite it most—and which "
        "institutions are citing its top 5 global competitor journals."
    )

    c1, c2, c3, c4 = st.columns([2.6, 1.3, 1.1, 1.0])
    with c1:
        query = st.text_input(
            "Journal Name or ISSN",
            placeholder="e.g., Science, 0036-8075, or Journal of the American Chemical Society",
            key="jcf_query",
        )
    with c2:
        country_labels = list(IGROUP_COUNTRIES.keys())
        default_idx = next(
            (i for i, k in enumerate(country_labels) if IGROUP_COUNTRIES[k] == default_country_code),
            0,
        )
        selected_country_label = st.selectbox("Country / Territory", country_labels, index=default_idx, key="jcf_country")
        country_code = IGROUP_COUNTRIES[selected_country_label]
    with c3:
        window_label = st.selectbox("Citation Window", ["Last 2 Years", "Last 5 Years"], key="jcf_window")
    with c4:
        sample_size = st.selectbox("Sample Depth", [200, 300, 500], index=1, key="jcf_depth")

    yr_now = datetime.now().year
    start_year = yr_now - 1 if window_label == "Last 2 Years" else yr_now - 4

    if not query.strip():
        st.info("Enter a journal name or ISSN above to get started.")
        return

    try:
        candidates = resolve_journal_candidates(query, api_key=api_key)
    except requests.RequestException as exc:
        st.error(f"OpenAlex lookup failed: {exc}")
        return

    if not candidates:
        st.warning("No matching journal found. Try an exact ISSN or a shorter journal name.")
        return

    if len(candidates) == 1:
        target = candidates[0]
    else:
        labels = [f"{c['name']} ({c['issn_l'] or 'No ISSN'}) — {c['publisher']}" for c in candidates]
        pick = st.selectbox("Select exact journal match:", labels, key="jcf_pick")
        target = candidates[labels.index(pick)]

    if not st.button("🚀 Analyze Target & Top 5 Competitors", type="primary", key="jcf_run"):
        return

    with st.spinner(f"Analyzing {target['name']} ({start_year}–{yr_now}) in {selected_country_label}..."):
        try:
            target_df = fetch_citing_institutes_for_journal(
                target["id"], start_year, yr_now, country_code, sample_size, api_key=api_key
            )
            competitors = fetch_top_competitor_journals(
                target["id"], start_year, yr_now, top_n=5, api_key=api_key
            )

            comp_frames = {}
            for comp in competitors:
                cdf = fetch_citing_institutes_for_journal(
                    comp["id"], start_year, yr_now, country_code, sample_size, api_key=api_key
                )
                if not cdf.empty:
                    cdf = cdf.copy()
                    cdf.insert(0, "Competitor Journal", comp["name"])
                    comp_frames[comp["name"]] = cdf
        except requests.RequestException as exc:
            st.error(f"Error fetching OpenAlex data: {exc}")
            return
    run_key = f"{target['id']}|{start_year}|{yr_now}|{country_code}|{sample_size}"
    if st.button("🚀 Analyze Target & Top 5 Competitors", type="primary", key="jcf_run"):
        with st.spinner(f"Analyzing {target['name']} ({start_year}–{yr_now}) in {selected_country_label}..."):
            try:
                target_df = fetch_citing_institutes_for_journal(
                    target["id"], start_year, yr_now, country_code, sample_size, api_key=api_key
                )
                competitors = fetch_top_competitor_journals(
                    target["id"], start_year, yr_now, top_n=5, api_key=api_key
                )

                comp_frames = {}
                for comp in competitors:
                    cdf = fetch_citing_institutes_for_journal(
                        comp["id"], start_year, yr_now, country_code, sample_size, api_key=api_key
                    )
                    if not cdf.empty:
                        cdf = cdf.copy()
                        cdf.insert(0, "Competitor Journal", comp["name"])
                        comp_frames[comp["name"]] = cdf

                st.session_state["jcf_results"] = {
                    "run_key": run_key,
                    "target_df": target_df,
                    "competitors": competitors,
                    "comp_frames": comp_frames,
                }
            except requests.RequestException as exc:
                st.error(f"Error fetching OpenAlex data: {exc}")
                return

    saved = st.session_state.get("jcf_results")
    if not saved or saved.get("run_key") != run_key:
        return

    target_df = saved["target_df"]
    competitors = saved["competitors"]
    comp_frames = saved["comp_frames"]
    # --- Section 1: Target Journal ---
    st.markdown(f"### 1. Target Journal: {target['name']} ({target['issn_l'] or 'No ISSN'})")
    st.caption(
        f"Publisher: **{target['publisher']}** | Open Access: **{target['is_oa']}** | "
        f"Window: **{start_year}–{yr_now}** | Territory: **{selected_country_label}**"
    )
    if target_df.empty:
        st.info(f"No citing institutions found for {target['name']} in {selected_country_label} for {start_year}–{yr_now}.")
    else:
        col_chart, col_tbl = st.columns([1, 1.2])
        with col_chart:
            st.bar_chart(target_df.head(15).set_index("Institution")["Citing Papers"])
        with col_tbl:
            st.dataframe(target_df[["Rank", "Institution", "Citing Papers", "Share (%)"]], use_container_width=True, hide_index=True)

    # --- Section 2: Top 5 Competitor Journals Matrix ---
    st.markdown("### 2. Top 5 Global Competitor Journals")
    comp_matrix_df = pd.DataFrame(competitors).rename(
        columns={
            "name": "Journal Name",
            "issn_l": "ISSN-L",
            "publisher": "Publisher",
            "works_count": "Total Works",
            "cited_by_count": "Total Citations",
            "is_oa": "Open Access",
        }
    ) if competitors else pd.DataFrame()

    if comp_matrix_df.empty:
        st.info("Could not identify competitor journals for this source in the selected window.")
    else:
        st.dataframe(
            comp_matrix_df[["Journal Name", "ISSN-L", "Publisher", "Total Works", "Total Citations", "Open Access"]],
            use_container_width=True,
            hide_index=True,
        )

    # --- Section 3: Competitor Citing Institutions ---
    st.markdown(f"### 3. Institutions in {selected_country_label} Citing the Top 5 Competitors")
    all_comp_df = pd.concat(comp_frames.values(), ignore_index=True) if comp_frames else pd.DataFrame()
    if all_comp_df.empty:
        st.info(f"No citing institution data found for the competitor journals in {selected_country_label}.")
    else:
        view_options = ["All 5 Competitors (Combined)"] + list(comp_frames.keys())
        view_pick = st.selectbox("View citing institutions for:", view_options, key="jcf_comp_view")
        if view_pick == "All 5 Competitors (Combined)":
            combined = (
                all_comp_df.groupby(["Institution ID", "Institution"], as_index=False)["Citing Papers"]
                .sum()
                .sort_values("Citing Papers", ascending=False)
                .head(50)
            )
            combined.insert(0, "Rank", range(1, len(combined) + 1))
            st.dataframe(combined[["Rank", "Institution", "Citing Papers"]], use_container_width=True, hide_index=True)
        else:
            cdf = comp_frames[view_pick]
            st.dataframe(cdf[["Rank", "Institution", "Citing Papers", "Share (%)"]], use_container_width=True, hide_index=True)
    # --- Section 4: Evidence — Citing Paper Links & Authors ---
    st.markdown("### 4. Citing Paper Links & Author Names (Evidence for Outreach)")
    st.caption(
        "Pick an institution from the ranked tables above to pull exact citing paper links "
        "and author names—for either your Target Journal or any Top 5 Competitor."
    )

    journal_options = {f"Target: {target['name']}": target["id"]}
    for comp in competitors:
        journal_options[f"Competitor: {comp['name']}"] = comp["id"]

    ev1, ev2 = st.columns([1.4, 1.4])
    with ev1:
        selected_journal_label = st.selectbox(
            "1. Select Journal (Target or Competitor)",
            list(journal_options.keys()),
            key="jcf_ev_journal",
        )

    # Filter institutions strictly to those that cited the selected journal
    if selected_journal_label.startswith("Target:"):
        active_df = target_df
    else:
        comp_name = selected_journal_label.replace("Competitor: ", "", 1)
        active_df = comp_frames.get(comp_name, pd.DataFrame())

    inst_map = {}
    if not active_df.empty:
        for _, r in active_df.iterrows():
            inst_map[r["Institution"]] = r["Institution ID"]

    if inst_map:
        with ev2:
            selected_inst_name = st.selectbox(
                "2. Select Institution (Top citing first)",
                list(inst_map.keys()),
                key="jcf_ev_inst",
            )

        selected_source_id = journal_options[selected_journal_label]
        selected_inst_id = inst_map[selected_inst_name]

        with st.spinner(f"Fetching citing papers & authors for {selected_inst_name}..."):
            evidence_df = fetch_citing_papers_evidence(
                source_id=selected_source_id,
                start_year=start_year,
                end_year=yr_now,
                country_code=country_code,
                institution_id=selected_inst_id,
                sample_size=sample_size,
                max_papers=50,
                api_key=api_key,
            )

        if evidence_df.empty:
            st.info(f"No citing papers found for **{selected_inst_name}** citing **{selected_journal_label}**.")
        else:
            st.dataframe(
                evidence_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Paper Link": st.column_config.LinkColumn("Paper Link", display_text="Open Paper ↗")
                },
            )
    else:
        evidence_df = pd.DataFrame()
        st.info("Run an analysis above to load institutions for paper-level evidence.")
    # --- Excel Export ---
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        if not target_df.empty:
            target_df.to_excel(writer, sheet_name="Target_Citing_Insts", index=False)
        if not comp_matrix_df.empty:
            comp_matrix_df.to_excel(writer, sheet_name="Top5_Competitors", index=False)
        if not all_comp_df.empty:
            all_comp_df.to_excel(writer, sheet_name="Competitor_Citing_Insts", index=False)

    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", target["name"])[:30]
    st.download_button(
        label="📥 Download Full Report (.xlsx)",
        data=output.getvalue(),
        file_name=f"{safe_name}_{country_code}_{start_year}_{yr_now}_leads.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key="jcf_download",
    )
