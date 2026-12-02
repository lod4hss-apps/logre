import streamlit as st
from html import escape
from time import monotonic_ns
from urllib.parse import quote_plus
from components.doc_links import decorate_doc_links
from components.init import init
from components.menu import menu
from lib import state
from lib.utils import get_max_length_text, get_short_uri_with_tail, get_widget_key
from dialogs.triple_info import dialog_triple_info
from dialogs.entity_edition import dialog_entity_edition
from dialogs.confirmation import dialog_confirmation
from lib.entity_activity import forget_entity, refresh_entity_label

# Page parameters
PAGINATION_LENGTH = 5
MAX_STRING_LENGTH = 80

# Initialize
init(layout="wide", required_query_params=["endpoint", "db", "uri"])
menu()

# From state
data_bundle = state.get_data_bundle()
entity_uri = state.get_entity_uri()

# Make verifications
if not entity_uri:
    st.warning("No Entity URI provided")
else:
    # Gather minimal information about the entity
    # i.e. Fill Resource instance
    entity = data_bundle.get_entity_basics(entity_uri)
    entity_class = data_bundle.model.find_class(entity.class_uri)
    endpoint_key = state.get_endpoint_key()
    try:
        state.remember_viewed_entity(
            endpoint_key, data_bundle.key, data_bundle.data.uri,
            entity.uri, entity.get_text(),
        )
        refresh_entity_label(
            endpoint_key, data_bundle.key, data_bundle.data.uri,
            entity.uri, entity.get_text(),
        )
    except (OSError, ValueError) as err:
        print(f"[entity activity] unable to update display label: {err}")

    def get_internal_entity_url(uri: str) -> str:
        endpoint_qs = f"&endpoint={quote_plus(endpoint_key)}" if endpoint_key else ""
        return f"/entity?db={quote_plus(data_bundle.key)}{endpoint_qs}&uri={quote_plus(uri)}"

    def get_external_uri_url(uri: str) -> str:
        return data_bundle.prefixes.lengthen(uri)

    def get_class_text_with_uri(resource) -> str:
        if not resource or not resource.uri:
            return ""
        class_uri_url = get_external_uri_url(resource.uri)
        short_uri = get_short_uri_with_tail(resource.uri)
        return f"{resource.get_text()} ([{short_uri}]({class_uri_url}))"

    def get_property_text_with_uri(resource) -> str:
        if not resource or not resource.uri:
            return ""
        property_uri_url = get_external_uri_url(resource.uri)
        short_uri = get_short_uri_with_tail(resource.uri)
        return f"{resource.get_text()} ([{short_uri}]({property_uri_url}))"

    def get_external_link_icon_html(url: str, title: str = "Open external resource") -> str:
        external_url = escape(url, quote=True)
        tooltip = escape(title, quote=True)
        return (
            f'<a href="{external_url}" target="_blank" rel="noopener noreferrer" title="{tooltip}" '
            "style='display: inline-flex; align-items: center; justify-content: center; margin-left: 0.45rem; color: #84e17f; text-decoration: none; font-size: 1.15rem; line-height: 1;'>"
            "&#8599;"
            "</a>"
        )

    def get_internal_entity_uri_html(uri: str, max_uri_length: int = 55) -> str:
        internal_url = escape(get_internal_entity_url(uri), quote=True)
        uri_text = escape(uri)
        short_uri = escape(get_short_uri_with_tail(uri, max_uri_length))
        return f'<a href="{internal_url}" target="_blank" rel="noopener noreferrer" title="{uri_text}">{short_uri}</a>'

    def get_entity_uri_html(uri: str, max_uri_length: int = 55) -> str:
        return (
            f"{get_internal_entity_uri_html(uri, max_uri_length)} "
            f"{get_external_link_icon_html(get_external_uri_url(uri), f'Open {uri} outside Logre')}"
        )

    def get_entity_text_with_uri(
        resource, max_length: int | None = None, uri_max_length: int = 55
    ) -> str:
        label = resource.get_text()
        if max_length:
            label = get_max_length_text(label, max_length)
        return (
            f"<span>{escape(label)}</span> "
            f"({get_entity_uri_html(resource.uri, uri_max_length)})"
        )

    def get_property_meta_html(property, is_outgoing: bool) -> str:
        property_url = escape(get_external_uri_url(property.uri), quote=True)
        short_property_uri = escape(get_short_uri_with_tail(property.uri))
        related_class = property.range if is_outgoing else property.domain
        meta_parts = [
            f'<a href="{property_url}" target="_blank" rel="noopener noreferrer" style="color: inherit; text-decoration: none;">{short_property_uri}</a>'
        ]
        if related_class and related_class.uri and related_class.get_text():
            related_class_url = escape(get_external_uri_url(related_class.uri), quote=True)
            related_class_label = escape(related_class.get_text())
            meta_parts.append(
                f'<a href="{related_class_url}" target="_blank" rel="noopener noreferrer" style="color: inherit; text-decoration: none;">{related_class_label}</a>'
            )
        return (
            "<div style='font-size: 0.82rem; color: color-mix(in srgb, var(--secondary-text-color, #6b7280) 82%, transparent); margin-top: 0.5rem; line-height: 1.35;'>"
            + " &bull; ".join(meta_parts)
            + "</div>"
        )

    def get_property_heading_html(property, is_outgoing: bool) -> str:
        label = escape(property.get_text())
        if is_outgoing:
            return f"<div style='font-size: 0.98rem; color: color-mix(in srgb, var(--text-color, #f3f4f6) 90%, transparent); margin-bottom: 0.1rem;'>{label}</div>"
        return (
            "<div style='display: flex; align-items: center; gap: 0.45rem;'>"
            f"<span style='font-size: 0.98rem; color: color-mix(in srgb, var(--text-color, #f3f4f6) 90%, transparent);'>{label}</span>"
            "<span style='font-size: 0.72rem; color: color-mix(in srgb, var(--secondary-text-color, #6b7280) 82%, transparent); text-transform: uppercase; letter-spacing: 0.04em;'>Incoming</span>"
            "</div>"
        )

    def get_literal_value_html(value: str) -> str:
        return (
            "<div style='font-size: 1.3rem; font-weight: 600; line-height: 1.3; margin-top: 0.2rem;'>"
            f"{escape(value)}"
            "</div>"
        )

    def get_entity_value_html(resource, max_length: int | None = None) -> str:
        label = resource.get_text()
        if max_length:
            label = get_max_length_text(label, max_length)
        internal_url = escape(get_internal_entity_url(resource.uri), quote=True)
        label_title = escape(resource.get_text(), quote=True)
        external_icon_html = get_external_link_icon_html(
            get_external_uri_url(resource.uri),
            f"Open {resource.uri} outside Logre",
        )
        return (
            "<div style='display: flex; align-items: center; gap: 0.15rem; font-size: 1.3rem; font-weight: 600; line-height: 1.3; margin-top: 0.2rem;'>"
            f'<a href="{internal_url}" target="_blank" rel="noopener noreferrer" title="{label_title}" style="color: inherit; text-decoration: none;">{escape(label)}</a>{external_icon_html}'
            "</div>"
        )

    def get_entity_header_html(resource, uri_max_length: int = 55) -> str:
        label = escape(resource.get_text())
        label_title = escape(resource.get_text(), quote=True)
        return (
            f"<h1 style='margin: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;' title='{label_title}'>{label}</h1>"
        )

    def get_entity_class_html(resource) -> str:
        if not resource or not resource.uri:
            return ""
        class_url = escape(get_external_uri_url(resource.uri), quote=True)
        class_label = escape(resource.get_text())
        short_uri = escape(get_short_uri_with_tail(resource.uri))
        return (
            "<div style='font-size: 1rem; color: var(--secondary-text-color, #9ca3af); margin-top: 0.35rem;'>"
            f"{class_label} - <a href=\"{class_url}\" target=\"_blank\" rel=\"noopener noreferrer\" style=\"color: inherit; text-decoration: none;\">{short_uri}</a>"
            "</div>"
        )

    def get_header_external_action_html(url: str, title: str) -> str:
        return get_external_link_icon_html(url, title)

    def get_last_page_offset(total_count: int, page_size: int = PAGINATION_LENGTH) -> int:
        if total_count <= page_size:
            return 0
        return ((total_count - 1) // page_size) * page_size

    def get_model_property(uri: str):
        properties = data_bundle.model.find_properties(uri)
        return properties[0] if properties else None

    def get_system_skip_props() -> list:
        system_props = []
        for uri in (
            data_bundle.model.type_property,
            data_bundle.model.label_property,
            data_bundle.model.comment_property,
        ):
            property = get_model_property(uri)
            if property:
                system_props.append(property)
        return system_props

    def group_statements_by_property(statements: list) -> list:
        grouped = {}
        for statement in statements:
            property_uri = statement.predicate.uri
            if property_uri not in grouped:
                grouped[property_uri] = {
                    "property": statement.predicate,
                    "statements": [],
                }
            grouped[property_uri]["statements"].append(statement)
        return list(grouped.values())

    def render_statement_value(statement, key_parts: tuple) -> None:
        col_value, col_info = st.columns([12, 1], vertical_alignment="top")

        if statement.object.resource_type == "iri":
            with col_value:
                st.html(get_entity_value_html(statement.object, MAX_STRING_LENGTH))
        else:
            object_text = get_max_length_text(statement.object.get_text(), MAX_STRING_LENGTH)
            with col_value:
                st.html(get_literal_value_html(object_text))

        with col_info.container(horizontal=False, horizontal_alignment="right"):
            kwargs = {
                "statement": statement,
                "prefixes": data_bundle.prefixes,
                "model": data_bundle.model,
            }
            st.button(
                "",
                icon=":material/expand_more:",
                type="tertiary",
                help="Show RDF details",
                on_click=dialog_triple_info,
                kwargs=kwargs,
                key=get_widget_key("entity-card", *key_parts, "info"),
            )

    def render_property_group(property, statements: list, key_scope: tuple) -> None:
        st.html(get_property_heading_html(property, is_outgoing=True))
        for i, statement in enumerate(statements):
            render_statement_value(statement, (*key_scope, i))
            if i < len(statements) - 1:
                st.divider()
        st.html(get_property_meta_html(property, is_outgoing=True))

    def get_section_heading_html(label: str) -> str:
        return (
            "<div style='font-size: 1.02rem; color: color-mix(in srgb, var(--text-color, #f3f4f6) 92%, transparent); margin-bottom: 0.1rem;'>"
            f"{escape(label)}"
            "</div>"
        )

    def get_section_meta_html(resource=None, property=None) -> str:
        meta_parts = []
        if property and property.uri:
            property_url = escape(get_external_uri_url(property.uri), quote=True)
            property_uri = escape(get_short_uri_with_tail(property.uri))
            meta_parts.append(
                f'<a href="{property_url}" target="_blank" rel="noopener noreferrer" style="color: inherit; text-decoration: none;">{property_uri}</a>'
            )

        if resource and getattr(resource, "class_uri", None):
            resource_class = data_bundle.model.find_class(resource.class_uri)
            if resource_class and resource_class.uri:
                class_url = escape(get_external_uri_url(resource_class.uri), quote=True)
                class_label = escape(resource_class.get_text())
                meta_parts.append(
                    f'<a href="{class_url}" target="_blank" rel="noopener noreferrer" style="color: inherit; text-decoration: none;">{class_label}</a>'
                )

        if not meta_parts:
            return ""

        return (
            "<div style='font-size: 0.82rem; color: color-mix(in srgb, var(--secondary-text-color, #6b7280) 82%, transparent); margin-top: 0.5rem; line-height: 1.35;'>"
            + " &bull; ".join(meta_parts)
            + "</div>"
        )

    def get_section_label(resource, fallback_property=None) -> str:
        if resource and resource.get_text():
            resource_text = resource.get_text().strip()
            resource_uri = getattr(resource, "uri", "") or ""
            if (
                resource_text
                and resource_text != resource_uri
                and not resource_text.startswith("http://")
                and not resource_text.startswith("https://")
            ):
                return resource_text

        if resource and getattr(resource, "class_uri", None):
            resource_class = data_bundle.model.find_class(resource.class_uri)
            if resource_class and resource_class.get_text():
                return resource_class.get_text()

        if fallback_property and fallback_property.get_text():
            return fallback_property.get_text()
        if resource and getattr(resource, "uri", None):
            return get_short_uri_with_tail(resource.uri)
        if fallback_property and getattr(fallback_property, "uri", None):
            return get_short_uri_with_tail(fallback_property.uri)
        return "Additional information"

    # Header: entity name, additional info and description
    st.html(get_entity_header_html(entity))

    if entity_class and entity_class.uri:
        st.html(get_entity_class_html(entity_class))
    if entity.comment:
        st.markdown(entity.comment)

    # Header options
    col_nav, col_actions = st.columns([10, 3], vertical_alignment="center")
    with col_nav.container(horizontal=True, horizontal_alignment="left"):
        if st.button(
            "Raw triples",
            type="secondary",
            help=decorate_doc_links(
                "[What are raw triples?](/documentation?section=what-is-the-page-raw-triples-for)"
            ),
        ):
            st.switch_page("pages/entity-triples.py")
        if st.button(
            "Visualize",
            type="secondary",
            help=decorate_doc_links(
                "[What is the visualization?](/documentation?section=what-is-shown-on-page-visualization)"
            ),
        ):
            st.switch_page("pages/entity-chart.py")
        st.html(
            get_header_external_action_html(
                get_external_uri_url(entity.uri),
                f"Open {entity.uri} outside Logre",
            )
        )

    with col_actions.container(horizontal=True, horizontal_alignment="right"):
        if st.button("", icon=":material/edit:", type="tertiary"):
            dialog_entity_edition(entity)
        # Button to delete the entity (open confirmation dialog)
        if st.button("", icon=":material/delete:", type="tertiary"):

            def delete_entity(entity_uri: str) -> None:
                data_bundle.data.delete((entity_uri, "?p", "?o"))  # Delete all outgoing
                data_bundle.data.delete(
                    ("?s", "?p", entity_uri)
                )  # Delete all incomings
                state.mark_dashboard_counts_dirty(
                    endpoint_key, data_bundle.key, data_bundle.data.uri
                )
                try:
                    forget_entity(endpoint_key, data_bundle.key, data_bundle.data.uri, entity_uri)
                except (OSError, ValueError) as err:
                    print(f"[entity activity] unable to remove deleted entity: {err}")
                state.set_entity_uri(None)
                st.rerun()

            dialog_confirmation(
                "You are about to delete all statements of this entity.",
                callback=delete_entity,
                entity_uri=entity.uri,
            )

    st.divider()

    # According to the model (thanks to the entity class), get all the properties that the entity can have in its card
    all_properties = data_bundle.get_card_properties_of(entity.class_uri)
    system_skip_props = get_system_skip_props()

    # Interactions with the additional-information drawer refresh the card fragment.
    # Reuse fetched pages and selected details until the next full page run.
    page_render_token = monotonic_ns()
    extended_skip_props = list(all_properties) + system_skip_props
    extended_scope = (endpoint_key, data_bundle.key, entity.uri)

    def render_card_properties(cache: dict) -> bool:
        rendered = False
        for prop_index, p in enumerate(all_properties):
            offset = state.get_offset(entity.uri, p.get_key())
            is_outgoing = p.domain and p.domain.uri == entity_class.uri
            page_key = (p.get_key(), offset, bool(is_outgoing))
            if page_key not in cache["card_pages"]:
                cache["card_pages"][page_key] = (
                    data_bundle.get_objects_of(entity, p, PAGINATION_LENGTH, offset)
                    if is_outgoing
                    else data_bundle.get_subjects_of(
                        entity, p, limit=PAGINATION_LENGTH, offset=offset
                    )
                )
            statements = cache["card_pages"][page_key]
            if not statements:
                if offset:
                    count = (
                        data_bundle.get_objects_of_count(entity, p)
                        if is_outgoing else data_bundle.get_subjects_of_count(entity, p)
                    )
                    if count > 0:
                        state.set_offset(entity.uri, p.get_key(), get_last_page_offset(count))
                        st.rerun()
                continue

            rendered = True
            with st.container():
                st.html(get_property_heading_html(p, is_outgoing=is_outgoing))
                for i, statement in enumerate(statements):
                    if is_outgoing:
                        render_statement_value(
                            statement, (entity_uri, "card", "out", prop_index, i)
                        )
                    else:
                        col_value, col_info = st.columns(
                            [12, 1], vertical_alignment="top"
                        )
                        with col_value:
                            st.html(get_entity_value_html(statement.subject, MAX_STRING_LENGTH))
                        with col_info.container(horizontal_alignment="right"):
                            st.button(
                                "", icon=":material/expand_more:", type="tertiary",
                                help="Show RDF details", on_click=dialog_triple_info,
                                kwargs={
                                    "statement": statement, "prefixes": data_bundle.prefixes,
                                    "model": data_bundle.model,
                                },
                                key=get_widget_key(
                                    "entity-card", entity_uri, "card", "in", prop_index, i, "info"
                                ),
                            )
                    if i < len(statements) - 1:
                        st.divider()
                st.html(get_property_meta_html(p, is_outgoing=is_outgoing))

                if len(statements) >= PAGINATION_LENGTH or offset:
                    if p.get_key() not in cache["card_counts"]:
                        cache["card_counts"][p.get_key()] = (
                            data_bundle.get_objects_of_count(entity, p)
                            if is_outgoing else data_bundle.get_subjects_of_count(entity, p)
                        )
                    total_count = cache["card_counts"][p.get_key()]
                    with st.container(horizontal=True, vertical_alignment="center"):
                        direction = "out" if is_outgoing else "in"
                        if st.button(
                            "<-", type="tertiary", disabled=offset <= 0,
                            key=get_widget_key(
                                "entity-card", entity_uri, "card", direction, prop_index, "previous"
                            ),
                        ):
                            state.set_offset(
                                entity.uri, p.get_key(), max(0, offset - PAGINATION_LENGTH)
                            )
                            st.rerun()
                        st.markdown(
                            f"{offset + 1} - {min(offset + PAGINATION_LENGTH, total_count)}",
                            width="content",
                        )
                        if st.button(
                            "->", type="tertiary",
                            disabled=offset + PAGINATION_LENGTH >= total_count,
                            key=get_widget_key(
                                "entity-card", entity_uri, "card", direction, prop_index, "next"
                            ),
                        ):
                            state.set_offset(
                                entity.uri, p.get_key(), offset + PAGINATION_LENGTH
                            )
                            st.rerun()
                        st.markdown(f"*Total count: {total_count}*", width="content")
            if prop_index < len(all_properties) - 1:
                st.divider()
        return rendered

    @st.fragment
    def render_additional_information() -> None:
        cache_key = get_widget_key("entity-card", *extended_scope, "additional-cache")
        cache = st.session_state.get(cache_key)
        if not cache or cache["token"] != page_render_token:
            cache = {
                "token": page_render_token, "pages": {}, "previews": {}, "details": {},
                "card_pages": {}, "card_counts": {},
            }
            st.session_state[cache_key] = cache

        if "totals" not in cache:
            cache["totals"] = (
                data_bundle.get_extended_outgoing_properties_count(
                    entity, extended_skip_props
                ),
                data_bundle.get_incoming_statements_of_count(
                    entity, skip_props=system_skip_props
                ),
            )
        outgoing_total, incoming_total = cache["totals"]

        selection_key = get_widget_key(
            "entity-card", *extended_scope, "extended-selections"
        )
        selected_sections = st.session_state.setdefault(selection_key, {})
        page_size_key = get_widget_key("entity-card", *extended_scope, "section-page-size")
        panel_key = get_widget_key("entity-card", *extended_scope, "additional-open")
        panel_open = st.session_state.setdefault(panel_key, True)

        def toggle_panel() -> None:
            st.session_state[panel_key] = not st.session_state[panel_key]

        def offset_key(kind: str) -> str:
            return get_widget_key("entity-card", *extended_scope, kind, "page")

        def set_offset(kind: str, offset: int) -> None:
            st.session_state[offset_key(kind)] = offset

        def reset_offsets() -> None:
            for kind in ("outgoing", "incoming"):
                set_offset(kind, 0)

        def render_pager(kind: str, total: int, page_size: int) -> int:
            key = offset_key(kind)
            offset = min(
                st.session_state.get(key, 0), get_last_page_offset(total, page_size)
            )
            st.session_state[key] = offset
            if total > page_size:
                with st.container(horizontal=True, vertical_alignment="center"):
                    st.button(
                        "<-", type="tertiary", disabled=offset == 0,
                        key=get_widget_key(key, "previous"),
                        on_click=set_offset,
                        args=(kind, max(0, offset - page_size)),
                    )
                    st.caption(
                        f"{offset + 1}–{min(offset + page_size, total)} / {total}"
                    )
                    st.button(
                        "->", type="tertiary", disabled=offset + page_size >= total,
                        key=get_widget_key(key, "next"),
                        on_click=set_offset, args=(kind, offset + page_size),
                    )
            return offset

        def page_results(kind: str, size: int, offset: int):
            key = (kind, size, offset)
            if key not in cache["pages"]:
                if kind == "outgoing":
                    cache["pages"][key] = data_bundle.get_extended_outgoing_properties(
                        entity, extended_skip_props, size, offset
                    )
                else:
                    cache["pages"][key] = data_bundle.get_incoming_statements_of(
                        entity, limit=size, offset=offset,
                        skip_props=system_skip_props, iri_only=True,
                    )
            return cache["pages"][key]

        main_column = st.container()
        if outgoing_total + incoming_total and panel_open:
            st.html("""
                <style>
                    body:has(.st-key-entity-card-additional-drawer) [data-testid="stSidebar"],
                    body:has(.st-key-entity-card-additional-drawer) [data-testid="stSidebarCollapsedControl"] {
                        display: none !important;
                    }
                    .st-key-entity-card-additional-drawer {
                        position: fixed;
                        top: 3.5rem;
                        right: 0.75rem;
                        width: min(22rem, calc(100vw - 1.5rem));
                        height: calc(100dvh - 4.25rem);
                        overflow-y: auto;
                        z-index: 999;
                        background: var(--background-color);
                        box-shadow: 0 0.5rem 2rem rgba(0, 0, 0, 0.25);
                    }
                    @media (min-width: 900px) {
                        body:has(.st-key-entity-card-additional-drawer) [data-testid="stMainBlockContainer"] {
                            padding-right: 23.5rem !important;
                        }
                    }
                </style>
            """)
            with st.container(border=True, key="entity-card-additional-drawer"):
                st.button(
                    "Close additional information", icon=":material/close:",
                    type="tertiary", on_click=toggle_panel,
                    key=get_widget_key("entity-card", *extended_scope, "close-additional"),
                )
                st.markdown(f"**Additional information ({outgoing_total + incoming_total})**")
                st.selectbox(
                    "Sections per page", [10, 20, 50, 100], index=0,
                    key=page_size_key, on_change=reset_offsets,
                )
                page_size = st.session_state[page_size_key]

                def show_options(kind: str, total: int) -> None:
                    st.caption("Incoming statements" if kind == "incoming" else "Outgoing sections")
                    offset = render_pager(kind, total, page_size)
                    items = page_results(kind, page_size, offset)
                    previews = {}
                    if kind == "incoming":
                        page_key = (page_size, offset)
                        if page_key not in cache["previews"]:
                            cache["previews"][page_key] = (
                                data_bundle.get_incoming_section_previews(
                                    entity, items, system_skip_props
                                )
                            )
                        previews = cache["previews"][page_key]

                    for item in items:
                        if kind == "incoming":
                            section_id = (kind, item.subject.uri, item.predicate.uri)
                            section = {
                                "kind": kind, "resource": item.subject,
                                "property": item.predicate,
                                "label": get_section_label(item.subject, item.predicate),
                            }
                            uri = item.subject.uri
                            preview = previews.get(uri)
                            caption = get_max_length_text(section["label"], 38)
                            help_text = (
                                f"{preview[0]} ({preview[1]})\n" if preview else ""
                            ) + (
                                f"{section['label']} ({uri}) via {item.predicate.uri}"
                            )
                        else:
                            section_id = (kind, item.uri)
                            section = {
                                "kind": kind, "property": item,
                                "label": item.get_text(),
                            }
                            caption = f"{section['label']} · {get_short_uri_with_tail(item.uri, 42)}"
                            help_text = item.uri

                        if st.checkbox(
                            caption, value=section_id in selected_sections,
                            help=help_text,
                            key=get_widget_key(
                                "entity-card", *extended_scope, "additional-choice",
                                page_size, offset, *section_id,
                            ),
                        ):
                            selected_sections[section_id] = section
                        else:
                            selected_sections.pop(section_id, None)
                            for detail_key in list(cache["details"]):
                                if detail_key == section_id or (
                                    isinstance(detail_key, tuple)
                                    and detail_key[0] == section_id
                                ):
                                    del cache["details"][detail_key]

                        if kind == "incoming" and preview:
                            st.caption(
                                f"{get_max_length_text(preview[1], 16)} · "
                                f"{get_max_length_text(preview[0], 28)}"
                            )

                if outgoing_total:
                    show_options("outgoing", outgoing_total)
                if incoming_total:
                    show_options("incoming", incoming_total)
        elif outgoing_total + incoming_total:
            with main_column:
                st.button(
                    "Additional information", icon=":material/menu_open:",
                    type="secondary", on_click=toggle_panel,
                    key=get_widget_key("entity-card", *extended_scope, "open-additional"),
                )

        with main_column:
            if render_card_properties(cache) and selected_sections:
                st.divider()
            for selected_index, (section_id, section) in enumerate(selected_sections.items()):
                property = section["property"]
                if section["kind"] == "outgoing":
                    st.html(get_property_heading_html(property, is_outgoing=True))
                    st.html(get_property_meta_html(property, is_outgoing=True))
                    if (section_id, "count") not in cache["details"]:
                        cache["details"][(section_id, "count")] = (
                            data_bundle.get_extended_outgoing_objects_count(entity, property)
                        )
                    object_total = cache["details"][(section_id, "count")]
                    object_offset = render_pager(
                        f"objects-{property.uri}", object_total, PAGINATION_LENGTH
                    )
                    detail_key = (section_id, object_offset)
                    if detail_key not in cache["details"]:
                        statements = data_bundle.get_outgoing_statements_of(
                            entity, skip_props=system_skip_props, property=property,
                            limit=PAGINATION_LENGTH, offset=object_offset,
                        )
                        objects = []
                        for statement in statements:
                            if statement.object.resource_type == "iri":
                                objects.append((
                                    statement,
                                    group_statements_by_property(
                                        data_bundle.get_outgoing_statements_of(
                                            statement.object, skip_props=system_skip_props
                                        )
                                    ),
                                ))
                        cache["details"][detail_key] = objects
                    objects = cache["details"][detail_key]
                    for object_index, (statement, child_groups) in enumerate(objects):
                        st.html(get_entity_value_html(statement.object))
                        for group_index, child_group in enumerate(child_groups):
                            with st.container():
                                render_property_group(
                                    child_group["property"], child_group["statements"],
                                    (entity_uri, "extended", *section_id, object_index, group_index),
                                )
                            if group_index < len(child_groups) - 1:
                                st.divider()
                        if object_index < len(objects) - 1:
                            st.divider()
                else:
                    resource = section["resource"]
                    st.html(get_section_heading_html(section["label"]))
                    meta_html = get_section_meta_html(resource=resource, property=property)
                    if meta_html:
                        st.html(meta_html)
                    if section_id not in cache["details"]:
                        child_statements = data_bundle.get_outgoing_statements_of(
                            resource, skip_props=list(system_skip_props) + [property]
                        )
                        child_statements = [
                            statement for statement in child_statements
                            if not (
                                statement.object.resource_type == "iri"
                                and statement.object.uri == entity.uri
                            )
                        ]
                        cache["details"][section_id] = group_statements_by_property(
                            child_statements
                        )
                    child_groups = cache["details"][section_id]
                    if child_groups:
                        for group_index, child_group in enumerate(child_groups):
                            with st.container():
                                render_property_group(
                                    child_group["property"], child_group["statements"],
                                    (entity_uri, "extended", *section_id, group_index),
                                )
                            if group_index < len(child_groups) - 1:
                                st.divider()
                    else:
                        st.html(get_entity_value_html(resource))
                if selected_index < len(selected_sections) - 1:
                    st.divider()

    render_additional_information()
