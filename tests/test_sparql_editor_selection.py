import sys
import importlib
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

init_component = importlib.import_module("components.init")
menu_component = importlib.import_module("components.menu")


class TestSparqlEditorSelection(unittest.TestCase):
    def test_switching_saved_queries_restores_text_even_after_empty_editor_event(self):
        endpoint = SimpleNamespace(name="alpha")
        rendered = []
        modes = []

        def code_editor(**kwargs):
            rendered.append(kwargs["code"])
            modes.append(kwargs["response_mode"])
            # The editor can emit an empty value while mounting a new query.
            return {"text": "", "type": "change"}

        with (
            patch.dict(sys.modules, {"code_editor": SimpleNamespace(code_editor=code_editor)}),
            patch.object(init_component, "init"),
            patch.object(menu_component, "menu"),
            patch("lib.state.get_endpoint", return_value=endpoint),
            patch("lib.state.get_endpoint_key", side_effect=lambda: endpoint.name),
            patch("lib.state.get_data_bundle", return_value=None),
            patch("lib.state.get_prefixes", return_value=[]),
            patch("lib.state.get_sparql_queries", return_value=[["Legacy", "SELECT * WHERE {}"]]),
            patch("lib.state.get_default_sparql_queries", return_value=[["List graphs", "SELECT ?g WHERE {}"]]),
            patch("lib.state.get_endpoint_sparql_queries", side_effect=lambda key: [
                ["First", "SELECT ?first WHERE {}"],
                ["Second", "SELECT ?second WHERE {}"],
            ] if key == "alpha" else [["First", "SELECT ?other WHERE {}"]]),
        ):
            app = AppTest.from_file(str(SRC_DIR / "pages" / "sparql-editor.py"))
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual("SELECT ?g WHERE {}", rendered[-1])
            self.assertEqual(["debounce", "blur"], modes[-1])

            app.selectbox[0].set_value(("endpoint", "First")).run()
            self.assertFalse(app.exception)
            self.assertEqual("SELECT ?first WHERE {}", rendered[-1])
            endpoint.name = "beta"
            app.run()
            self.assertFalse(app.exception)
            app.selectbox[0].set_value(("endpoint", "First")).run()
            self.assertEqual("SELECT ?other WHERE {}", rendered[-1])
            endpoint.name = "alpha"
            app.run()
            self.assertEqual(("endpoint", "First"), app.selectbox[0].value)
            self.assertEqual("SELECT ?first WHERE {}", rendered[-1])
            app.selectbox[0].set_value(("endpoint", "Second")).run()
            self.assertFalse(app.exception)
            self.assertEqual("SELECT ?second WHERE {}", rendered[-1])
            app.selectbox[0].set_value(("endpoint", "First")).run()
            self.assertFalse(app.exception)
            self.assertEqual("SELECT ?first WHERE {}", rendered[-1])

    def test_saving_a_draft_without_running_selects_its_endpoint_copy(self):
        query_name = importlib.import_module("dialogs.query_name")
        session = {}
        with (
            patch.object(query_name.st, "session_state", session),
            patch.object(query_name.st, "text_input", return_value="Explore"),
            patch.object(query_name.st, "container", return_value=nullcontext()),
            patch.object(query_name.st, "button", return_value=True),
            patch.object(query_name.st, "rerun"),
            patch.object(query_name.state, "update_sparql_query") as save_query,
            patch.object(query_name.state, "get_endpoint_sparql_queries", return_value=[]),
            patch.object(query_name.state, "set_toast"),
        ):
            query_name.dialog_query_name.__wrapped__(
                "SELECT ?fresh WHERE {}", endpoint_key="alpha", initial_name="Explore"
            )
        save_query.assert_called_once_with(["Explore", "SELECT ?fresh WHERE {}"], "alpha")
        self.assertEqual(
            ("endpoint", "Explore"),
            session["sparql-editor-selected-query-by-endpoint"]["alpha"],
        )
        self.assertEqual(1, session["sparql-editor-selection-revision"]["alpha"])
        self.assertEqual(
            1,
            session["sparql-editor-code-revisions-by-endpoint"]["alpha"]["endpoint", "Explore"],
        )

    def test_saving_as_new_query_restores_source_on_return(self):
        query_name = importlib.import_module("dialogs.query_name")
        for source in (
            ("template", "List graphs"),
            ("shared", "Legacy"),
            ("endpoint", "Original"),
        ):
            with self.subTest(source=source):
                session = {
                    "sparql-editor-drafts-by-endpoint": {
                        "alpha": {
                            source: {
                                "source": "SELECT ?original WHERE {}",
                                "text": "SELECT ?edited WHERE {}",
                            }
                        }
                    }
                }
                with (
                    patch.object(query_name.st, "session_state", session),
                    patch.object(query_name.st, "text_input", return_value="Copy"),
                    patch.object(query_name.st, "container", return_value=nullcontext()),
                    patch.object(query_name.st, "button", return_value=True),
                    patch.object(query_name.st, "rerun"),
                    patch.object(query_name.state, "update_sparql_query") as save_query,
                    patch.object(query_name.state, "get_endpoint_sparql_queries", return_value=[]),
                    patch.object(query_name.state, "set_toast"),
                ):
                    query_name.dialog_query_name.__wrapped__(
                        "SELECT ?edited WHERE {}", endpoint_key="alpha",
                        initial_name=source[1],
                        editing_endpoint_query=source[0] == "endpoint",
                        source_query=source,
                    )
                save_query.assert_called_once_with(
                    ["Copy", "SELECT ?edited WHERE {}"], "alpha"
                )
                drafts = session["sparql-editor-drafts-by-endpoint"]["alpha"]
                self.assertNotIn(source, drafts)
                self.assertEqual(
                    "SELECT ?edited WHERE {}", drafts["endpoint", "Copy"]["text"]
                )
                self.assertEqual(
                    ("endpoint", "Copy"),
                    session["sparql-editor-selected-query-by-endpoint"]["alpha"],
                )
                revisions = session["sparql-editor-code-revisions-by-endpoint"]["alpha"]
                self.assertEqual(1, revisions[source])
                self.assertEqual(1, revisions["endpoint", "Copy"])

    def test_switching_without_saving_keeps_unsaved_draft(self):
        rendered = []
        edited = False

        def code_editor(**kwargs):
            nonlocal edited
            rendered.append(kwargs["code"])
            if kwargs["code"] == "SELECT ?first WHERE {}" and not edited:
                edited = True
                return {"text": "SELECT ?unsaved WHERE {}", "type": "change"}
            return {"text": "", "type": ""}

        with (
            patch.dict(sys.modules, {"code_editor": SimpleNamespace(code_editor=code_editor)}),
            patch.object(init_component, "init"),
            patch.object(menu_component, "menu"),
            patch("lib.state.get_endpoint", return_value=SimpleNamespace(name="alpha")),
            patch("lib.state.get_endpoint_key", return_value="alpha"),
            patch("lib.state.get_data_bundle", return_value=None),
            patch("lib.state.get_prefixes", return_value=[]),
            patch("lib.state.get_sparql_queries", return_value=[]),
            patch("lib.state.get_default_sparql_queries", return_value=[]),
            patch("lib.state.get_endpoint_sparql_queries", return_value=[
                ["First", "SELECT ?first WHERE {}"],
                ["Second", "SELECT ?second WHERE {}"],
            ]),
        ):
            app = AppTest.from_file(str(SRC_DIR / "pages" / "sparql-editor.py"))
            app.run()
            self.assertFalse(app.exception)
            app.selectbox[0].set_value(("endpoint", "Second")).run()
            app.selectbox[0].set_value(("endpoint", "First")).run()
            self.assertFalse(app.exception)
            self.assertEqual("SELECT ?unsaved WHERE {}", rendered[-1])

    def test_shared_query_cannot_silently_overwrite_endpoint_query(self):
        query_name = importlib.import_module("dialogs.query_name")
        with (
            patch.object(query_name.st, "text_input", return_value="Explore"),
            patch.object(query_name.st, "container", return_value=nullcontext()),
            patch.object(query_name.st, "button", return_value=False) as button,
            patch.object(query_name.st, "warning") as warning,
            patch.object(query_name.state, "get_endpoint_sparql_queries", return_value=[
                ["Explore", "SELECT ?saved WHERE {}"]
            ]),
        ):
            query_name.dialog_query_name.__wrapped__(
                "SELECT ?template WHERE {}", endpoint_key="alpha",
                initial_name="Explore",
            )
        self.assertTrue(button.call_args.kwargs["disabled"])
        warning.assert_called_once()


if __name__ == "__main__":
    unittest.main()
