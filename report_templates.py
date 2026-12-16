import html
from datetime import datetime
from urllib.parse import quote_plus
import pandas as pd
import plotly.express as px

CHART_COLORS = px.colors.qualitative.Bold + px.colors.qualitative.Vivid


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
    df_cited_pubs_target: pd.DataFrame,
    df_cited_venues_target: pd.DataFrame,
    cited_sample_count: int,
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

    cited_insight = ""
    if not df_cited_pubs_target.empty:
        top_cp = df_cited_pubs_target.iloc[0]
        cited_insight = (
            f"<li><strong>Content Consumption Signal ({esc(target_org)}):</strong> Bibliography analysis of "
            f"{cited_sample_count} recent works shows researchers cite <strong>{esc(str(top_cp['Publisher']))}</strong> "
            f"most frequently ({int(top_cp['Citations in Bibliographies']):,} cited references).</li>"
        )

    fig_pie = px.pie(
        ranked_summary,
        names="ShortName",
        values="Period Works",
        hole=0.42,
        color_discrete_sequence=CHART_COLORS,
    )
    fig_pie.update_traces(textposition="inside", textinfo="percent", insidetextorientation="horizontal")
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

    if not df_cited_pubs_target.empty:
        fig_cpub = px.bar(
            df_cited_pubs_target.head(10),
            x="Citations in Bibliographies",
            y="Publisher",
            orientation="h",
            color_discrete_sequence=["#0D9488"],
        )
        fig_cpub.update_layout(
            yaxis=dict(autorange="reversed", title="", tickfont=dict(size=10.5), automargin=True),
            xaxis=dict(title=dict(text=f"Cited References (Sample: {cited_sample_count} Papers)", standoff=10)),
            margin=dict(t=15, b=55, l=220, r=20),
            height=360,
            paper_bgcolor="white",
            plot_bgcolor="#F8FAFC",
        )
    else:
        fig_cpub = px.bar(title="No cited bibliography metadata available")
    cpub_json = fig_cpub.to_json()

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
        for idx, vr in df_venues_target.head(15).iterrows():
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

    cited_venue_rows_html = ""
    if not df_cited_venues_target.empty:
        for idx, cvr in df_cited_venues_target.head(15).iterrows():
            cv_issns = set(cvr.get("All_ISSNs") or [])
            if cvr.get("ISSN") and cvr["ISSN"] != "—":
                cv_issns.add(str(cvr["ISSN"]).upper())
            is_cat_match = bool(catalog_issn_set and (cv_issns & catalog_issn_set))
            tr_bg = 'style="background:#ECFDF5;"' if is_cat_match else ""
            fit_badge = (
                '<span style="background:#16A34A;color:#fff;padding:2px 6px;border-radius:4px;font-size:10px;font-weight:700;">CATALOG MATCH</span>'
                if is_cat_match
                else ("—" if not catalog_issn_set else "Prospect")
            )
            cited_venue_rows_html += f"""
            <tr {tr_bg}>
                <td>{idx+1}</td>
                <td><strong>{esc(str(cvr['Cited Journal / Book Series']))}</strong></td>
                <td>{esc(str(cvr['ISSN']))}</td>
                <td>{esc(str(cvr['Publisher']))}</td>
                <td style="text-align:right;font-weight:700;">{int(cvr['Citations in Bibliographies']):,}</td>
                <td style="text-align:center;">{fit_badge}</td>
            </tr>
            """
    else:
        cited_venue_rows_html = '<tr><td colspan="6" style="text-align:center;color:#64748B;">No cited bibliography venue data available.</td></tr>'

    catalog_summary_banner = ""
    if catalog_issn_set and not df_venues_target.empty:
        top_n_cnt = min(len(df_venues_target), 15)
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
  .hero h1 {{ margin: 0 0 6px 0; font-size: 24px; font-weight: 700; letter-spacing: -0.3px; }}
  .hero-sub {{ margin: 0 0 12px 0; font-size: 13.5px; color: #DBEAFE; }}
  .org-pills {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }}
  .org-pill {{
    background: rgba(255,255,255,0.16);
    border: 1px solid rgba(255,255,255,0.28);
    color: #FFFFFF;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 11.5px;
    font-weight: 500;
  }}
  .org-pill.focus-org {{ background: #FACC15; color: #0F172A; border-color: #FACC15; font-weight: 700; }}
  .filter-bar {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }}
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
  .all-orgs-grid {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 14px; margin-bottom: 22px; }}
  .kpi-org-box {{ background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 10px; padding: 12px 14px; break-inside: avoid; }}
  .kpi-org-box.focus-box {{ background: #F8FAFC; border-color: #93C5FD; }}
  .kpi-org-head {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 10px;
    padding-bottom: 6px;
    border-bottom: 1px solid #E2E8F0;
  }}
  .kpi-org-name {{ font-size: 13px; font-weight: 700; color: #0F172A; }}
  .kpi-org-cat {{ font-size: 10.5px; font-weight: 600; color: #475569; background: #E2E8F0; padding: 2px 7px; border-radius: 5px; }}
  .focus-tag {{ background: #DBEAFE; color: #1E40AF; font-size: 9.5px; font-weight: 700; padding: 1px 6px; border-radius: 4px; margin-left: 4px; }}
  .kpi-4-mini {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }}
  .mini-stat {{ background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; padding: 7px 8px; }}
  .mini-lbl {{ font-size: 9px; font-weight: 700; color: #64748B; text-transform: uppercase; }}
  .mini-val {{ font-size: 16px; font-weight: 800; color: #0F172A; margin: 2px 0; }}
  .mini-sub {{ font-size: 10px; color: #475569; }}
  .talking-box {{
    background: #F0FDF4;
    border: 1px solid #BBF7D0;
    border-left: 5px solid #16A34A;
    border-radius: 8px;
    padding: 14px 18px;
    margin-bottom: 22px;
  }}
  .talking-box h3 {{ margin: 0 0 8px 0; font-size: 14.5px; color: #14532D; }}
  .talking-box ul {{ margin: 0; padding-left: 18px; font-size: 13px; color: #1E293B; }}
  .talking-box li {{ margin-bottom: 5px; }}
  .chart-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; margin-bottom: 22px; }}
  .chart-card {{ border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px 14px; background: #FFFFFF; }}
  .chart-card h3 {{ margin: 0 0 6px 0; font-size: 13.5px; color: #1E3A8A; border-bottom: 1px solid #E2E8F0; padding-bottom: 6px; }}
  h2.sec-head {{ font-size: 15.5px; color: #1E3A8A; margin: 22px 0 10px 0; border-bottom: 2px solid #E2E8F0; padding-bottom: 5px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 11px; margin-bottom: 18px; }}
  th {{ background: #1E3A8A; color: #FFFFFF; text-align: left; padding: 7px 8px; font-weight: 600; }}
  td {{ padding: 6px 8px; border-bottom: 1px solid #E2E8F0; vertical-align: top; }}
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
    <span><strong>Executive Research Intelligence Briefing</strong> — Charts, subject bifurcation, publisher mix, cited content demand & PDF</span>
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
      <div class="all-orgs-grid">{all_org_cards_html}</div>

      <div class="talking-box">
        <h3>💡 Executive Insights & Cohort Benchmarking Highlights</h3>
        <ul>
          <li>{peer_insight}</li>
          <li>{impact_insight}</li>
          <li>{top_domain_insight}</li>
          {cited_insight}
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
        <tbody>{scorecard_rows_html}</tbody>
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
        <tbody>{subject_matrix_rows_html}</tbody>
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
        <tbody>{subfield_matrix_rows_html}</tbody>
      </table>

      <div class="page-break"></div>
      <h2 class="sec-head">🏢 Outgoing Publishing Share & Top Publishing Venues ({esc(target_org)})</h2>
      <div class="chart-card" style="margin-bottom:18px;">
        <h3>📊 Top 10 Publishers Where Selected Organizations Publish</h3>
        <div id="chart_pub" style="width:100%;height:400px;"></div>
      </div>

      {catalog_summary_banner}
      <table>
        <thead>
          <tr>
            <th style="width:36px;">#</th>
            <th>Top Publishing Venues ({esc(target_org)})</th>
            <th style="width:90px;">ISSN</th>
            <th style="width:100px;">Type</th>
            <th>Publisher</th>
            <th style="text-align:right;width:75px;">Works</th>
            <th style="text-align:center;width:105px;">Catalog Fit</th>
          </tr>
        </thead>
        <tbody>{venue_rows_html}</tbody>
      </table>

      <h2 class="sec-head">📖 Incoming Content Consumption: Most Cited Publishers & Journals ({esc(target_org)})</h2>
      <div class="chart-card" style="margin-bottom:18px;">
        <h3>📊 Top 10 Publishers Cited in {esc(target_org)} Bibliographies (Sample: {cited_sample_count} Recent Works)</h3>
        <div id="chart_cpub" style="width:100%;height:360px;"></div>
      </div>

      <table>
        <thead>
          <tr>
            <th style="width:36px;">#</th>
            <th>Most Cited Journals & Book Series ({esc(target_org)} Reference Lists)</th>
            <th style="width:90px;">ISSN</th>
            <th>Publisher</th>
            <th style="text-align:right;width:110px;">Cited Refs</th>
            <th style="text-align:center;width:105px;">Catalog Fit</th>
          </tr>
        </thead>
        <tbody>{cited_venue_rows_html}</tbody>
      </table>

      <div class="footer-note">
        <span>Data powered by OpenAlex (ROR-verified institutional roll-up & bibliography reference graph). Individual researcher records omitted per executive report configuration.</span>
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
  const cpubSpec = {cpub_json};

  Plotly.newPlot('chart_pie', pieSpec.data, pieSpec.layout, cfg);
  Plotly.newPlot('chart_line', lineSpec.data, lineSpec.layout, cfg);
  Plotly.newPlot('chart_oa', oaSpec.data, oaSpec.layout, cfg);
  Plotly.newPlot('chart_subj', subjSpec.data, subjSpec.layout, cfg);
  Plotly.newPlot('chart_sf', sfSpec.data, sfSpec.layout, cfg);
  Plotly.newPlot('chart_pub', pubSpec.data, pubSpec.layout, cfg);
  Plotly.newPlot('chart_cpub', cpubSpec.data, cpubSpec.layout, cfg);

  window.addEventListener('beforeprint', () => {{
    ['chart_pie', 'chart_line', 'chart_oa', 'chart_subj', 'chart_sf', 'chart_pub', 'chart_cpub'].forEach(id => {{
      const el = document.getElementById(id);
      if (el) Plotly.Plots.resize(el);
    }});
  }});
</script>
</body>
</html>"""


def build_strategic_rd_report_html(
    target_org: str,
    target_category: str,
    target_details: dict,
    intel_bundle: dict,
    year_range: tuple,
    include_children: bool,
    field_scope_label: str = "All Research Fields",
    prepared_by: str = "Strategic Research Intelligence & Product Advisory Team",
) -> str:
    """
    Separate dedicated executive report revealing where a corporate R&D lab or university
    is focusing its investments: surging niche topics with clickable supporting DOI references,
    active grant funders, external co-publishing partners, and non-journal R&D artifacts
    (datasets, technical standards, and patent registry links).
    """
    esc = html.escape
    today_str = datetime.now().strftime("%d %B %Y")
    early_r = intel_bundle["early_range"]
    recent_r = intel_bundle["recent_range"]
    df_topics = intel_bundle["df_topics"]
    topic_refs_map = intel_bundle.get("topic_refs_map") or {}
    df_funders = intel_bundle["df_funders"]
    df_partners = intel_bundle["df_partners"]
    df_artifacts = intel_bundle.get("df_artifacts") if intel_bundle.get("df_artifacts") is not None else pd.DataFrame()
    datasets_cnt = int(intel_bundle.get("datasets_count") or 0)
    standards_cnt = int(intel_bundle.get("standards_count") or 0)

    stats = target_details.get("summary_stats") or {}
    all_works = int(target_details.get("works_count") or 0)
    h_idx = int(stats.get("h_index") or 0)
    cites_2yr = round(float(stats.get("2yr_mean_citedness") or 0.0), 2)

    early_col = f"Earlier ({early_r[0]}–{early_r[1]})"
    recent_col = f"Recent ({recent_r[0]}–{recent_r[1]})"

    q_org = quote_plus(target_org)
    gp_url = f"https://patents.google.com/?assignee={q_org}"
    esp_url = f"https://worldwide.espacenet.com/patent/search?q=pa%3D%22{q_org}%22"
    lens_url = f"https://www.lens.org/lens/search/patent/list?q=applicant.name%3A%22{q_org}%22"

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

    if datasets_cnt > 0 or standards_cnt > 0:
        bet_bullets.append(
            f"<strong>Non-Journal R&D Artifacts:</strong> Indexed <strong>{datasets_cnt:,} datasets</strong> and "
            f"<strong>{standards_cnt:,} technical standards</strong> during {year_range[0]}–{year_range[1]}."
        )

    if not df_funders.empty:
        top_funder = df_funders.iloc[0]
        bet_bullets.append(
            f"<strong>Primary Funding Money Trail:</strong> <strong>{esc(str(top_funder['Funding Agency / Sponsor']))}</strong> "
            f"is the top acknowledged sponsor ({int(top_funder['Funded Publications']):,} funded works)."
        )

    if not df_partners.empty:
        top_partner = df_partners.iloc[0]
        bet_bullets.append(
            f"<strong>Lead External Co-Development Partner:</strong> Closest external R&D collaboration is with "
            f"<strong>{esc(str(top_partner['Collaborating Organization']))}</strong> ({int(top_partner['Joint Publications']):,} joint works)."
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

    artifact_rows_html = ""
    if not df_artifacts.empty:
        for idx, ar in df_artifacts.head(12).iterrows():
            a_url = esc(str(ar.get("URL") or ""))
            a_title = esc(str(ar.get("Title") or "Untitled"))
            title_cell = (
                f'<a href="{a_url}" target="_blank" style="color:#1D4ED8;text-decoration:none;"><strong>{a_title}</strong> ↗</a>'
                if a_url
                else f"<strong>{a_title}</strong>"
            )
            artifact_rows_html += f"""
            <tr>
                <td>{idx+1}</td>
                <td>{esc(str(ar['Artifact Type']))}</td>
                <td>{title_cell}</td>
                <td>{esc(str(ar['Topic']))}</td>
                <td style="text-align:center;">{esc(str(ar['Year']))}</td>
                <td style="text-align:right;">{int(ar['Citations']):,}</td>
            </tr>
            """
    else:
        artifact_rows_html = '<tr><td colspan="6" style="text-align:center;color:#64748B;">No datasets or technical standards indexed in OpenAlex for this filter window.</td></tr>'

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
  .hero h1 {{ margin: 0 0 6px 0; font-size: 25px; font-weight: 700; }}
  .hero-sub {{ margin: 0 0 12px 0; font-size: 13.5px; color: #CCFBF1; }}
  .hero-meta {{
    padding-top: 10px;
    border-top: 1px solid rgba(255,255,255,0.22);
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    color: #E2E8F0;
  }}
  .content {{ padding: 24px 32px; }}
  .kpi-strip {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 20px; }}
  .kpi-box {{ background: #F8FAFC; border: 1px solid #E2E8F0; border-top: 4px solid #0D9488; border-radius: 8px; padding: 12px 14px; }}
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
  .patent-bar {{
    background: #F8FAFC;
    border: 1px solid #CBD5E1;
    border-left: 5px solid #0D9488;
    border-radius: 8px;
    padding: 12px 16px;
    margin-bottom: 20px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
  }}
  .patent-links a {{
    display: inline-block;
    background: #0F172A;
    color: #FFFFFF;
    text-decoration: none;
    padding: 6px 12px;
    border-radius: 6px;
    font-size: 11.5px;
    font-weight: 600;
    margin-left: 6px;
  }}
  .chart-card {{ border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px 14px; background: #FFFFFF; margin-bottom: 20px; }}
  .chart-card h3 {{ margin: 0 0 6px 0; font-size: 13.5px; color: #0F172A; border-bottom: 1px solid #E2E8F0; padding-bottom: 6px; }}
  .two-col {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; margin-bottom: 20px; }}
  h2.sec-head {{ font-size: 15.5px; color: #0F172A; margin: 20px 0 10px 0; border-bottom: 2px solid #E2E8F0; padding-bottom: 5px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 11px; margin-bottom: 18px; }}
  th {{ background: #0F172A; color: #FFFFFF; text-align: left; padding: 7px 8px; font-weight: 600; }}
  td {{ padding: 6px 8px; border-bottom: 1px solid #E2E8F0; vertical-align: top; }}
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
    <span><strong>Strategic R&D Focus & Emerging Bets Report</strong> — Niche topic velocity, datasets/standards, patents & funding</span>
    <button class="print-btn" onclick="window.print()">🖨️ Print / Save as PDF</button>
  </div>

  <div class="sheet">
    <div class="hero">
      <div class="hero-badge">{esc(target_category)} Sector • R&D Investment & Commercial Focus Signal</div>
      <h1>{esc(target_org)}</h1>
      <p class="hero-sub">Allied Technology & Medical Expansion Signals, Datasets/Standards, Patent Lookups & Grant Trails ({year_range[0]}–{year_range[1]} • Domain: {esc(field_scope_label)})</p>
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
          <div class="kpi-lbl">Datasets & Standards</div>
          <div class="kpi-val">{datasets_cnt + standards_cnt:,}</div>
          <div class="kpi-sub">{datasets_cnt:,} datasets • {standards_cnt:,} standards</div>
        </div>
        <div class="kpi-box" style="border-top-color:#D97706;">
          <div class="kpi-lbl">Funders & R&D Partners</div>
          <div class="kpi-val">{len(df_funders)} / {len(df_partners)}</div>
          <div class="kpi-sub">Top funders / co-dev partners</div>
        </div>
      </div>

      <div class="signal-box">
        <h3>🧭 Strategic R&D Direction & Product Positioning Signals</h3>
        <ul>{bullets_html}</ul>
      </div>

      <div class="patent-bar">
        <div>
          <strong style="font-size:13px;color:#0F172A;">🔬 Global Patent Filings & IP Registry Lookup ({esc(target_org)})</strong>
          <div style="font-size:11.5px;color:#475569;">Inspect granted patents, pending applications, and CPC technology classes across global patent offices:</div>
        </div>
        <div class="patent-links">
          <a href="{gp_url}" target="_blank">Google Patents ↗</a>
          <a href="{esp_url}" target="_blank" style="background:#1D4ED8;">Espacenet (EPO/IPO) ↗</a>
          <a href="{lens_url}" target="_blank" style="background:#0D9488;">Lens.org Patents ↗</a>
        </div>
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
        <tbody>{topic_rows_html}</tbody>
      </table>

      <div class="page-break"></div>
      <h2 class="sec-head">🧪 Non-Journal R&D Artifacts: Datasets & Technical Standards ({year_range[0]}–{year_range[1]})</h2>
      <table>
        <thead>
          <tr>
            <th style="width:36px;">#</th>
            <th style="width:95px;">Type</th>
            <th>Dataset / Standard Title</th>
            <th>Research Topic</th>
            <th style="text-align:center;width:65px;">Year</th>
            <th style="text-align:right;width:80px;">Citations</th>
          </tr>
        </thead>
        <tbody>{artifact_rows_html}</tbody>
      </table>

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
        <span>Data powered by OpenAlex (4,516-Topic Taxonomy, DataCite/Standards Index, Funders Graph & ROR Co-Authorship Network).</span>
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
