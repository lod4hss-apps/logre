import streamlit as st
from lib import state


@st.dialog("Choose a query name")
def dialog_query_name(
    query_text: str, endpoint_key: str | None = None, initial_name: str = "",
    editing_endpoint_query: bool = False,
    source_query: tuple[str, str] | None = None,
) -> None:
    # User input
    name = st.text_input("Query name", value=initial_name).strip()
    key = endpoint_key or state.get_endpoint_key()
    existing = {
        query[0] for query in state.get_endpoint_sparql_queries(key)
    } if key else set()
    collision = name in existing and not (
        editing_endpoint_query and name == initial_name
    )
    if collision:
        st.warning("A query with this name already exists on this endpoint. Choose another name.")

    # Validation button
    with st.container(horizontal=True, horizontal_alignment="center"):
        # Verify that all mandatories are present
        disabled = not name or not query_text.strip() or not key or collision
        # And create or edit the entity
        if st.button("Save", disabled=disabled, width=200, type="primary"):
            try:
                state.update_sparql_query([name, query_text], key)
            except (OSError, ValueError) as err:
                st.error(f"Unable to save query: {err}")
                return
            selected = st.session_state.setdefault(
                "sparql-editor-selected-query-by-endpoint", {}
            )
            target_query = ("endpoint", name)
            selected[key] = target_query
            drafts = st.session_state.setdefault("sparql-editor-drafts-by-endpoint", {})
            endpoint_drafts = drafts.setdefault(key, {})
            if source_query and source_query != target_query:
                # Saving a copy does not change the source query. Restore its
                # persisted text when it is selected again.
                endpoint_drafts.pop(source_query, None)
            endpoint_drafts[target_query] = {
                "source": query_text, "text": query_text,
            }
            code_revisions = st.session_state.setdefault(
                "sparql-editor-code-revisions-by-endpoint", {}
            ).setdefault(key, {})
            if source_query and source_query != target_query:
                code_revisions[source_query] = code_revisions.get(source_query, 0) + 1
            code_revisions[target_query] = code_revisions.get(target_query, 0) + 1
            revisions = st.session_state.setdefault("sparql-editor-selection-revision", {})
            revisions[key] = revisions.get(key, 0) + 1
            state.set_toast("Query saved", icon=":material/save:")
            st.rerun()
