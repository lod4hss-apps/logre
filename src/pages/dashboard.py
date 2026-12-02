"""A lightweight starting point for the active data bundle."""

from datetime import datetime
from html import escape
from urllib.parse import quote_plus

import streamlit as st
from requests.exceptions import HTTPError, ConnectionError, Timeout

from components.init import init
from components.menu import menu
from dialogs.find_entity import dialog_find_entity
from lib import state
from lib.entity_activity import get_recent_writes
from lib.errors import get_HTTP_ERROR_message
from lib.utils import get_max_length_text
from schema.data_bundle import DataBundle


init(layout="wide", required_query_params=["endpoint", "db"])
menu()
st.html("""
<style>
  .st-key-dashboard-metrics { max-width: 850px; }
  [class*="st-key-dashboard-kpi-"] {
    border: 1px solid color-mix(in srgb, var(--text-color, #f3f4f6) 14%, transparent) !important;
    background: transparent !important;
    min-height: 0;
    padding: 0.6rem 0.85rem !important;
  }
  [class*="st-key-dashboard-kpi-"] [data-testid="stMetricValue"] {
    color: var(--text-color, #f3f4f6);
    font-size: 1.5rem !important;
    font-weight: 600;
    line-height: 1.2;
  }
  [class*="st-key-dashboard-kpi-"] [data-testid="stMetricLabel"] {
    color: var(--secondary-text-color, #9ca3af);
    font-size: 0.82rem !important;
  }
  .dashboard-bundle {
    display: inline-block;
    padding: 0.22rem 0.7rem;
    border-radius: 999px;
    background: color-mix(in srgb, var(--primary-color, #84e17f) 14%, transparent);
    color: var(--text-color, #f3f4f6);
    font-size: 0.88rem;
  }
  .dashboard-activity-row {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    min-height: 2.9rem;
    padding: 0.55rem 0.8rem;
    border-bottom: 1px solid color-mix(in srgb, var(--text-color, #f3f4f6) 12%, transparent);
  }
  .dashboard-activity-row:hover {
    background: color-mix(in srgb, var(--primary-color, #84e17f) 7%, transparent);
  }
  .dashboard-activity-row a {
    flex: 1;
    min-width: 0;
    color: var(--text-color, #f3f4f6);
    font-weight: 600;
    text-decoration: none;
    overflow-wrap: anywhere;
  }
  .dashboard-activity-row a:hover { color: var(--primary-color, #84e17f); }
  .dashboard-activity-badge {
    flex: none;
    padding: 0.15rem 0.48rem;
    border-radius: 999px;
    font-size: 0.74rem;
    font-weight: 650;
    background: color-mix(in srgb, var(--dashboard-badge-color) 22%, transparent);
    color: var(--dashboard-badge-color);
  }
  .dashboard-badge-created { --dashboard-badge-color: var(--primary-color, #84e17f); }
  .dashboard-badge-modified { --dashboard-badge-color: #e5aa67; }
  .dashboard-badge-viewed { --dashboard-badge-color: #78abd9; }
  .dashboard-activity-date { flex: none; color: var(--secondary-text-color, #9ca3af); font-size: 0.79rem; }
  @media (max-width: 700px) {
    .dashboard-activity-row { flex-wrap: wrap; gap: 0.35rem 0.55rem; }
    .dashboard-activity-row a { flex-basis: 100%; }
  }
</style>
""")


def _to_int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def format_short(value: int) -> str:
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.1f}B"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}k"
    return f"{value:,}"


def get_counts(data_bundle: DataBundle) -> dict[str, int]:
    """Count typed resources, represented classes and triples in two queries."""
    typed = data_bundle.data.run(f"""
        SELECT (COUNT(DISTINCT ?instance) AS ?entity_count)
               (COUNT(DISTINCT ?class) AS ?class_count)
        WHERE {{
            {data_bundle.data.sparql_begin}
                ?instance {data_bundle.model.type_property} ?class .
            {data_bundle.data.sparql_end}
        }}
    """)
    triples = data_bundle.data.run(f"""
        SELECT (COUNT(*) AS ?triples_count)
        WHERE {{
            {data_bundle.data.sparql_begin}
                ?s ?p ?o .
            {data_bundle.data.sparql_end}
        }}
    """)
    return {
        "entities": _to_int(typed[0].get("entity_count")) if typed else 0,
        "classes": _to_int(typed[0].get("class_count")) if typed else 0,
        "triples": _to_int(triples[0].get("triples_count")) if triples else 0,
    }


@st.cache_data(ttl=120, show_spinner=False)
def get_dashboard_counts(
    endpoint_key: str, endpoint_url: str, bundle_key: str, graph_uri: str | None,
    type_property: str, revision: int, _data_bundle: DataBundle,
) -> dict[str, int]:
    """Cache by backend and graph, not just bundle name (which can repeat)."""
    return get_counts(_data_bundle)


