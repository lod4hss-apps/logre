import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

try:
    from rdflib import Dataset, Literal, URIRef
    from rdflib.plugins.sparql.parser import parseQuery
except ImportError:
    Dataset = None


SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from schema.data_bundle import DataBundle  # noqa: E402


class TestEntityCardQueries(unittest.TestCase):
    def setUp(self):
        self.bundle = DataBundle.__new__(DataBundle)
        self.bundle.prefixes = SimpleNamespace(shorts=lambda: {})
        self.queries = []

        def run(query):
            self.queries.append(query)
            if Dataset is not None:
                parseQuery(query)
            if "COUNT(" in query:
                return [{"count": "2"}]
            if "SELECT DISTINCT ?p WHERE" in query:
                return [{"p": "http://example.org/other"}]
            return []

        self.bundle.data = SimpleNamespace(
            sparql_begin="GRAPH <http://example.org/data> {",
            sparql_end="}", run=run,
        )
        self.bundle.model = SimpleNamespace(
            type_property="<http://example.org/type>",
            label_property="<http://example.org/label>",
            comment_property="<http://example.org/comment>",
            find_properties=lambda uri: [SimpleNamespace(uri=uri, get_text=lambda: "Related")],
        )
        self.entity = SimpleNamespace(uri="http://example.org/entity")
        self.property = SimpleNamespace(
            uri="http://example.org/link",
            domain=SimpleNamespace(uri="http://example.org/Source"),
            range=SimpleNamespace(uri="http://example.org/Target", class_uri="owl:Class"),
        )
        self.prepare = patch(
            "schema.data_bundle.prepare", side_effect=lambda uri, _: f"<{uri}>" if uri else None
        )
        self.prepare.start()
        self.addCleanup(self.prepare.stop)

    def test_card_pages_select_candidates_before_optional_enrichment(self):
        for method, candidate in (
            (self.bundle.get_objects_of, "?object_uri"),
            (self.bundle.get_subjects_of, "?subject_uri"),
        ):
            with self.subTest(candidate=candidate):
                method(self.entity, self.property, limit=5, offset=10)
                query = self.queries[-1]
                self.assertIn(f"SELECT DISTINCT {candidate} WHERE", query)
                self.assertLess(query.index("LIMIT 5"), query.index("OPTIONAL"))
                self.assertLess(query.index("OFFSET 10"), query.index("OPTIONAL"))
                self.assertLess(query.index("SELECT DISTINCT"), query.index("LIMIT 5"))

    def test_extended_sections_page_candidates_before_enrichment(self):
        self.bundle.get_incoming_statements_of(
            self.entity, limit=5, offset=10, skip_props=[self.property], iri_only=True
        )
        query = self.queries[-1]
        self.assertIn("SELECT DISTINCT ?s ?p WHERE", query)
        self.assertIn("FILTER(isIRI(?s))", query)
        self.assertLess(query.index("OFFSET 10"), query.index("OPTIONAL"))

        properties = self.bundle.get_extended_outgoing_properties(
            self.entity, [self.property], limit=5, offset=10
        )
        self.assertEqual(["http://example.org/other"], [p.uri for p in properties])
        self.assertIn("FILTER(isIRI(?o))", self.queries[-1])
        self.assertIn("ORDER BY ?p LIMIT 5 OFFSET 10", self.queries[-1])

        self.assertEqual(
            2, self.bundle.get_extended_outgoing_properties_count(self.entity, [self.property])
        )
        self.assertEqual(
            2, self.bundle.get_incoming_statements_of_count(self.entity, [self.property])
        )
        self.assertIn("FILTER(isIRI(?s))", self.queries[-1])

    @unittest.skipIf(Dataset is None, "rdflib is required for SPARQL integration checks")
    def test_many_labels_do_not_consume_page_slots(self):
        dataset = Dataset()
        graph = dataset.graph(URIRef("http://example.org/data"))
        entity = URIRef(self.entity.uri)
        link = URIRef(self.property.uri)
        label = URIRef("http://example.org/label")
        source = URIRef(self.property.domain.uri)
        target = URIRef(self.property.range.uri)
        type_property = URIRef("http://example.org/type")
        common = URIRef("http://example.org/common")
        graph.add((common, label, Literal("Shared affiliation")))
        for index in range(7):
            node = URIRef(f"http://example.org/node{index}")
            person = URIRef(f"http://example.org/person{index}")
            graph.add((entity, link, node))
            graph.add((node, link, entity))
            graph.add((node, URIRef("http://example.org/another"), common))
            graph.add((node, URIRef("http://example.org/person"), person))
            graph.add((person, label, Literal(f"Deputy {index}")))
            graph.add((node, type_property, source))
            graph.add((node, type_property, target))
            for label_index in range(3):
                graph.add((node, label, Literal(f"Label {index}-{label_index}")))

        def run(query):
            return [
                {str(key): str(value) for key, value in row.asdict().items()}
                for row in dataset.query(query)
            ]

        self.bundle.data.run = run
        for method, attribute in (
            (self.bundle.get_objects_of, "object"),
            (self.bundle.get_subjects_of, "subject"),
        ):
            with self.subTest(attribute=attribute):
                first = method(self.entity, self.property, limit=5)
                second = method(self.entity, self.property, limit=5, offset=5)
                first_uris = {getattr(statement, attribute).uri for statement in first}
                second_uris = {getattr(statement, attribute).uri for statement in second}
                self.assertEqual(5, len(first_uris))
                self.assertEqual(2, len(second_uris))
                self.assertFalse(first_uris & second_uris)

        first_objects = self.bundle.get_outgoing_statements_of(
            self.entity, property=self.property, limit=5
        )
        second_objects = self.bundle.get_outgoing_statements_of(
            self.entity, property=self.property, limit=5, offset=5
        )
        self.assertEqual(5, len({statement.object.uri for statement in first_objects}))
        self.assertEqual(2, len({statement.object.uri for statement in second_objects}))
        self.assertEqual(7, self.bundle.get_extended_outgoing_objects_count(
            self.entity, self.property
        ))
        incoming_first = self.bundle.get_incoming_statements_of(
            self.entity, limit=5, iri_only=True
        )
        incoming_second = self.bundle.get_incoming_statements_of(
            self.entity, limit=5, offset=5, iri_only=True
        )
        self.assertEqual(5, len(incoming_first))
        self.assertEqual(2, len(incoming_second))
        self.assertEqual(7, self.bundle.get_incoming_statements_of_count(
            self.entity, skip_props=[]
        ))
        previews = self.bundle.get_incoming_section_previews(
            self.entity, incoming_first, skip_props=[]
        )
        self.assertEqual(5, len(previews))
        self.assertEqual(("Deputy 0", "Related"), previews["http://example.org/node0"])
        self.assertEqual(1, self.bundle.get_extended_outgoing_properties_count(
            self.entity, skip_props=[]
        ))


if __name__ == "__main__":
    unittest.main()
