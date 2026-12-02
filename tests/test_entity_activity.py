import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from lib import state  # noqa: E402
from lib import entity_activity  # noqa: E402


class TestEntityActivity(unittest.TestCase):
    def test_writes_survive_reload_and_are_scoped_and_deduplicated(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "logre-config.yaml"
            with patch.object(entity_activity, "get_config_path", return_value=config):
                entity_activity.record_entity_write(
                    "ep-a", "db", "graph-a", "urn:one", "One", "created"
                )
                entity_activity.record_entity_write(
                    "ep-a", "db", "graph-a", "urn:two", "Two", "created"
                )
                entity_activity.record_entity_write(
                    "ep-a", "db", "graph-a", "urn:one", "New name", "modified"
                )
                entity_activity.record_entity_write(
                    "ep-b", "db", "graph-a", "urn:other", "Other", "created"
                )
                self.assertEqual(config.parent / "entity-activity.json", entity_activity.activity_path())
                events = entity_activity.get_recent_writes("ep-a", "db", "graph-a")
                self.assertEqual(["urn:one", "urn:two"], [event["uri"] for event in events])
                self.assertEqual("New name", events[0]["label"])
                self.assertEqual("modified", events[0]["action"])
                when = events[0]["at"]
                entity_activity.refresh_entity_label(
                    "ep-a", "db", "graph-a", "urn:one", "Better name"
                )
                self.assertEqual("Better name", entity_activity.get_recent_writes("ep-a", "db", "graph-a")[0]["label"])
                self.assertEqual(when, entity_activity.get_recent_writes("ep-a", "db", "graph-a")[0]["at"])
                self.assertEqual([], entity_activity.get_recent_writes("ep-a", "db", "graph-b"))
                entity_activity.forget_entity("ep-a", "db", "graph-a", "urn:one")
                self.assertEqual(
                    ["urn:two"],
                    [event["uri"] for event in entity_activity.get_recent_writes("ep-a", "db", "graph-a")],
                )
                entity_activity.remember_viewed_entity(
                    "ep-a", "db", "graph-a", "urn:two", "Two"
                )
                entity_activity.move_activity_scope("ep-a", None, "ep-renamed")
                entity_activity.move_activity_scope(
                    "ep-renamed", "db", "ep-renamed", "db-renamed", "graph-a"
                )
                self.assertEqual([], entity_activity.get_recent_writes("ep-a", "db", "graph-a"))
                self.assertEqual(
                    ["urn:two"],
                    [event["uri"] for event in entity_activity.get_recent_writes(
                        "ep-renamed", "db-renamed", "graph-a"
                    )],
                )
                self.assertEqual(
                    ["urn:two"],
                    [event["uri"] for event in entity_activity.get_recent_views(
                        "ep-renamed", "db-renamed", "graph-a"
                    )],
                )

    def test_history_is_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(entity_activity, "get_config_path", return_value=Path(directory) / "config.yaml"),
                patch.object(entity_activity, "MAX_EVENTS", 3),
            ):
                for index in range(5):
                    entity_activity.record_entity_write(
                        "ep", "db", None, f"urn:{index}", str(index), "created"
                    )
                self.assertEqual(
                    ["urn:4", "urn:3", "urn:2"],
                    [event["uri"] for event in entity_activity.get_recent_writes("ep", "db", None)],
                )
                path = entity_activity.activity_path()
                entries = entity_activity._load(path)
                entries[0]["at"] = "2000-01-01T00:00:00+00:00"
                entity_activity._write(path, entries)
                self.assertEqual(
                    ["urn:4", "urn:3", "urn:2"],
                    [event["uri"] for event in entity_activity.get_recent_writes("ep", "db", None)],
                )

    def test_recent_views_survive_session_reloads_and_keep_five_per_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                entity_activity, "get_config_path",
                return_value=Path(directory) / "config.yaml",
            ):
                for index in range(7):
                    state.remember_viewed_entity(
                        "ep", "db", None, f"urn:{index}", f"Entity {index}"
                    )
                self.assertEqual(
                    ["urn:6", "urn:5", "urn:4", "urn:3", "urn:2"],
                    [entry["uri"] for entry in state.get_recently_viewed_entities("ep", "db", None)],
                )
                self.assertEqual([], state.get_recently_viewed_entities("ep", "other", None))
                # Access after a fresh session still reads the same file.
                with patch.object(state, "state", {}):
                    self.assertEqual(
                        "urn:6", state.get_recently_viewed_entities("ep", "db", None)[0]["uri"]
                    )
                state.remember_viewed_entity("ep", "db", None, "urn:3", "Updated")
                self.assertEqual(
                    ["urn:3", "urn:6", "urn:5", "urn:4", "urn:2"],
                    [entry["uri"] for entry in state.get_recently_viewed_entities("ep", "db", None)],
                )
                entity_activity.forget_entity("ep", "db", None, "urn:3")
                self.assertEqual(
                    ["urn:6", "urn:5", "urn:4", "urn:2"],
                    [entry["uri"] for entry in state.get_recently_viewed_entities("ep", "db", None)],
                )

    def test_dashboard_counts_revision_stays_session_scoped(self):
        with patch.object(state, "state", {}):
            self.assertEqual(0, state.get_dashboard_counts_revision("ep", "db", None))
            state.mark_dashboard_counts_dirty("ep", "db", None)
            self.assertEqual(1, state.get_dashboard_counts_revision("ep", "db", None))
            self.assertEqual(0, state.get_dashboard_counts_revision("ep", "other", None))


if __name__ == "__main__":
    unittest.main()