def show_metrics(counts: dict[str, int]) -> None:
    with st.container(key="dashboard-metrics"):
        cols = st.columns(3)
        for col, label, key in zip(
            cols,
            ("Typed entities", "Classes in data", "Triples"),
            ("entities", "classes", "triples"),
        ):
            with col.container(border=True, key=f"dashboard-kpi-{key}"):
                st.metric(label, format_short(counts[key]))


def _entity_url(endpoint_key: str, bundle_key: str, uri: str) -> str:
    return (
        f"/entity?endpoint={quote_plus(endpoint_key)}"
        f"&db={quote_plus(bundle_key)}&uri={quote_plus(uri)}"
    )


def show_activity(data_bundle: DataBundle, endpoint_key: str) -> None:
    """Show the last written and viewed entities kept for this bundle."""
    try:
        writes = get_recent_writes(
            endpoint_key, data_bundle.key, data_bundle.data.uri
        )
    except (OSError, ValueError) as err:
        st.warning(f"Recent activity is unavailable: {err}")
        writes = []

    try:
        views = state.get_recently_viewed_entities(
            endpoint_key, data_bundle.key, data_bundle.data.uri
        )
    except (OSError, ValueError) as err:
        st.warning(f"Recently viewed entities are unavailable: {err}")
        views = []

    if writes:
        st.markdown("**Recent changes**")
        render_activity_entries(writes, data_bundle, endpoint_key)

    if views:
        st.markdown("**Recently viewed**")
        render_activity_entries(views, data_bundle, endpoint_key)


def render_activity_entries(
    entries: list[dict], data_bundle: DataBundle, endpoint_key: str
) -> None:
    for entry in entries:
        label = escape(get_max_length_text(entry.get("label") or entry["uri"], 80))
        uri = escape(entry["uri"], quote=True)
        url = escape(_entity_url(endpoint_key, data_bundle.key, entry["uri"]), quote=True)
        action = entry.get("action")
        badge = action.title() if action in ("created", "modified") else "Viewed"
        badge_class = action if action in ("created", "modified") else "viewed"
        date_text = ""
        if entry.get("at"):
            try:
                when = datetime.fromisoformat(entry["at"]).strftime("%d %b %Y · %H:%M UTC")
                date_text = f'<span class="dashboard-activity-date">{when}</span>'
            except ValueError:
                pass
        st.markdown(
            f'<div class="dashboard-activity-row">'
            f'<a href="{url}" title="{uri}">{label}</a>'
            f'<span class="dashboard-activity-badge dashboard-badge-{badge_class}">{badge}</span>'
            f'{date_text}</div>',
            unsafe_allow_html=True,
        )


def show_exploration_shortcuts(data_bundle: DataBundle) -> None:
    with st.container(horizontal=True, horizontal_alignment="center", vertical_alignment="center"):
        st.button(
            "Find entity", icon=":material/search:", width=220,
            type="secondary",
            on_click=dialog_find_entity, disabled=not data_bundle.has_usable_model(),
        )
        if st.button(
            "Browse data tables", icon=":material/table_chart:",
            width=220, type="secondary",
        ):
            st.switch_page("pages/data-table.py")


try:
    data_bundle = state.get_data_bundle()
    endpoint = state.get_endpoint() or (data_bundle.endpoint if data_bundle else None)
    st.title(endpoint.name if endpoint else "Select an endpoint")
    if data_bundle:
        st.markdown(
            f'<span class="dashboard-bundle">Bundle · {escape(data_bundle.name)}</span>',
            unsafe_allow_html=True,
        )
    if not data_bundle:
        st.info(
            "No Data Bundle selected. Configure one in the sidebar to load the dashboard.",
            icon=":material/info:",
        )
    else:
        endpoint_key = state.get_endpoint_key() or data_bundle.endpoint.name
        graph_uri = data_bundle.data.uri
        with st.spinner("Loading statistics..."):
            counts = get_dashboard_counts(
                endpoint_key, data_bundle.endpoint.url, data_bundle.key,
                graph_uri, data_bundle.model.type_property,
                state.get_dashboard_counts_revision(endpoint_key, data_bundle.key, graph_uri),
                data_bundle,
            )
        show_metrics(counts)
        show_exploration_shortcuts(data_bundle)
        show_activity(data_bundle, endpoint_key)

except HTTPError as err:
    message = get_HTTP_ERROR_message(err)
    st.error(message)
    print(message.replace("\n\n", "\n"))
except (ConnectionError, Timeout) as err:
    st.error(f"Endpoint temporarily unavailable. Data Bundle selection preserved. {err}")
