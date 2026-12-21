import re
import html
import datetime
import xml.etree.ElementTree as ET
from urllib.parse import quote_plus, urlparse
from email.utils import parsedate_to_datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
import pandas as pd
import streamlit as st


def _extract_domain(homepage_url: str) -> str:
    """Turn 'https://www.iitd.ac.in/...' into 'iitd.ac.in'."""
    if not homepage_url:
        return ""
    try:
        parsed = urlparse(homepage_url if homepage_url.startswith("http") else f"https://{homepage_url}")
        host = (parsed.netloc or parsed.path).lower().strip()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _parse_google_news_rss(query: str, country_code: str = "IN", max_items: int = 40) -> list[dict]:
    """Fetch and parse Google News RSS items for a search query (no API key needed)."""
    cc = (country_code or "IN").upper()
    url = (
        f"https://news.google.com/rss/search?"
        f"q={quote_plus(query)}&hl=en-{cc}&gl={cc}&ceid={cc}:en"
    )
    headers = {"User-Agent": "Mozilla/5.0"}
    items = []
    try:
        resp = requests.get(url, headers=headers, timeout=15)
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.content)
        for node in root.findall("./channel/item")[:max_items]:
            raw_title = (node.findtext("title") or "").strip()
            link = (node.findtext("link") or "").strip()
            pub_date_raw = (node.findtext("pubDate") or "").strip()
            source_el = node.find("source")
            source = (source_el.text or "").strip() if source_el is not None else ""

            # Clean "Headline - Publisher" suffix if present
            title = raw_title
            if source and title.endswith(f" - {source}"):
                title = title[: -(len(source) + 3)].strip()

            dt_obj = None
            date_str = pub_date_raw
            try:
                dt_obj = parsedate_to_datetime(pub_date_raw)
                date_str = dt_obj.strftime("%d %b %Y")
            except Exception:
                pass

            if title and link:
                items.append(
                    {
                        "title": html.unescape(title),
                        "link": link,
                        "source": html.unescape(source) if source else "Web / Press",
                        "date_str": date_str,
                        "dt_sort": dt_obj.timestamp() if dt_obj else 0.0,
                    }
                )
    except Exception:
        return []
    return items


def _dedupe_and_sort(items: list[dict], cutoff_ts: float) -> list[dict]:
    """Keep items from the last 6 months, remove duplicates, sort newest first."""
    seen = set()
    cleaned = []
    for it in sorted(items, key=lambda x: x["dt_sort"], reverse=True):
        if it["dt_sort"] and it["dt_sort"] < cutoff_ts:
            continue
        key = re.sub(r"[^a-z0-9]", "", it["title"].lower())[:60]
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(it)
    return cleaned


@st.cache_data(ttl=10800, show_spinner=False)
def fetch_news_tracker_bundle(
    org_name: str,
    country_name: str,
    country_code: str = "IN",
    homepage_url: str = "",
    days: int = 180,
) -> dict:
    """Run 4 targeted Google News RSS searches in parallel for the last 6 months."""
    clean_name = re.sub(r"\s*\([^)]*\)\s*$", "", org_name).strip()
    domain = _extract_domain(homepage_url)
    cutoff_dt = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    after_date = cutoff_dt.strftime("%Y-%m-%d")
    cutoff_ts = cutoff_dt.timestamp()

    queries = {
        "mainstream": f'"{clean_name}" {country_name} after:{after_date}',
        "official": (
            f'site:{domain} after:{after_date}'
            if domain
            else f'"{clean_name}" (blog OR newsroom OR announcement) after:{after_date}'
        ),
        "press_newsletter": (
            f'"{clean_name}" (newsletter OR bulletin OR "press release" OR MOU OR launch OR funding) after:{after_date}'
        ),
        "linkedin": f'(site:linkedin.com/posts OR site:linkedin.com/pulse) "{clean_name}" after:{after_date}',
    }

    results = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        future_map = {
            pool.submit(_parse_google_news_rss, q, country_code, 40): bucket
            for bucket, q in queries.items()
        }
        for fut in as_completed(future_map):
            bucket = future_map[fut]
            raw_list = fut.result() or []
            results[bucket] = _dedupe_and_sort(raw_list, cutoff_ts)

    results["domain"] = domain
    results["after_date"] = after_date
    return results


