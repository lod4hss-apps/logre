import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from yaml import safe_load


SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from lib import state  # noqa: E402
from lib.sparql_query_store import query_store_path, freeze_query_prefixes  # noqa: E402


class TestEndpointSparqlQueries(unittest.TestCase):
    def test_endpoint_queries_survive_restart_and_do_not_collide(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "logre-config.yaml"
            with patch.object(state, "_resolve_config_path", return_value=config):
                state.update_sparql_query(["People", "SELECT ?person WHERE {}"], "alpha")
                state.update_sparql_query(["People", "SELECT ?name WHERE {}"], "beta")
                self.assertEqual(
                    [["People", "SELECT ?person WHERE {}"]],
                    state.get_endpoint_sparql_queries("alpha"),
                )
                self.assertEqual(
                    [["People", "SELECT ?name WHERE {}"]],
                    state.get_endpoint_sparql_queries("beta"),
                )
                self.assertEqual(config.parent / "sparql-queries.yaml", query_store_path(config))
                self.assertEqual(
                    "SELECT ?person WHERE {}",
                    safe_load(query_store_path(config).read_text())["endpoints"]["alpha"]["People"],
                )

                state.delete_sparql_query("People", "alpha")
                self.assertEqual([], state.get_endpoint_sparql_queries("alpha"))
                self.assertEqual(1, len(state.get_endpoint_sparql_queries("beta")))

    def test_renaming_endpoint_preserves_its_queries(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "logre-config.yaml"
            with patch.object(state, "_resolve_config_path", return_value=config):
                state.update_sparql_query(["Own", "SELECT * WHERE {}"], "old")
                with patch.object(state, "state", {"endpoints": [SimpleNamespace(name="old")]}), patch.object(state, "save_config"), patch.object(state, "move_activity_scope"):
                    state.update_endpoint(
                        SimpleNamespace(name="old"), SimpleNamespace(name="new")
                    )
                self.assertEqual([], state.get_endpoint_sparql_queries("old"))
                self.assertEqual([["Own", "SELECT * WHERE {}"]], state.get_endpoint_sparql_queries("new"))
                with patch.object(state, "state", {"endpoints": [SimpleNamespace(name="new")]}), patch.object(state, "save_config"):
                    state.update_endpoint(SimpleNamespace(name="new"), None)
                self.assertEqual([], state.get_endpoint_sparql_queries("new"))

    def test_shared_legacy_queries_are_preserved_except_retired_builtins(self):
        self.assertTrue(state._is_old_builtin_query(["Delete all data", "DROP ALL"]))
        self.assertTrue(state._is_old_builtin_query(["Delete all data", "CLEAR ALL"]))
        self.assertTrue(state._is_old_builtin_query([
            "List graphs",
            "SELECT ?graph_uri (COUNT(*) AS ?triples_count) WHERE { "
            "GRAPH ?graph_uri { ?s ?p ?o } } GROUP BY ?graph_uri "
            "ORDER BY DESC(?triples_count)",
        ]))
        self.assertTrue(state._is_old_builtin_query([
            "Default", "SELECT *\nWHERE { ?s ?p ?o . }\nLIMIT 10"
        ]))
        self.assertFalse(state._is_old_builtin_query(["List graphs", "my custom query"]))
        self.assertEqual(
            ["List graphs", "Explore classes", "Explore properties"],
            [name for name, _ in state.get_default_sparql_queries()],
        )

    def test_saving_freezes_bundle_prefixes_used_by_query(self):
        prefixes = [SimpleNamespace(short="base", to_sparql=lambda: "PREFIX base: <https://example.org/>")]
        text = "SELECT * WHERE { ?s base:relation ?o }"
        frozen = freeze_query_prefixes(text, prefixes)
        self.assertTrue(frozen.startswith("PREFIX base: <https://example.org/>\n"))
        self.assertEqual(frozen, freeze_query_prefixes(frozen, prefixes))

    def test_concurrent_sessions_keep_both_queries(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "logre-config.yaml"
            with patch.object(state, "_resolve_config_path", return_value=config):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    list(pool.map(
                        lambda name: state.update_sparql_query([name, f"SELECT ?{name} WHERE {{}}"], "alpha"),
                        ("first", "second"),
                    ))
                self.assertEqual(
                    {"first", "second"},
                    {query[0] for query in state.get_endpoint_sparql_queries("alpha")},
                )

    def test_migrating_config_keeps_custom_shared_queries_and_removes_old_templates(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            config = folder / "logre-config.yaml"
            config.write_text("""
version: '2.1'
endpoints: []
prefixes: []
data_bundles: []
sparql_queries:
  - [Default, 'SELECT * WHERE { ?s ?p ?o . } LIMIT 10']
  - [Delete all data, 'DROP ALL']
  - [My old query, 'SELECT ?s WHERE {}']
""", encoding="utf-8")
            (folder / "prefixes.yaml").write_text("[]", encoding="utf-8")
            (folder / "bundles.yaml").write_text("[]", encoding="utf-8")
            (folder / "default-bundle.yaml").write_text("null", encoding="utf-8")
            with (
                patch.object(state, "state", {}),
                patch.object(state, "_resolve_config_path", return_value=config),
                patch.object(state, "_resolve_default_config_path", return_value=None),
                patch.object(state, "DEFAULTS_PREFIXES", folder / "prefixes.yaml"),
                patch.object(state, "DEFAULTS_DATA_BUNDLES", folder / "bundles.yaml"),
                patch.object(state, "DEFAULTS_DATA_BUNDLE_DEFAULT", folder / "default-bundle.yaml"),
            ):
                state.load_config()
                self.assertEqual([["My old query", "SELECT ?s WHERE {}"]], state.get_sparql_queries())
            # Loading hides obsolete examples without rewriting unrelated config.
            self.assertIn(
                ["My old query", "SELECT ?s WHERE {}"],
                safe_load(config.read_text())["sparql_queries"],
            )


if __name__ == "__main__":
    unittest.main()
