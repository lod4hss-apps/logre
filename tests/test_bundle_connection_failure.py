import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from requests.exceptions import ConnectionError, Timeout


SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from lib import state  # noqa: E402


class TestBundleConnectionFailure(unittest.TestCase):
    def test_selection_survives_transient_model_load_failure(self):
        for error in (ConnectionError("offline"), Timeout("slow endpoint")):
            with self.subTest(error=type(error).__name__):
                session = {}
                endpoint = SimpleNamespace(name="Remote")

                def load_model():
                    raise error

                bundle = SimpleNamespace(
                    name="Example", key="example", endpoint=endpoint, load_model=load_model
                )
                with patch.object(state, "state", session):
                    state.set_data_bundle(bundle)

                self.assertIs(session["data_bundle"], bundle)
                self.assertEqual(session["selected_db_key"], "example")
                self.assertEqual(session["last_used_data_bundle"], "example")
                self.assertIs(session["endpoint"], endpoint)
                self.assertIn("Selection preserved", session["toast-text"])


if __name__ == "__main__":
    unittest.main()
