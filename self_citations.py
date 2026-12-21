import time
from concurrent.futures import ThreadPoolExecutor, as_completed
import pandas as pd
import plotly.express as px
import requests
import streamlit as st

BASE_URL = "https://api.openalex.org"


def _oa_get_sc(endpoint: str, params: dict, api_key: str = "") -> dict:
    """Lightweight OpenAlex GET helper with polite retry for self-citation audits."""
    url = f"{BASE_URL}{endpoint}"
    req_params = dict(params)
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


@st.cache_data(ttl=10800, show_spinner=False)
def fetch_institution_self_citation_audit(
    inst_id: str,
    year_range: tuple,
    include_children: bool = False,
    sample_size: int = 200,
    issn_filter_str: str = "",
    api_key_str: str = "",
) -> dict:
    """
    Audit the top N most-cited works of an institution in the selected year window.
    Counts how many citations come from the SAME institution (self-citations)
    vs. researchers OUTSIDE the institution (external citations).
    """
    inst_key = (
        f"authorships.institutions.lineage:{inst_id}"
        if include_children
        else f"authorships.institutions.id:{inst_id}"
    )
    filters = [
        inst_key,
        f"publication_year:{year_range[0]}-{year_range[1]}",
        "is_paratext:false",
        "cited_by_count:>0",
    ]
    if issn_filter_str:
        filters.append(f"primary_location.source.issn:{issn_filter_str}")
    f_str = ",".join(filters)

    # 1. Fetch top N most-cited works (200 per page, max 5 pages = 1,000 works)
    pages_needed = max(1, (sample_size + 199) // 200)
    target_works = []
    for page in range(1, pages_needed + 1):
        data = _oa_get_sc(
            "/works",
            {
                "filter": f_str,
                "sort": "cited_by_count:desc",
                "per_page": 200,
                "page": page,
                "select": "id,doi,title,publication_year,cited_by_count",
            },
            api_key=api_key_str,
        )
        res = data.get("results", [])
        if not res:
            break
        target_works.extend(res)
        if len(target_works) >= sample_size or len(res) < 200:
            break

    target_works = target_works[:sample_size]
    if not target_works:
        return {"empty": True}

    work_ids = []
    work_meta = {}
    for w in target_works:
        wid = (w.get("id") or "").replace("https://openalex.org/", "")
        if not wid:
            continue
        work_ids.append(wid)
        work_meta[wid] = {
            "Title": (w.get("title") or "Untitled").strip(),
            "Year": w.get("publication_year") or "—",
            "Total Citations": int(w.get("cited_by_count") or 0),
            "DOI": w.get("doi") or w.get("id") or "",
            "Self-Citations": 0,
        }

    # 2. Check citing works from the SAME institution in parallel batches of 100
    target_set = set(work_ids)
    batches = [work_ids[i : i + 100] for i in range(0, len(work_ids), 100)]

    def _check_batch(batch_ids: list[str]) -> dict:
        cites_pipe = "|".join(batch_ids)
        b_filter = f"{inst_key},cites:{cites_pipe}"
        batch_counts = {}
        # Page through citing works from the same institute (up to 5 pages/batch)
        for pg in range(1, 6):
            data = _oa_get_sc(
                "/works",
                {
                    "filter": b_filter,
                    "per_page": 200,
                    "page": pg,
                    "select": "id,referenced_works",
                },
                api_key=api_key_str,
            )
            citing_works = data.get("results", [])
            if not citing_works:
                break
            for cw in citing_works:
                for rw in cw.get("referenced_works") or []:
                    rid = rw.replace("https://openalex.org/", "")
                    if rid in target_set:
                        batch_counts[rid] = batch_counts.get(rid, 0) + 1
            if len(citing_works) < 200:
                break
        return batch_counts

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_check_batch, b) for b in batches]
        for fut in as_completed(futs):
            b_counts = fut.result() or {}
            for rid, cnt in b_counts.items():
                if rid in work_meta:
                    work_meta[rid]["Self-Citations"] += cnt

    # 3. Clamp self-citations <= total citations and build DataFrame
    rows = []
    for wid, m in work_meta.items():
        tot = m["Total Citations"]
        slf = min(m["Self-Citations"], tot)
        ext = max(0, tot - slf)
        slf_pct = round((slf / tot * 100), 1) if tot > 0 else 0.0
        rows.append(
            {
                "Title": m["Title"],
                "Year": m["Year"],
                "Total Citations": tot,
                "Self-Citations": slf,
                "External Citations": ext,
                "Self-Citation Share (%)": slf_pct,
                "DOI": m["DOI"],
            }
        )

    df_audit = pd.DataFrame(rows).sort_values("Total Citations", ascending=False).reset_index(drop=True)
    total_cites = int(df_audit["Total Citations"].sum())
    total_self = int(df_audit["Self-Citations"].sum())
    total_ext = max(0, total_cites - total_self)

    return {
        "empty": False,
        "sample_count": len(df_audit),
        "total_citations": total_cites,
        "self_citations": total_self,
        "external_citations": total_ext,
        "self_pct": round((total_self / total_cites * 100), 1) if total_cites > 0 else 0.0,
        "ext_pct": round((total_ext / total_cites * 100), 1) if total_cites > 0 else 0.0,
        "df_works": df_audit,
    }


