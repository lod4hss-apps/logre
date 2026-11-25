import streamlit as st
import pandas as pd
from requests.exceptions import HTTPError, ConnectionError, Timeout
from code_editor import code_editor
from components.init import init
from components.doc_links import decorate_doc_links
from components.menu import menu
from components.help import help_text
from lib import state
from lib.errors import get_HTTP_ERROR_message
from lib.utils import get_widget_key
from lib.sparql_query_store import freeze_query_prefixes
from dialogs.confirmation import dialog_confirmation
from dialogs.query_name import dialog_query_name


RESULT_KIND_KEY = "sparql-editor-result-kind"
RESULT_TABLE_KEY = "sparql-editor-result-table"
RESULT_TEXT_KEY = "sparql-editor-result-text"
EDITOR_SELECTED_BY_ENDPOINT_KEY = "sparql-editor-selected-query-by-endpoint"
EDITOR_DRAFTS_BY_ENDPOINT_KEY = "sparql-editor-drafts-by-endpoint"
EDITOR_SELECTION_REVISION_KEY = "sparql-editor-selection-revision"
EDITOR_CODE_REVISIONS_BY_ENDPOINT_KEY = "sparql-editor-code-revisions-by-endpoint"
RESULT_SCOPE_KEY = "sparql-editor-result-scope"


def _normalize_binding_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        if "value" in value:
            return _normalize_binding_value(value["value"])
        return str(value)
    return str(value)


def _normalize_table_rows(result) -> list[dict]:
    rows = []
    for item in result:
        if isinstance(item, dict):
            rows.append(
                {
                    str(column): _normalize_binding_value(value)
                    for column, value in item.items()
                }
            )
        else:
            rows.append({"value": _normalize_binding_value(item)})
    return rows


# Initialize
init(layout="wide", required_query_params=["endpoint", "db"])
menu()