def _render_news_cards(items: list[dict], badge_label: str, empty_msg: str):
    if not items:
        st.info(empty_msg)
        return
    for it in items:
        safe_title = html.escape(it["title"])
        safe_source = html.escape(it["source"])
        safe_date = html.escape(it["date_str"])
        safe_url = html.escape(it["link"], quote=True)
        safe_badge = html.escape(badge_label)
        st.markdown(
            f"""
            <div style="background:#F8FAFC;border:1px solid #E2E8F0;border-left:4px solid #1D4ED8;
                        border-radius:8px;padding:12px 16px;margin-bottom:10px;">
                <div style="font-size:0.75rem;color:#64748B;margin-bottom:4px;">
                    <span style="background:#DBEAFE;color:#1E40AF;padding:2px 8px;border-radius:999px;font-weight:600;margin-right:8px;">{safe_badge}</span>
                    <strong>{safe_source}</strong> &bull; {safe_date}
                </div>
                <a href="{safe_url}" target="_blank" rel="noopener noreferrer"
                   style="font-size:1.0rem;font-weight:600;color:#0F172A;text-decoration:none;">
                    {safe_title} ↗
                </a>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_news_tracker_view(
    selected_names: list[str],
    target_short: str,
    core_results: dict,
    active_country_name: str,
    active_cc: str,
):
    """Complete News Tracker UI tab rendered inside app.py."""
    st.subheader(f"📰 News Tracker (Last 6 Months): {target_short}")
    st.caption(
        "Pulls recent coverage across mainstream news, the organization's official website/blog "
        "(using OpenAlex homepage domain), public newsletters & press releases, and publicly indexed LinkedIn posts — with zero API keys required."
    )

    nt_c1, nt_c2 = st.columns([1.4, 1.0])
    with nt_c1:
        news_org = st.selectbox(
            "Select Organization to Track:",
            options=selected_names,
            index=selected_names.index(target_short) if target_short in selected_names else 0,
            key="news_tracker_org_select",
        )
    with nt_c2:
        news_keyword = st.text_input(
            "Optional Keyword Filter (within results):",
            placeholder="e.g., AI, grant, launch, MOU, hiring...",
            key="news_tracker_kw_filter",
        )

    _, org_details_nt, _, _ = core_results[news_org]
    org_homepage = (org_details_nt.get("homepage_url") or "").strip()

    with st.spinner(f"Gathering last 6 months of news, blogs, newsletters & LinkedIn hits for {news_org}..."):
        news_bundle = fetch_news_tracker_bundle(
            org_name=news_org,
            country_name=active_country_name,
            country_code=active_cc,
            homepage_url=org_homepage,
            days=180,
        )

    domain_display = news_bundle["domain"]
    after_date_str = news_bundle["after_date"]

    clean_q_name = re.sub(r"\s*\([^)]*\)\s*$", "", news_org).strip()
    li_posts_url = f"https://www.google.com/search?q={quote_plus(f'site:linkedin.com/posts \"{clean_q_name}\"')}"
    newsletter_url = f"https://www.google.com/search?q={quote_plus(f'\"{clean_q_name}\" newsletter OR bulletin')}"
    official_news_url = (
        f"https://www.google.com/search?q={quote_plus(f'site:{domain_display} news OR blog')}"
        if domain_display
        else f"https://www.google.com/search?q={quote_plus(f'\"{clean_q_name}\" official newsroom blog')}"
    )

    btn_c1, btn_c2, btn_c3, btn_c4 = st.columns([1, 1, 1, 1])
    with btn_c1:
        st.link_button("🔗 Open Live LinkedIn Posts", li_posts_url, use_container_width=True)
    with btn_c2:
        st.link_button("📰 Open Newsroom / Blog", official_news_url, use_container_width=True)
    with btn_c3:
        st.link_button("✉️ Search Newsletters", newsletter_url, use_container_width=True)
    with btn_c4:
        if org_homepage:
            st.link_button("🌐 Official Website", org_homepage, use_container_width=True)

    def _filter_kw(items_list: list[dict]) -> list[dict]:
        kw = news_keyword.strip().lower()
        if not kw:
            return items_list
        return [
            it for it in items_list
            if kw in it["title"].lower() or kw in it["source"].lower()
        ]

    m_items = _filter_kw(news_bundle["mainstream"])
    o_items = _filter_kw(news_bundle["official"])
    p_items = _filter_kw(news_bundle["press_newsletter"])
    l_items = _filter_kw(news_bundle["linkedin"])

    mk1, mk2, mk3, mk4 = st.columns(4)
    mk1.metric("Mainstream News", len(m_items))
    mk2.metric("Official Site / Blog", len(o_items))
    mk3.metric("Newsletters & PR", len(p_items))
    mk4.metric("Indexed LinkedIn", len(l_items))

    st.caption(
        f"Window: Since **{after_date_str}** (Last 180 days) • "
        f"Official Domain: **{domain_display or 'Not listed in OpenAlex'}**"
    )

    tab_news, tab_off, tab_pr, tab_li = st.tabs([
        f"🗞️ Mainstream News ({len(m_items)})",
        f"🏛️ Official Website / Blog ({len(o_items)})",
        f"📢 Newsletters & Press Releases ({len(p_items)})",
        f"💼 LinkedIn Posts ({len(l_items)})",
    ])

    with tab_news:
        _render_news_cards(
            m_items,
            badge_label="News",
            empty_msg=f"No mainstream news articles found for **{news_org}** in the last 6 months.",
        )

    with tab_off:
        _render_news_cards(
            o_items,
            badge_label=domain_display or "Official Site",
            empty_msg=f"No indexed blog or newsroom pages found for **{domain_display or news_org}** in the last 6 months. Use the **Open Newsroom / Blog** button above to check directly.",
        )

    with tab_pr:
        _render_news_cards(
            p_items,
            badge_label="PR / Newsletter",
            empty_msg=f"No public newsletters or press releases matched **{news_org}** in the last 6 months.",
        )

    with tab_li:
        st.caption(
            "LinkedIn restricts direct automated scraping. Below are publicly indexed posts/articles returned via Google News RSS — click **Open Live LinkedIn Posts** above to browse everything directly."
        )
        _render_news_cards(
            l_items,
            badge_label="LinkedIn",
            empty_msg=f"No LinkedIn posts were publicly indexed in Google News RSS for **{news_org}** in the last 6 months. Use the **Open Live LinkedIn Posts** button above.",
        )

    all_news_rows = []
    for cat_label, lst in [
        ("Mainstream News", m_items),
        ("Official Website / Blog", o_items),
        ("Newsletters & PR", p_items),
        ("LinkedIn", l_items),
    ]:
        for it in lst:
            all_news_rows.append(
                {
                    "Organization": news_org,
                    "Medium": cat_label,
                    "Date": it["date_str"],
                    "Source": it["source"],
                    "Headline": it["title"],
                    "URL": it["link"],
                }
            )
    if all_news_rows:
        st.divider()
        df_news_exp = pd.DataFrame(all_news_rows)
        news_slug = re.sub(r"[^A-Za-z0-9]+", "_", news_org).strip("_")[:40]
        st.download_button(
            label=f"⬇️ Download All {len(df_news_exp)} News Items ({news_org}) CSV",
            data=df_news_exp.to_csv(index=False).encode("utf-8"),
            file_name=f"{active_cc}_News_Tracker_6m_{news_slug}.csv",
            mime="text/csv",
        )