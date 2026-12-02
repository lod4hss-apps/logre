import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from lib.utils import get_widget_key  # noqa: E402


class TestDashboardHome(unittest.TestCase):
    def test_recent_writes_take_priority_over_views_and_counts_are_cached_per_endpoint(self):
        calls = []

        def bundle(endpoint_name, entity_count):
            def run(query):
                calls.append((endpoint_name, query))
                if "entity_count" in query:
                    return [{"entity_count": entity_count, "class_count": 2}]
                return [{"triples_count": 40}]

            return SimpleNamespace(
                key="same-bundle", name="Example", base_uri="https://example.org/",
                endpoint=SimpleNamespace(name=endpoint_name, url=f"https://{endpoint_name}.example/sparql"),
                model=SimpleNamespace(type_property="rdf:type"),
                data=SimpleNamespace(uri="https://example.org/graph", sparql_begin="", sparql_end="", run=run),
                has_usable_model=lambda: True,
            )

        current = {"bundle": bundle("endpoint-a", 3)}
        recent = [{
            "uri": "https://example.org/new", "label": "Created in Logre",
            "action": "created", "at": datetime.now(timezone.utc).isoformat(),
        }]
        viewed = [
            {"uri": "https://example.org/new", "label": "Also viewed"},
            {"uri": "https://example.org/viewed", "label": "Visited"},
        ]
        with (
            patch("components.init.init"),
            patch("components.menu.menu"),
            patch("lib.state.get_data_bundle", side_effect=lambda: current["bundle"]),
            patch("lib.state.get_endpoint_key", side_effect=lambda: current["bundle"].endpoint.name),
            patch("lib.state.get_recently_viewed_entities", side_effect=lambda *args: viewed),
            patch("lib.entity_activity.get_recent_writes", side_effect=lambda *args: recent),
            patch("streamlit.switch_page") as switch_page,
        ):
            app = AppTest.from_file(str(SRC_DIR / "pages" / "dashboard.py"))
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(2, len(calls))
            self.assertIn("COUNT(DISTINCT ?instance)", calls[0][1])
            self.assertEqual("endpoint-a", app.title[0].value)
            self.assertNotIn("SPARQL ENDPOINT", [caption.value for caption in app.caption])
            headings = [element.value for element in app.markdown]
            self.assertTrue(any("Bundle · Example" in text for text in headings))
            self.assertNotIn("**Start exploring**", headings)
            self.assertIn("**Recent changes**", headings)
            self.assertIn("**Recently viewed**", headings)
            activity_rows = [text for text in headings if 'class="dashboard-activity-row"' in text]
            self.assertEqual(3, len(activity_rows))
            self.assertIn("Created in Logre", activity_rows[0])
            self.assertIn("dashboard-badge-created", activity_rows[0])
            self.assertIn("Also viewed", activity_rows[1])
            self.assertIn("dashboard-badge-viewed", activity_rows[1])
            self.assertIn("Visited", activity_rows[2])
            self.assertIn("endpoint=endpoint-a", activity_rows[0])
            self.assertIn("db=same-bundle", activity_rows[0])
            self.assertEqual(3, len(app.metric))
            self.assertEqual(0, len(app.expander))
            self.assertNotIn("Refresh statistics", [button.label for button in app.button])
            find_button = next(button for button in app.button if button.label == "Find entity")
            browse_button = next(button for button in app.button if button.label == "Browse data tables")
            self.assertEqual(find_button.proto.type, browse_button.proto.type)

            next(button for button in app.button if button.label == "Browse data tables").click().run()
            switch_page.assert_called_with("pages/data-table.py")
            self.assertFalse(app.exception)

            app.run()
            self.assertEqual(2, len(calls))
            app.session_state[
                get_widget_key(
                    "dashboard-counts-revision", "endpoint-a", "same-bundle",
                    "https://example.org/graph",
                )
            ] = 1
            app.run()
            self.assertEqual(4, len(calls))

            recent.clear()
            app.run()
            self.assertFalse(app.exception)
            headings = [element.value for element in app.markdown]
            self.assertNotIn("**Recent changes**", headings)
            self.assertIn("**Recently viewed**", headings)
            self.assertTrue(any("Also viewed" in text for text in headings))

            viewed.clear()
            app.run()
            self.assertFalse(app.exception)
            headings = [element.value for element in app.markdown]
            self.assertNotIn("**Start exploring**", headings)
            self.assertNotIn("**Recently viewed**", headings)
            self.assertEqual(0, len(app.subheader))
            self.assertIn("Find entity", [button.label for button in app.button])

            current["bundle"] = bundle("endpoint-b", 9)
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(2, sum(name == "endpoint-b" for name, _ in calls))
            self.assertEqual("9", app.metric[0].value)

    def test_endpoint_title_without_selected_bundle(self):
        with (
            patch("components.init.init"),
            patch("components.menu.menu"),
            patch("lib.state.get_data_bundle", return_value=None),
            patch("lib.state.get_endpoint", return_value=SimpleNamespace(name="Remote endpoint")),
        ):
            app = AppTest.from_file(str(SRC_DIR / "pages" / "dashboard.py"))
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual("Remote endpoint", app.title[0].value)
            self.assertEqual([], list(app.metric))


if __name__ == "__main__":
    unittest.main()