try:
    # From state
    endpoint = state.get_endpoint()
    data_bundle = state.get_data_bundle()

    if not endpoint:
        st.markdown("# SPARQL Editor")
        st.warning("Select an endpoint from the sidebar to run queries.")
    else:
        # Title
        st.markdown("# SPARQL Editor")
        st.markdown(
            decorate_doc_links(
                "[More about the edior in the Documentation FAQ](/documentation?section=what-type-of-queries-can-i-write-in-the-sparql-editor)"
            )
        )
        st.caption(
            "Results reflect exactly the graphs and filters used in your query. "
            "Counts can differ from Dashboard or Model views."
        )

        st.markdown("")

        endpoint_key = state.get_endpoint_key() or endpoint.name

        selected_by_endpoint = st.session_state.get(EDITOR_SELECTED_BY_ENDPOINT_KEY)
        if not isinstance(selected_by_endpoint, dict):
            selected_by_endpoint = {}
            st.session_state[EDITOR_SELECTED_BY_ENDPOINT_KEY] = selected_by_endpoint

        drafts_by_endpoint = st.session_state.get(EDITOR_DRAFTS_BY_ENDPOINT_KEY)
        if not isinstance(drafts_by_endpoint, dict):
            drafts_by_endpoint = {}
            st.session_state[EDITOR_DRAFTS_BY_ENDPOINT_KEY] = drafts_by_endpoint

        endpoint_drafts = drafts_by_endpoint.get(endpoint_key)
        if not isinstance(endpoint_drafts, dict):
            endpoint_drafts = {}
            drafts_by_endpoint[endpoint_key] = endpoint_drafts

        templates = {
            ("template", name): text for name, text in state.get_default_sparql_queries()
        }
        shared = {
            ("shared", name): text for name, text in state.get_sparql_queries()
            if ("template", name) not in templates or templates[("template", name)] != text
        }
        saved = {
            ("endpoint", name): text
            for name, text in state.get_endpoint_sparql_queries(endpoint_key)
        }
        query_texts = {**templates, **shared, **saved}
        options = list(query_texts)
        selected_for_endpoint = selected_by_endpoint.get(endpoint_key)
        if selected_for_endpoint not in query_texts:
            selected_for_endpoint = options[0] if options else None
            selected_by_endpoint[endpoint_key] = selected_for_endpoint

        revisions = st.session_state.setdefault(EDITOR_SELECTION_REVISION_KEY, {})
        selectbox_key = get_widget_key(
            "sparql-editor", endpoint_key, "query-select", revisions.get(endpoint_key, 0)
        )
        if st.session_state.get(selectbox_key) not in options:
            st.session_state.pop(selectbox_key, None)

        # Allow user to change the selected queries
        with st.container(horizontal=True, vertical_alignment="bottom"):
            selected_query = st.selectbox(
                "SPARQL query",
                options=options,
                index=options.index(selected_for_endpoint) if selected_for_endpoint else None,
                key=selectbox_key,
                width=300,
                help=help_text("sparql_editor.saved_query"),
                format_func=lambda option: f"{option[1]} · {option[0].title()}",
            )
            selected_by_endpoint[endpoint_key] = selected_query

            # Shared queries and built-in examples are read-only.
            if selected_query and selected_query[0] == "endpoint" and st.button(
                "", icon=":material/delete:", type="tertiary",
                key=get_widget_key("sparql-editor", endpoint_key, "delete", selected_query),
            ):

                def callback_delete_query(sq_name: str, ep_key: str) -> None:
                    state.delete_sparql_query(sq_name, ep_key)
                    selected_by_endpoint.pop(ep_key, None)
                    drafts_by_endpoint.get(ep_key, {}).pop(("endpoint", sq_name), None)
                    revisions[ep_key] = revisions.get(ep_key, 0) + 1
                    state.set_toast("Query removed", icon=":material/delete:")

                dialog_confirmation(
                    f"You are about to delete the query *{selected_query[1]}* from this endpoint.",
                    callback=callback_delete_query,
                    sq_name=selected_query[1], ep_key=endpoint_key,
                )

        sparql_query_content = query_texts.get(selected_query, "")
        draft = endpoint_drafts.get(selected_query)
        if not isinstance(draft, dict) or (
            draft["source"] != sparql_query_content
            and draft["text"] == draft["source"]
        ):
            draft = {"source": sparql_query_content, "text": sparql_query_content}
            endpoint_drafts[selected_query] = draft

        editor_content = draft["text"]
        code_revisions = st.session_state.setdefault(
            EDITOR_CODE_REVISIONS_BY_ENDPOINT_KEY, {}
        ).setdefault(endpoint_key, {})
        editor_widget_key = get_widget_key(
            "sparql-editor", endpoint_key, selected_query,
            code_revisions.get(selected_query, 0),
        )

        if not data_bundle:
            st.info(
                "No Data Bundle selected. You can still run any SPARQL query on this endpoint; Data Bundles are used for dashboard and model context.",
                icon=":material/info:",
            )

        if data_bundle:
            prefixes = data_bundle.prefixes
        else:
            # Some endpoint implementations do not expose per-endpoint prefixes.
            prefixes = getattr(endpoint, "prefixes", None) or state.get_prefixes()

        prefixes_list = [p.short for p in prefixes] if prefixes else []
        if prefixes_list:
            prefixes_str = "`, `".join(prefixes_list)
            st.markdown("Available prefixes are: `" + prefixes_str + "`")
        else:
            st.caption("No prefixes configured.")

        # Code editor
        editor = code_editor(
            lang="sparql",
            code=editor_content,
            response_mode=["debounce", "blur"],
            height="400px",
            buttons=[
                {
                    "name": "Run",
                    "hasText": True,
                    "alwaysOn": True,
                    "style": {"top": "350px", "right": "0.4rem"},
                    "commands": ["submit"],
                }
            ],
            key=editor_widget_key,
        )

        if (
            isinstance(editor, dict) and isinstance(editor.get("text"), str)
            and editor.get("type") not in (None, "")
            and (editor["text"] or not editor_content.strip())
        ):
            draft["text"] = editor["text"]

        if st.session_state.get(RESULT_SCOPE_KEY) != (endpoint_key, selected_query):
            for key in (RESULT_KIND_KEY, RESULT_TABLE_KEY, RESULT_TEXT_KEY):
                st.session_state.pop(key, None)
            st.session_state[RESULT_SCOPE_KEY] = (endpoint_key, selected_query)

        st.button(
            "Save query", icon=":material/save:", disabled=not draft["text"].strip(),
            on_click=dialog_query_name,
            kwargs={
                "query_text": freeze_query_prefixes(draft["text"], prefixes),
                "endpoint_key": endpoint_key,
                "initial_name": selected_query[1] if selected_query else "",
                "editing_endpoint_query": bool(selected_query and selected_query[0] == "endpoint"),
                "source_query": selected_query,
            },
        )

        st.write("")

        # When submit button is clicked
        if (
            isinstance(editor, dict)
            and editor.get("type") == "submit"
            and editor.get("id")
            and f"{endpoint_key}:{editor.get('id')}"
            != state.get_last_executed_sparql_id()
        ):
            # Run the query
            result = endpoint.run(draft["text"], prefixes)
            state.set_last_executed_sparql_id(f"{endpoint_key}:{editor['id']}")

            # If there is a result
            if result is not None:
                if isinstance(result, list):
                    st.session_state[RESULT_KIND_KEY] = "table"
                    st.session_state[RESULT_TABLE_KEY] = _normalize_table_rows(result)
                    st.session_state[RESULT_TEXT_KEY] = None
                else:
                    st.session_state[RESULT_KIND_KEY] = "code"
                    st.session_state[RESULT_TEXT_KEY] = str(result)
                    st.session_state[RESULT_TABLE_KEY] = []

            # When there is no result: a insert/delete query
            else:
                st.session_state.pop(RESULT_KIND_KEY, None)
                st.session_state.pop(RESULT_TABLE_KEY, None)
                st.session_state.pop(RESULT_TEXT_KEY, None)
                # Inform user that the request went through
                state.set_toast("Query executed", icon=":material/done:")
                st.rerun()

        result_kind = st.session_state.get(RESULT_KIND_KEY)
        if result_kind:
            option_line = st.container(
                horizontal=True,
                horizontal_alignment="distribute",
                vertical_alignment="bottom",
            )

            # Option line: title, shape, and buttons
            with option_line.container(
                horizontal=True,
                horizontal_alignment="left",
                vertical_alignment="bottom",
            ):
                st.markdown("### Response", width="content")
                comment_place = st.empty()

            # Options buttons: download response
            with option_line.container(
                horizontal=True,
                horizontal_alignment="right",
                vertical_alignment="bottom",
            ):
                download_btn_place = st.empty()

            if result_kind == "table":
                rows = st.session_state.get(RESULT_TABLE_KEY, [])
                df = pd.DataFrame(rows)
                if not df.empty:
                    df = df.where(pd.notna(df), "")

                comment_place.markdown(
                    f"Shape: {df.shape[0]}x{df.shape[1]}", width="content"
                )
                download_btn_place.download_button(
                    "Download CSV",
                    data=df.to_csv(index=False),
                    file_name="logre-download.csv",
                    mime="text/csv",
                    icon=":material/download:",
                )

                table_place = st.empty()
                table_place.dataframe(df, hide_index=True, width="stretch")

            elif result_kind == "code":
                st.code(st.session_state.get(RESULT_TEXT_KEY, ""), "turtle")

except HTTPError as err:
    message = get_HTTP_ERROR_message(err)
    st.error(message)
    print(message.replace("\n\n", "\n"))

except (ConnectionError, Timeout) as err:
    st.error(f"Endpoint temporarily unavailable. Data Bundle selection preserved. {err}")