@st.cache_data(ttl=10800, show_spinner=False)
def fetch_author_self_citation_audit(
    author_short_id: str,
    sample_size: int = 100,
    api_key_str: str = "",
) -> dict:
    """
    Audit an individual researcher's top N most-cited works for Author Self-Citations
    (cited by papers where the same author_id appears) vs. External Citations.
    """
    data = _oa_get_sc(
        "/works",
        {
            "filter": f"authorships.author.id:{author_short_id},cited_by_count:>0",
            "sort": "cited_by_count:desc",
            "per_page": min(200, sample_size),
            "select": "id,doi,title,publication_year,cited_by_count",
        },
        api_key=api_key_str,
    )
    target_works = data.get("results", [])[:sample_size]
    if not target_works:
        return {"empty": True}

    work_ids = []
    work_meta = {}
    for w in target_works:
        wid = (w.get("id") or "").replace("https://openalex.org/", "")
        if not wid:
            continue
        work_ids.append(wid)
        work_meta[wid] = {
            "Title": (w.get("title") or "Untitled").strip(),
            "Year": w.get("publication_year") or "—",
            "Total Citations": int(w.get("cited_by_count") or 0),
            "Self-Citations": 0,
        }

    target_set = set(work_ids)
    batches = [work_ids[i : i + 100] for i in range(0, len(work_ids), 100)]

    for b in batches:
        cites_pipe = "|".join(b)
        for pg in range(1, 5):
            c_data = _oa_get_sc(
                "/works",
                {
                    "filter": f"authorships.author.id:{author_short_id},cites:{cites_pipe}",
                    "per_page": 200,
                    "page": pg,
                    "select": "id,referenced_works",
                },
                api_key=api_key_str,
            )
            c_works = c_data.get("results", [])
            if not c_works:
                break
            for cw in c_works:
                for rw in cw.get("referenced_works") or []:
                    rid = rw.replace("https://openalex.org/", "")
                    if rid in target_set:
                        work_meta[rid]["Self-Citations"] += 1
            if len(c_works) < 200:
                break

    rows = []
    for wid, m in work_meta.items():
        tot = m["Total Citations"]
        slf = min(m["Self-Citations"], tot)
        ext = max(0, tot - slf)
        rows.append(
            {
                "Title": m["Title"],
                "Year": m["Year"],
                "Total Citations": tot,
                "Self-Citations": slf,
                "External Citations": ext,
                "Self-Citation Share (%)": round((slf / tot * 100), 1) if tot > 0 else 0.0,
            }
        )

    df_a = pd.DataFrame(rows).sort_values("Total Citations", ascending=False).reset_index(drop=True)
    tot_c = int(df_a["Total Citations"].sum())
    tot_s = int(df_a["Self-Citations"].sum())
    tot_e = max(0, tot_c - tot_s)

    # Calculate estimated h-index without self-citations (on audited sample)
    ext_sorted = sorted(df_a["External Citations"].tolist(), reverse=True)
    h_ext = sum(1 for i, val in enumerate(ext_sorted, start=1) if val >= i)

    return {
        "empty": False,
        "sample_count": len(df_a),
        "total_citations": tot_c,
        "self_citations": tot_s,
        "external_citations": tot_e,
        "self_pct": round((tot_s / tot_c * 100), 1) if tot_c > 0 else 0.0,
        "ext_pct": round((tot_e / tot_c * 100), 1) if tot_c > 0 else 0.0,
        "h_without_self": h_ext,
        "df_works": df_a,
    }


