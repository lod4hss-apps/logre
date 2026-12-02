import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from graphly.schema import Property, Resource, Statement  # noqa: E402


class TestAdditionalInformationUI(unittest.TestCase):
    def test_panel_keeps_identically_labeled_incoming_options_and_selections(self):
        entity = Resource("http://example.org/entity", "My entity", class_uri="http://example.org/Class")
        cls = Resource("http://example.org/Class", "Class")
        birth = Resource("http://example.org/Birth", "Birth")
        predicate = Property("http://example.org/related", "Related")
        card_property = Property("http://example.org/card", "Card", domain=cls)
        calls = []
        detail_calls = []
        events = []

        def incoming_page(_, limit, offset, **kwargs):
            calls.append((limit, offset))
            return [
                Statement(
                    Resource(
                        f"http://example.org/resource{i}",
                        None if i == 8 else "Standard",
                        class_uri=birth.uri if i == 8 else cls.uri,
                    ),
                    predicate, entity,
                )
                for i in range(offset, min(offset + limit, 23))
            ]

        def fetch_details(resource, **kwargs):
            detail_calls.append(resource.uri)
            events.append("details")
            return []

        def fetch_card(*args):
            events.append("card")
            return [
                Statement(
                    entity, card_property,
                    Resource("http://example.org/card-object", "Card object"),
                )
            ]

        bundle = SimpleNamespace(
            key="example", prefixes=SimpleNamespace(lengthen=lambda uri: uri),
            data=SimpleNamespace(uri="http://example.org/data"),
            model=SimpleNamespace(
                type_property="http://example.org/type",
                label_property="http://example.org/label",
                comment_property="http://example.org/comment",
                find_class=lambda uri: birth if uri == birth.uri else cls,
                find_properties=lambda uri: [Property(uri)],
            ),
            get_entity_basics=lambda uri: entity,
            get_card_properties_of=lambda uri: [card_property],
            get_objects_of=fetch_card,
            get_extended_outgoing_properties_count=lambda *args: 0,
            get_incoming_statements_of_count=lambda *args, **kwargs: 23,
            get_incoming_statements_of=incoming_page,
            get_incoming_section_previews=lambda entity, statements, skip: {
                statement.subject.uri: (
                    "Cahors" if statement.subject.uri.endswith("resource8")
                    else f"Deputy {statement.subject.uri.rsplit('resource', 1)[-1]} "
                    + "with a very long display name that should be shortened",
                    "took place at" if statement.subject.uri.endswith("resource8")
                    else "a labeled relationship with a long description",
                )
                for statement in statements
                if not statement.subject.uri.endswith("resource9")
            },
            get_outgoing_statements_of=fetch_details,
        )
        with (
            patch("components.init.init"),
            patch("components.menu.menu"),
            patch("lib.entity_activity.refresh_entity_label"),
            patch("lib.state.get_data_bundle", return_value=bundle),
            patch("lib.state.get_entity_uri", return_value=entity.uri),
            patch("lib.state.get_endpoint_key", return_value="remote"),
        ):
            app = AppTest.from_file(str(SRC_DIR / "pages" / "entity-card.py"))
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual([(10, 0)], calls)
            self.assertEqual([], detail_calls)
            self.assertEqual(10, app.selectbox[0].value)
            self.assertEqual(10, len(app.checkbox))
            self.assertEqual(10, len({checkbox.key for checkbox in app.checkbox}))
            self.assertEqual("Standard", app.checkbox[6].label)
            self.assertEqual("Birth", app.checkbox[8].label)
            self.assertEqual("Standard", app.checkbox[9].label)
            preview_lines = [caption.value for caption in app.caption if " · " in caption.value]
            self.assertEqual(9, len(preview_lines))
            self.assertIn("took place at · Cahors", preview_lines)
            self.assertTrue(any("Deputy 6" in line for line in preview_lines))
            self.assertFalse(any("http://" in caption.value for caption in app.caption))

            events.clear()
            app.checkbox[6].set_value(True).run()
            self.assertFalse(app.exception)
            self.assertEqual(10, len(app.checkbox))
            self.assertTrue(app.checkbox[6].value)
            self.assertEqual(["card", "details"], events)
            events.clear()
            app.checkbox[7].set_value(True).run()
            self.assertFalse(app.exception)
            self.assertEqual(10, len(app.checkbox))
            self.assertTrue(app.checkbox[6].value)
            self.assertTrue(app.checkbox[7].value)
            self.assertEqual(["card", "details", "details"], events)
            self.assertEqual(
                ["http://example.org/resource6", "http://example.org/resource7"],
                detail_calls[-2:],
            )

            self.assertEqual(0, len(app.text_input))

            next(button for button in app.button if button.label == "->").click().run()
            self.assertFalse(app.exception)
            self.assertIn((10, 10), calls)
            self.assertEqual(10, len(app.checkbox))

            next(button for button in app.button if button.label == "Close additional information").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(0, len(app.checkbox))
            next(button for button in app.button if button.label == "Additional information").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(10, len(app.checkbox))

            app.selectbox[0].set_value(20).run()
            self.assertFalse(app.exception)
            self.assertIn((20, 0), calls)
            self.assertTrue(app.checkbox[6].value)
            self.assertTrue(app.checkbox[7].value)


if __name__ == "__main__":
    unittest.main()