def render_institution_self_citation_panel(
    inst_name: str,
    inst_id: str,
    year_range: tuple,
    include_children: bool,
    issn_filter_str: str,
    api_key_str: str,
):
    """On-demand Self-Citation Audit panel for Share & Trends view."""
    st.divider()
    st.subheader(f"🔄 Self-Citation vs. External Citation Audit — {inst_name}")
    st.caption(
        "Web of Science-style breakdown comparing citations from the **same institution** (self-citations) "
        "vs. **outside researchers** (external citations), computed on the top most-cited papers in your selected year window."
    )

    sc_c1, sc_c2 = st.columns([1.2, 1.0])
    with sc_c1:
        sample_choice = st.selectbox(
            "Sample Size (Top Most-Cited Papers to Audit):",
            options=[100, 200, 500, 1000],
            index=1,
            key=f"sc_sample_{inst_id}",
        )
    with sc_c2:
        st.write("")
        st.write("")
        run_audit = st.button(
            f"▶️ Run Self-Citation Audit ({sample_choice} Papers)",
            key=f"sc_btn_{inst_id}",
            type="primary",
            use_container_width=True,
        )

    state_key = f"sc_res_{inst_id}_{sample_choice}_{year_range[0]}_{year_range[1]}_{include_children}"
    if run_audit:
        with st.spinner(f"Auditing top {sample_choice} most-cited papers for {inst_name}..."):
            st.session_state[state_key] = fetch_institution_self_citation_audit(
                inst_id=inst_id,
                year_range=year_range,
                include_children=include_children,
                sample_size=sample_choice,
                issn_filter_str=issn_filter_str,
                api_key_str=api_key_str,
            )

    res = st.session_state.get(state_key)
    if not res:
        st.info("Click **Run Self-Citation Audit** above to calculate self-citations vs. external citations without slowing down page load.")
        return
    if res.get("empty"):
        st.warning("No cited papers found for the selected organization and year window.")
        return

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Papers Audited", f"{res['sample_count']:,}")
    m2.metric("Total Citations", f"{res['total_citations']:,}")
    m3.metric("Institutional Self-Citations", f"{res['self_citations']:,}", f"{res['self_pct']}% of total")
    m4.metric("External Citations", f"{res['external_citations']:,}", f"{res['ext_pct']}% of total")

    col_p1, col_p2 = st.columns([1.0, 1.4])
    with col_p1:
        df_pie = pd.DataFrame(
            [
                {"Type": "External Citations (Outside)", "Count": res["external_citations"]},
                {"Type": "Self-Citations (Same Institute)", "Count": res["self_citations"]},
            ]
        )
        fig = px.pie(
            df_pie,
            names="Type",
            values="Count",
            hole=0.45,
            color="Type",
            color_discrete_map={
                "External Citations (Outside)": "#10B981",
                "Self-Citations (Same Institute)": "#F59E0B",
            },
        )
        fig.update_traces(textposition="inside", textinfo="percent+label")
        fig.update_layout(showlegend=False, height=340, margin=dict(t=15, b=15, l=10, r=10))
        st.plotly_chart(fig, use_container_width=True)

    with col_p2:
        st.markdown("**Paper-by-Paper Self-Citation Breakdown**")
        st.dataframe(res["df_works"], use_container_width=True, hide_index=True, height=300)
        st.download_button(
            label=f"⬇️ Download Self-Citation Audit ({res['sample_count']} Papers) CSV",
            data=res["df_works"].to_csv(index=False).encode("utf-8"),
            file_name=f"self_citation_audit_{inst_id}_{res['sample_count']}.csv",
            mime="text/csv",
            key=f"sc_dl_{inst_id}",
        )


def render_author_self_citation_panel(
    author_short_id: str,
    author_name: str,
    api_key_str: str,
):
    """Compact Author Self-Citation audit rendered inside Top Researchers view."""
    st.markdown(f"**🔄 Author Self-Citation Check — {author_name}**")
    run_a_sc = st.button(
        f"Check Self-Citations for {author_name} (Top 100 Papers)",
        key=f"asc_btn_{author_short_id}",
    )
    a_state_key = f"asc_res_{author_short_id}"
    if run_a_sc:
        with st.spinner(f"Checking self-citations across {author_name}'s top 100 cited works..."):
            st.session_state[a_state_key] = fetch_author_self_citation_audit(
                author_short_id=author_short_id,
                sample_size=100,
                api_key_str=api_key_str,
            )

    a_res = st.session_state.get(a_state_key)
    if not a_res:
        return
    if a_res.get("empty"):
        st.info("No cited works found for this researcher.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Audited Papers", f"{a_res['sample_count']}")
    c2.metric("Self-Citations", f"{a_res['self_citations']:,}", f"{a_res['self_pct']}%")
    c3.metric("External Citations", f"{a_res['external_citations']:,}", f"{a_res['ext_pct']}%")
    c4.metric("Est. h-index (No Self-Cites)", f"{a_res['h_without_self']}")