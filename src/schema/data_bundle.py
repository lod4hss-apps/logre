from typing import List, Tuple, Dict
from collections import Counter
import json
import pandas as pd
from requests.exceptions import HTTPError
from graphly.schema import (
    Sparql,
    Graph,
    Model,
    Resource,
    Prefixes,
    Property,
    Statement,
    Sparql,
    Prefix,
)
from graphly.tools import prepare
from lib.utils import normalize_text, to_snake_case, from_snake_case
from lib.data_table import EntityFilter, find_relation_paths
from .model_framework import get_model_framework


class DataBundle:
    # Attributes
    name: str
    key: str
    base_uri: str

    # High level attributes
    prefixes: Prefixes
    endpoint: Sparql

    # Graphs
    model: Model
    data: Graph
    metadata: Graph

    def __init__(
        self,
        name: str,
        base_uri: str,
        prefixes: Prefixes,
        endpoint: Sparql,
        model_framework: str,
        prop_type_uri: str,
        prop_label_uri: str,
        prop_comment_uri: str,
        graph_data_uri: str,
        graph_model_uri: str,
        graph_metadata_uri: str,
    ) -> None:
        """
        Initialize a data bundle with its configuration, SPARQL endpoint, model framework, and graphs.

        Args:
            name (str): The name of the data bundle.
            base_uri (str): The base URI for the data bundle.
            prefixes (Prefixes): The set of prefixes to use, extended with the base prefix.
            endpoint (Sparql): The endpoint to run query against.
            model_framework (str): The framework used to represent the model.
            prop_type_uri (str): The URI for the property type.
            prop_label_uri (str): The URI for the property label.
            prop_comment_uri (str): The URI for the property comment.
            data_uri (str): The URI of the data graph.
            graph_model_uri (str): The URI of the model graph.
            graph_metadata_uri (str): The URI of the metadata graph.
        """
        # Attributes
        self.name = name
        self.key = to_snake_case(
            self.name.replace(" - ", "-")
        )  # To have a URL compatible name
        self.base_uri = base_uri
        unique_prefixes: Dict[str, Prefix] = {}
        for prefix in prefixes.prefix_list:
            if not prefix.short or prefix.short == "base":
                continue
            unique_prefixes[prefix.short] = prefix
        base_prefixes = list(unique_prefixes.values())
        self.prefixes = Prefixes(base_prefixes + [Prefix("base", base_uri)])
        self.endpoint = endpoint

        # Get the right model framework class
        ModelClass = get_model_framework(model_framework)
        self.model = ModelClass(
            self.endpoint,
            graph_model_uri,
            self.prefixes,
            self.prefixes.shorten(prop_type_uri),
            self.prefixes.shorten(prop_label_uri),
            self.prefixes.shorten(prop_comment_uri),
        )

        # Data graph
        self.data = Graph(self.endpoint, graph_data_uri, self.prefixes)

        # Metadata graph
        self.metadata = Graph(self.endpoint, graph_metadata_uri, self.prefixes)

    def attach_endpoint(self, endpoint: Sparql) -> None:
        """
        Rebind the bundle to another endpoint (used when editing endpoint settings).
        """
        self.endpoint = endpoint
        self.data.sparql = endpoint
        self.model.sparql = endpoint
        self.metadata.sparql = endpoint

    def load_model(self) -> None:
        """
        Load and update the model for the data bundle by fetching it from the model graph.

        Updates the current model with information from its configured graph using the defined prefixes.
        """
        # Fetch the Model
        try:
            print(
                f"[data_bundle] load_model start | bundle={self.name} | endpoint={self.endpoint.name if self.endpoint else None} | endpoint_url={self.endpoint.url if self.endpoint else None} | model_graph={self.model.uri}"
            )
            self.model.update()
            print(
                f"[data_bundle] load_model done | bundle={self.name} | classes={len(self.model.classes)} | properties={len(self.model.properties)}"
            )
        except HTTPError as err:
            status_code = err.response.status_code
            reason = err.response.reason
            message = f"There was an error while loading the data bundle {self.name}'s model.\n\n"
            message += f"[HTTP Error {status_code}]: {reason}\n\n{err.args[0]}"
            if err.response.status_code == 400:
                message += f"\n\n{err.response.text}"
            raise Exception(message)

    def has_usable_model(self) -> bool:
        """
        Indicate whether the current bundle has any non-datatype classes or properties loaded.

        Returns:
            bool: True if the SHACL/model graph provided at least one class (excluding built-in datatypes)
                  or one property definition, False otherwise.
        """
        if not self.model:
            return False
        has_classes = any(
            cls.class_uri != "rdfs:Datatype" for cls in self.model.classes
        )
        return has_classes or bool(self.model.properties)

    def run(self, text: str) -> List[Dict] | None:
        """
        Execute a SPARQL query against the configured endpoint.

        Args:
            text (str): The SPARQL query string to execute.

        Returns:
            List[Dict] | None: A list of result bindings if the query succeeds,
            or None if the execution fails.
        """
        return self.endpoint.run(text, self.prefixes)

    def find_entities(
        self,
        label: str = None,
        class_uri: str = None,
        limit: int | None = 10,
        offset: int | None = 0,
    ) -> List[Resource]:
        """
        Find entities in the data graph, optionally filtered by label and/or class.

        Executes a SPARQL query on the data graph to retrieve entities along with
        their URI, label, comment, and class. Results can be paginated with `limit`
        and `offset`.

        Args:
            label (str, optional): A label substring to filter entities by (case-insensitive).
            class_uri (str, optional): The URI of the class to filter entities by.
            limit (int | None, optional): The maximum number of entities to return. Defaults to 10.
            offset (int | None, optional): The number of entities to skip for pagination. Defaults to 0.

        Returns:
            List[Resource]: A list of resources matching the query.
        """
        # Prepare query
        label = label.replace("'", "\\'") if label else None
        filter_clause = (
            f"FILTER(CONTAINS(LCASE(?label_), LCASE('{label}'))) ." if label else ""
        )
        prepared_class_uri = prepare(class_uri, self.prefixes.shorts())
        query = f"""
            # DataBundle.find_entities()
            SELECT
                (?uri_ as ?uri)
                (COALESCE(?label_, '') as ?label)
                (COALESCE(?comment_, '') as ?comment)
                (COALESCE(?class_uri_, '{class_uri if class_uri else ""}') as ?class_uri)
            WHERE {{
                {self.data.sparql_begin}
                    ?uri_ {self.model.type_property} {prepared_class_uri if prepared_class_uri else "?class_uri_"} .
                    OPTIONAL {{ ?uri_ {self.model.label_property} ?label_ . }}
                    OPTIONAL {{ ?uri_ {self.model.comment_property} ?comment_ . }}
                {self.data.sparql_end}
                {filter_clause}
            }}
            {f"LIMIT {limit}" if limit else ""}
            {f"OFFSET {offset}" if offset else ""}
        """

        # Execute query
        response = self.data.run(query)

        # If there is no result, there is no point to go forward
        if not response:
            return []

        # Parse response into Resource instance list
        resources = [
            Resource(r["uri"], r["label"], r["comment"], r["class_uri"])
            for r in response
        ]

        return resources

    def get_outgoing_properties_of(self, entity: Resource) -> List[Property]:
        """
        Retrieve the outgoing properties of a given entity from the data graph.

        Executes a SPARQL query to find properties where the entity appears as the subject,
        optionally resolving the range class of the object. The properties are then
        enriched with model information such as labels and domains.

        Args:
            entity (Resource): The entity whose outgoing properties are retrieved.

        Returns:
            List[Property]: A list of properties outgoing from the given entity.
        """
        # Prepare the query
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        query = f"""
            SELECT DISTINCT 
                ?uri 
                (COALESCE(?range_class_uri_, '') as ?range_class_uri)
            WHERE {{ 
                {self.data.sparql_begin}
                    {entity_uri} ?uri ?o . 
                    OPTIONAL {{ ?o {self.model.type_property} ?range_class_uri_ . }}
                {self.data.sparql_end}
            }}
        """

        # Execute query
        response = self.data.run(query)

        # Find properties in model (for additional informations, labels, etc)
        domain_class_uri = entity.class_uri if entity.class_uri else None
        properties = [
            self.model.find_properties(
                prop["uri"],
                domain_class_uri=domain_class_uri,
                range_class_uri=prop["range_class_uri"],
            )
            for prop in response
        ]

        # Flatten the list
        properties = [p for props in properties for p in props]

        return properties

    def get_incoming_properties_of(self, entity: Resource) -> List[Property]:
        """
        Retrieve the incoming properties of a given entity from the data graph.

        Executes a SPARQL query to find properties where the entity appears as the object,
        optionally resolving the domain class of the subject. The properties are then
        enriched with model information such as labels and ranges.

        Args:
            entity (Resource): The entity whose incoming properties are retrieved.

        Returns:
            List[Property]: A list of properties incoming to the given entity.
        """
        # Prepare the query
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        query = f"""
            SELECT DISTINCT 
                ?uri 
                (COALESCE(?domain_class_uri_, '') as ?domain_class_uri)
            WHERE {{ 
                {self.data.sparql_begin}
                    ?s ?uri {entity_uri} . 
                    OPTIONAL {{ ?s {self.model.type_property} ?domain_class_uri_ . }}
                {self.data.sparql_end}
            }}
        """

        # Execute query
        response = self.data.run(query)

        # Find properties in model (for additional informations, labels, etc)
        range_class_uri = entity.class_uri if entity.class_uri else None
        properties = [
            self.model.find_properties(
                prop["uri"],
                domain_class_uri=prop["domain_class_uri"],
                range_class_uri=range_class_uri,
            )
            for prop in response
        ]

        # Flatten the list
        properties = [p for props in properties for p in props]

        return properties

    def get_card_properties_of(self, class_uri: str) -> List[Property]:
        """
        Retrieve the card properties of a given class from the model.

        Filters properties defined with a `card_of` matching the given class URI,
        and sorts them by their `order` attribute (properties without an order are placed last).

        Args:
            class_uri (str): The URI of the class whose card properties are retrieved.

        Returns:
            List[Property]: A sorted list of card properties for the class.
        """
        card_properties = [
            p
            for p in self.model.properties
            if p.card_of != None and p.card_of.uri == class_uri
        ]
        card_properties.sort(key=lambda p: p.order or 10**18)
        return card_properties

    def get_objects_of(
        self, entity: Resource, property: Property, limit: int = 5, offset: int = 0
    ) -> List[Statement]:
        """
        Retrieve the objects of a given entity for a specific property from the data graph.

        Pages through distinct objects before fetching their optional labels, comments,
        and types. Results are returned as `Statement` instances.

        Args:
            entity (Resource): The subject entity whose objects are retrieved.
            property (Property): The property whose objects are retrieved.
            limit (int, optional): The maximum number of objects to return. Defaults to 5.
            offset (int, optional): The number of objects to skip for pagination. Defaults to 0.

        Returns:
            List[Statement]: A list of statements representing the entity-property-object triples.
        """
        # Prepare the query
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        property_uri = prepare(property.uri, self.prefixes.shorts())
        object_class_uri = prepare(
            property.range.uri if property.range else None, self.prefixes.shorts()
        )
        is_range_datatype = (
            property.range.class_uri == "rdfs:Datatype" if property.range else False
        )
        query = f"""
            # DataBundle.get_objects_of()
            SELECT
                ?object_uri
                (COALESCE(?object_label_, '') as ?object_label)
                (COALESCE(?object_comment_, '') as ?object_comment)
                (COALESCE(?object_class_uri_, IF(isLiteral(?object_uri), DATATYPE(?object_uri), '')) as ?object_class_uri)
                (IF(isIRI(?object_uri), 'iri', IF(isBlank(?object_uri), 'blank', IF(isLiteral(?object_uri), 'literal', ''))) as ?resource_type)
            WHERE {{
                {self.data.sparql_begin}
                    {{ SELECT DISTINCT ?object_uri WHERE {{
                        {entity_uri} {property_uri} ?object_uri .
                        {f"?object_uri {self.model.type_property} {object_class_uri} ." if object_class_uri and not is_range_datatype else ""}
                    }} ORDER BY ?object_uri
                    {f"LIMIT {limit}" if limit is not None else ""}
                    {f"OFFSET {offset}" if offset else ""} }}
                    OPTIONAL {{ ?object_uri {self.model.label_property} ?object_label_ . }}
                    OPTIONAL {{ ?object_uri {self.model.comment_property} ?object_comment_ . }}
                    OPTIONAL {{ ?object_uri {self.model.type_property} ?object_class_uri_ . }}
                {self.data.sparql_end}
            }}
        """

        # Execute query
        response = self.data.run(query)

        # Make it unique based on object URI (can have duplicates because of multiple lables, comments, ...)
        response = list({d["object_uri"]: d for d in reversed(response)}.values())

        # Parse response into Statement instance list
        statements = [
            Statement(
                entity,
                property,
                Resource(
                    r["object_uri"],
                    r["object_label"],
                    r["object_comment"],
                    r["object_class_uri"],
                    r["resource_type"] or None,
                ),
            )
            for r in response
        ]

        return statements

    def get_objects_of_count(self, entity: Resource, property: Property) -> int:
        """
        Count the number of objects linked to a given entity by a specific property.

        Executes a SPARQL query to count all triples where the entity is the subject
        and the property is the predicate.

        Args:
            entity (Resource): The subject entity.
            property (Property): The property whose objects are counted.

        Returns:
            int: The number of objects associated with the entity via the property.
        """
        # Prepare the query
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        property_uri = prepare(property.uri, self.prefixes.shorts())
        object_class_uri = prepare(
            property.range.uri if property.range else None, self.prefixes.shorts()
        )
        is_range_datatype = (
            property.range.class_uri == "rdfs:Datatype" if property.range else False
        )
        query = f"""
            # DataBundle.get_objects_of_count()
            SELECT
                (COUNT(*) as ?count)
            WHERE {{
                {self.data.sparql_begin}
                    {entity_uri} {property_uri} ?object_uri .
                    {f"?object_uri {self.model.type_property} {object_class_uri} ." if object_class_uri and not is_range_datatype else ""}
                {self.data.sparql_end}
            }}
        """

        # Execute query
        response = self.data.run(query)

        return response[0]["count"]

    def get_subjects_of(
        self, entity: Resource, property: Property, limit: int = 5, offset: int = 0
    ) -> List[Statement]:
        """
        Retrieve the subjects of a given entity for a specific property from the data graph.

        Pages through distinct subjects before fetching their optional labels,
        comments, and types. Results are returned as `Statement` instances.

        Args:
            entity (Resource): The object entity whose subjects are retrieved.
            property (Property): The property whose subjects are retrieved.
            limit (int, optional): The maximum number of subjects to return. Defaults to 5.
            offset (int, optional): The number of subjects to skip for pagination. Defaults to 0.

        Returns:
            List[Statement]: A list of statements representing the subject-property-entity triples.
        """
        # Prepare the query
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        property_uri = prepare(property.uri, self.prefixes.shorts())
        subject_class_uri = prepare(
            property.domain.uri if property.domain else None, self.prefixes.shorts()
        )
        query = f"""
            # DataBundle.get_subjects_of()
            SELECT
                ?subject_uri
                (COALESCE(?subject_label_, '') as ?subject_label)
                (COALESCE(?subject_comment_, '') as ?subject_comment)
                (COALESCE(?subject_class_uri_, IF(isLiteral(?subject_uri), DATATYPE(?subject_uri), '')) as ?subject_class_uri)
                (IF(isIRI(?subject_uri), 'iri', IF(isBlank(?subject_uri), 'blank', IF(isLiteral(?subject_uri), 'literal', ''))) as ?resource_type)
            WHERE {{
                {self.data.sparql_begin}
                    {{ SELECT DISTINCT ?subject_uri WHERE {{
                        ?subject_uri {property_uri} {entity_uri} .
                        {f"?subject_uri {self.model.type_property} {subject_class_uri} ." if subject_class_uri else ""}
                    }} ORDER BY ?subject_uri
                    {f"LIMIT {limit}" if limit is not None else ""}
                    {f"OFFSET {offset}" if offset else ""} }}
                    OPTIONAL {{ ?subject_uri {self.model.label_property} ?subject_label_ . }}
                    OPTIONAL {{ ?subject_uri {self.model.comment_property} ?subject_comment_ . }}
                    OPTIONAL {{ ?subject_uri {self.model.type_property} ?subject_class_uri_ . }}
                {self.data.sparql_end}
            }}
        """

        # Execute query
        response = self.data.run(query)

        # Make it unique based on subject URI (can have duplicates because of multiple lables, comments, ...)
        response = list({d["subject_uri"]: d for d in reversed(response)}.values())

        # Parse response into Statement instance list
        statements = [
            Statement(
                Resource(
                    r["subject_uri"],
                    r["subject_label"],
                    r["subject_comment"],
                    r["subject_class_uri"],
                    r["resource_type"] or None,
                ),
                property,
                entity,
            )
            for r in response
        ]

        return statements

    def get_subjects_of_count(self, entity: Resource, property: Property) -> int:
        """
        Count the number of subjects linked to a given entity by a specific property.

        Executes a SPARQL query to count all triples where the property points to the entity
        as the object.

        Args:
            entity (Resource): The object entity.
            property (Property): The property whose subjects are counted.

        Returns:
            int: The number of subjects associated with the entity via the property.
        """
        # Prepare the query
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        property_uri = prepare(property.uri, self.prefixes.shorts())
        subject_class_uri = prepare(
            property.domain.uri if property.domain else None, self.prefixes.shorts()
        )
        query = f"""
            # DataBundle.get_objects_of_count()
            SELECT
                (COUNT(*) as ?count)
            WHERE {{
                {self.data.sparql_begin}
                    ?subject_uri {property_uri} {entity_uri} .
                    {f"?subject_uri {self.model.type_property} {subject_class_uri} ." if subject_class_uri else ""}
                {self.data.sparql_end}
            }}
        """

        # Execute query
        response = self.data.run(query)

        return response[0]["count"]

    def get_outgoing_statements_of(
        self, entity: Resource, skip_props: List[Property] = [],
        property: Property | None = None, limit: int | None = None, offset: int = 0,
    ) -> List[Statement]:
        """
        Retrieve outgoing statements, optionally restricted to a property and a page of IRI objects.

        Executes a SPARQL query to fetch all triples where the entity is the subject,
        including object URI, label, class, and resource type. Skipped properties are
        excluded from the results.

        Args:
            entity (Resource): The subject entity whose outgoing statements are retrieved.
            skip_props (List[Property], optional): A list of properties to exclude from the results.
            property (Property, optional): Restrict results to one predicate.
            limit (int, optional): Page the IRI objects when a property is supplied.
            offset (int, optional): Offset within the matching objects.

        Returns:
            List[Statement]: A list of statements representing the outgoing triples.
        """
        # Prepare the query
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        skip_prop_str = (
            ", ".join(
                list(set([prepare(p.uri, self.prefixes.shorts()) for p in skip_props]))
            )
            if len(skip_props) != 0
            else ""
        )
        predicate = prepare(property.uri, self.prefixes.shorts()) if property else "?p"
        candidates = f"{entity_uri} {predicate} ?o ."
        if property and limit is not None:
            candidates = f"""
                {{ SELECT DISTINCT ?o WHERE {{
                    {candidates}
                    FILTER(isIRI(?o))
                }} ORDER BY ?o LIMIT {limit} OFFSET {offset} }}
            """
        query = f"""
            # DataBundle.get_all_outgoing_statements()
            SELECT DISTINCT
                ?p ?o (isLiteral(?o) as ?is_literal) 
                (COALESCE(?o_label_, '') as ?o_label)
                (COALESCE(?o_class_uri_, '') as ?o_class_uri)
            WHERE {{ 
                {self.data.sparql_begin}
                    {candidates}
                    {f'BIND({predicate} AS ?p)' if property else ''}
                    OPTIONAL {{ ?o {self.model.type_property} ?o_class_uri_ . }}
                    OPTIONAL {{ ?o {self.model.label_property} ?o_label_ . }}
                    {f"FILTER(?p NOT IN ({skip_prop_str}))" if len(skip_props) else ""}
                {self.data.sparql_end}
            }}
        """

        # Execute query
        response = self.data.run(query)

        # Optional enrichment can produce several rows per object.
        if property and limit is not None:
            response = list({r["o"]: r for r in reversed(response)}.values())
        to_return = [
            Statement(
                entity,
                self.model.find_properties(r["p"])[0],
                Resource(
                    r["o"],
                    r["o_label"],
                    class_uri=r["o_class_uri"],
                    resource_type="literal" if r["is_literal"] == "true" else "iri",
                ),
            )
            for r in response
        ]

        return to_return

    def get_extended_outgoing_objects_count(
        self, entity: Resource, property: Property
    ) -> int:
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        property_uri = prepare(property.uri, self.prefixes.shorts())
        query = f"""
            SELECT (COUNT(DISTINCT ?o) AS ?count) WHERE {{
                {self.data.sparql_begin}
                    {entity_uri} {property_uri} ?o .
                    FILTER(isIRI(?o))
                {self.data.sparql_end}
            }}
        """
        return int(self.data.run(query)[0]["count"])

    def get_extended_outgoing_properties(
        self, entity: Resource, skip_props: List[Property], limit: int, offset: int = 0
    ) -> List[Property]:
        """Page through predicates with IRI objects that are not already on the card."""
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        excluded = ", ".join(
            sorted({prepare(p.uri, self.prefixes.shorts()) for p in skip_props})
        )
        query = f"""
            SELECT DISTINCT ?p WHERE {{
                {self.data.sparql_begin}
                    {entity_uri} ?p ?o .
                    FILTER(isIRI(?o))
                    {f'FILTER(?p NOT IN ({excluded}))' if excluded else ''}
                {self.data.sparql_end}
            }} ORDER BY ?p LIMIT {limit} OFFSET {offset}
        """
        return [self.model.find_properties(row["p"])[0] for row in self.data.run(query)]

    def get_extended_outgoing_properties_count(
        self, entity: Resource, skip_props: List[Property]
    ) -> int:
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        excluded = ", ".join(
            sorted({prepare(p.uri, self.prefixes.shorts()) for p in skip_props})
        )
        query = f"""
            SELECT (COUNT(DISTINCT ?p) AS ?count) WHERE {{
                {self.data.sparql_begin}
                    {entity_uri} ?p ?o .
                    FILTER(isIRI(?o))
                    {f'FILTER(?p NOT IN ({excluded}))' if excluded else ''}
                {self.data.sparql_end}
            }}
        """
        return int(self.data.run(query)[0]["count"])

    def get_incoming_statements_of(
        self,
        entity: Resource,
        limit: int = 5,
        offset: int = 0,
        skip_props: List[Property] = [],
        iri_only: bool = False,
    ) -> List[Statement]:
        """
        Retrieve incoming statements, paging subjects and predicates before enrichment.

        Executes a SPARQL query to fetch all triples where the entity is the object,
        including subject URI, label, and class. Skipped properties are excluded from the results.

        Args:
            entity (Resource): The object entity whose incoming statements are retrieved.
            limit (int, optional): The maximum number of statements to return. Defaults to 5.
            offset (int, optional): The number of statements to skip for pagination. Defaults to 0.
            skip_props (List[Property], optional): A list of properties to exclude from the results.
            iri_only (bool, optional): Exclude blank subjects (used by the entity card).

        Returns:
            List[Statement]: A list of statements representing the incoming triples.
        """
        # Prepare the query
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        skip_prop_str = (
            ", ".join(
                list(set([prepare(p.uri, self.prefixes.shorts()) for p in skip_props]))
            )
            if len(skip_props) != 0
            else ""
        )
        query = f"""
            # DataBundle.get_all_outgoing_statements()
            SELECT DISTINCT
                ?s ?p
                (COALESCE(?s_label_, '') as ?s_label)
                (COALESCE(?s_class_uri_, '') as ?s_class_uri)
            WHERE {{ 
                {self.data.sparql_begin}
                    {{ SELECT DISTINCT ?s ?p WHERE {{
                        ?s ?p {entity_uri} .
                        {"FILTER(isIRI(?s))" if iri_only else ""}
                        {f"FILTER(?p NOT IN ({skip_prop_str}))" if len(skip_props) else ""}
                    }} ORDER BY ?s ?p LIMIT {limit} OFFSET {offset} }}
                    OPTIONAL {{ ?s {self.model.type_property} ?s_class_uri_ . }}
                    OPTIONAL {{ ?s {self.model.label_property} ?s_label_ . }}
                {self.data.sparql_end}
            }}
        """

        # Execute query
        response = self.data.run(query)

        # Optional labels and types can produce several rows per subject/predicate.
        to_return = [
            Statement(
                Resource(r["s"], r["s_label"], class_uri=r["s_class_uri"]),
                self.model.find_properties(r["p"])[0],
                entity,
            )
            for r in {(r["s"], r["p"]): r for r in reversed(response)}.values()
        ]

        return to_return

    def get_incoming_section_previews(
        self, entity: Resource, statements: List[Statement], skip_props: List[Property]
    ) -> Dict[str, Tuple[str, str]]:
        """Find one labeled related resource per incoming subject on the current page.

        This is a single query for the page, independent of the ontology's class and
        property names. The link to the current entity is excluded from the preview.
        """
        subjects = {statement.subject.uri: statement.subject for statement in statements}
        if not subjects:
            return {}

        values = " ".join(
            prepare(uri, self.prefixes.shorts()) for uri in sorted(subjects)
        )
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        excluded = ", ".join(
            sorted({prepare(prop.uri, self.prefixes.shorts()) for prop in skip_props})
        )
        query = f"""
            # DataBundle.get_incoming_section_previews()
            SELECT DISTINCT ?s ?p ?o ?label WHERE {{
                {self.data.sparql_begin}
                    VALUES ?s {{ {values} }}
                    ?s ?p ?o .
                    FILTER(isIRI(?o) && ?o != {entity_uri})
                    {f'FILTER(?p NOT IN ({excluded}))' if excluded else ''}
                    ?o {self.model.label_property} ?label .
                {self.data.sparql_end}
            }}
        """
        candidates = {}
        for row in self.data.run(query):
            subject_uri = row["s"]
            label = str(row["label"]).strip()
            if (
                subject_uri not in subjects or not label
                or label == subjects[subject_uri].get_text().strip()
            ):
                continue
            candidates.setdefault(subject_uri, []).append((label, row["p"]))

        # A label shared by many subjects (e.g. the legislature name) is a less
        # useful preview than a label that distinguishes one incoming statement.
        frequency = Counter(
            label for values in candidates.values()
            for label in {value[0] for value in values}
        )
        previews = {}
        for subject_uri, values in candidates.items():
            label, property_uri = min(
                values, key=lambda value: (frequency[value[0]], value[1], value[0])
            )
            properties = self.model.find_properties(property_uri)
            property_label = properties[0].get_text() if properties else property_uri
            previews[subject_uri] = (label, property_label)
        return previews

    def get_incoming_statements_of_count(
        self, entity: Resource, skip_props: List[Property] | None = None
    ) -> int:
        """
        Count incoming statements, excluding the provided properties (or system properties by default).

        Executes a SPARQL query to count all triples where the entity is the object
        and filters out statements using the model's type, label, and comment properties.

        Args:
            entity (Resource): The object entity whose incoming statements are counted.

        Returns:
            int: The number of incoming statements for the entity.
        """
        # Prepare the query
        entity_uri = prepare(entity.uri, self.prefixes.shorts())
        if skip_props is not None:
            excluded = ", ".join(
                sorted({prepare(p.uri, self.prefixes.shorts()) for p in skip_props})
            )
        else:
            excluded = ", ".join(
                (self.model.type_property, self.model.label_property, self.model.comment_property)
            )
        query = f"""
            # DataBundle.get_all_outgoing_statements()
            SELECT (COUNT(*) as ?count)
            WHERE {{ 
                {self.data.sparql_begin}
                    ?s ?p {entity_uri} .
                    {"FILTER(isIRI(?s))" if skip_props is not None else ""}
                    {f'FILTER(?p NOT IN ({excluded}))' if excluded else ''}
                {self.data.sparql_end}
            }}
        """

        # Execute query
        response = self.data.run(query)

        return int(response[0]["count"])

    def __data_table_prepare_sorting(
        self,
        sort_col: str,
        sort_way: str,
        needed_properties: List[Property],
        class_uri: str,
    ) -> Tuple[str, str]:
        """
        Prepare the SPARQL components for sorting a data table by a specified column.

        Determines the SPARQL pattern needed to sort by the given property, handling
        outgoing vs. incoming properties and whether the property is a literal or requires
        fetching a label. Also generates the ORDER BY clause based on the sorting direction.

        Args:
            sort_col (str): The column label to sort by, or None for no sorting.
            sort_way (str): The sorting direction, either 'ASC' or 'DESC'.
            needed_properties (List[Property]): The list of properties available for the class.
            class_uri (str): The URI of the class for which the data table is built.

        Returns:
            Tuple[str, str]: A tuple containing the SPARQL pattern for sorting and the ORDER BY clause.
        """
        # Prepare sorting
        if sort_col is not None:
            column_names = self.__data_table_get_display_names(
                needed_properties, class_uri
            )
            sort_prop = needed_properties[column_names.index(sort_col)]
            if sort_prop.domain.uri == class_uri:  # ie: is outgoing
                if (
                    sort_prop.range.class_uri == "rdfs:Datatype"
                ):  # ie: no need to get the label
                    sort_prop = f"?uri_ {prepare(sort_prop.uri, self.prefixes.shorts())} ?sort_on ."
                else:  # ie: need extra path to the label
                    sort_prop = f"?uri_ {prepare(sort_prop.uri, self.prefixes.shorts())} ?sort_entity . ?sort_entity {self.model.label_property} ?sort_on ."
            else:  # ie: is incoming
                if (
                    sort_prop.range.class_uri == "rdfs:Datatype"
                ):  # ie: no need to get the label
                    sort_prop = f"?sort_on {prepare(sort_prop.uri, self.prefixes.shorts())} ?uri_ ."
                else:  # ie: need extra path to the label
                    sort_prop = f"?sort_entity {prepare(sort_prop.uri, self.prefixes.shorts())} ?uri_ . ?sort_entity {self.model.label_property} ?sort_on ."

            # Create the SPARQL appendix for the sorting
            if sort_way == "ASC":
                order_by = "ORDER BY ASC(?sort_on) ?uri_"
            else:
                order_by = "ORDER BY DESC(?sort_on) ?uri_"
        else:  # ie: no sorting
            sort_prop = ""
            order_by = "ORDER BY ?uri_"

        return sort_prop, order_by

    def __data_table_prepare_filtering(
        self,
        filters: List[Tuple[str, str] | EntityFilter],
        filter_operator: str,
        class_uri: str,
    ) -> str:
        """Combine independent filters without multiplying the entity rows."""
        if filter_operator not in ("AND", "OR"):
            raise ValueError(f"Unsupported filter operator: {filter_operator}")

        conditions = []
        for index, criterion in enumerate(filters):
            if isinstance(criterion, EntityFilter):
                entity_filter = criterion
            else:
                column_name, value = criterion
                entity_filter = EntityFilter(class_uri, column_name, value)

            if not entity_filter.column_name or not entity_filter.value or not entity_filter.value.strip():
                continue
            target_class_uri = entity_filter.class_uri
            if entity_filter.path not in find_relation_paths(
                self.model.properties, class_uri, target_class_uri
            ):
                raise ValueError("No model relation matches the selected filter path")

            target_properties = self.__data_table_get_properties(target_class_uri)
            target_names = self.__data_table_get_display_names(
                target_properties, target_class_uri
            )
            filter_prop = target_properties[target_names.index(entity_filter.column_name)]
            value_var = f"?filter_value_{index}"
            entity_var = f"?filter_entity_{index}"
            target_var = "?uri_"
            path_patterns = []
            for step_index, step in enumerate(entity_filter.path):
                next_var = f"?filter_node_{index}_{step_index}"
                edge = prepare(step.property_uri, self.prefixes.shorts())
                if step.reverse:
                    path_patterns.append(f"{next_var} {edge} {target_var} .")
                else:
                    path_patterns.append(f"{target_var} {edge} {next_var} .")
                path_patterns.append(
                    f"{next_var} {self.model.type_property} "
                    f"{prepare(step.to_class_uri, self.prefixes.shorts())} ."
                )
                target_var = next_var

            predicate = prepare(filter_prop.uri, self.prefixes.shorts())
            if filter_prop.domain and filter_prop.domain.uri == target_class_uri:
                if filter_prop.range and filter_prop.range.class_uri == "rdfs:Datatype":
                    pattern = f"{target_var} {predicate} {value_var} ."
                else:
                    pattern = f"{target_var} {predicate} {entity_var} . {entity_var} {self.model.label_property} {value_var} ."
            elif filter_prop.range and filter_prop.range.uri == target_class_uri:
                pattern = f"{entity_var} {predicate} {target_var} . {entity_var} {self.model.label_property} {value_var} ."
            else:
                raise ValueError("Filter property is not attached to its selected class")

            search_value = json.dumps(
                normalize_text(entity_filter.value), ensure_ascii=False
            )
            conditions.append(
                f"EXISTS {{ {' '.join(path_patterns)} {pattern} "
                f"FILTER(CONTAINS(LCASE(STR({value_var})), LCASE({search_value}))) }}"
            )

        if not conditions:
            return ""
        joiner = " && " if filter_operator == "AND" else " || "
        return f"FILTER({joiner.join(conditions)})"

    def __data_table_get_select_property(
        self, property: Property, index: int, class_uri: str
    ) -> str:
        """
        Generate the SPARQL SELECT expression for a property in a data table query.

        Creates a GROUP_CONCAT expression to aggregate values for the property, handling
        outgoing and incoming properties differently. The resulting variable name is
        made unique using an internal index-based alias.

        Args:
            property (Property): The property for which the SELECT expression is generated.
            index (int): The index to append to the variable name to ensure uniqueness.
            class_uri (str): The URI of the class for which the data table is built.

        Returns:
            str: The SPARQL SELECT expression for the property.
        """
        # Use safe internal variable names (independent from RDF labels/content)
        base_label = self.__data_table_get_internal_var_name(index)
        column_alias = self.__data_table_get_column_var_name(property, index, class_uri)
        if property.domain and class_uri == property.domain.uri:  # i.e. is outgoing
            return f"(GROUP_CONCAT(DISTINCT COALESCE(?{base_label}_, ''); separator=\" - \") as ?{column_alias})"
        else:  # i.e. is incoming
            return f"(GROUP_CONCAT(DISTINCT COALESCE(?{base_label}_, ''); separator=\" - \") as ?{column_alias})"

    def __data_table_get_where_property(
        self, property: Property, index: int, class_uri: str
    ) -> str:
        """
        Generate the SPARQL WHERE clause for a property in a data table query.

        Creates an OPTIONAL pattern to retrieve the property's values for a given class,
        handling outgoing and incoming properties differently. For object properties,
        fetches the labels instead of URIs for display in the data table.

        Args:
            property (Property): The property for which the WHERE clause is generated.
            index (int): The index to append to variable names to ensure uniqueness.
            class_uri (str): The URI of the class for which the data table is built.

        Returns:
            str: The SPARQL WHERE clause fragment for the property.
        """
        # Get the property URI
        property_uri = prepare(property.uri, self.prefixes.shorts())
        # Use safe internal variable names (independent from RDF labels/content)
        property_label = self.__data_table_get_internal_var_name(index)
        if property.domain and class_uri == property.domain.uri:  # i.e. is outgoing
            # When the property is already a "value property" (label, comment, or other values), directly retrieve the value
            if (
                property_uri == self.model.label_property
                or property_uri == self.model.comment_property
                or property.range.class_uri == "rdfs:Datatype"
            ):
                return (
                    "OPTIONAL { " + f"?uri_ {property_uri} ?{property_label}_" + " . }"
                )
            else:
                # Because we want to display labels and not URIs in the data table cells, once ranges are fetched, get the label out of them
                return (
                    "OPTIONAL { "
                    + f"?uri_ {property_uri} ?{property_label}_uri"
                    + " . "
                    + "OPTIONAL { "
                    + f"?{property_label}_uri {self.model.label_property} ?{property_label}_"
                    + " . } }"
                )
        else:  # i.e. is incoming ("value properties" are impossible here)
            # Because we want to display labels and not URIs in the data table cells, once domains are fetched, get the label out of them
            return (
                "OPTIONAL { "
                + f"?{property_label}_uri {property_uri} ?uri_"
                + " . "
                + "OPTIONAL { "
                + f"?{property_label}_uri {self.model.label_property} ?{property_label}_"
                + " . } }"
            )

    @staticmethod
    def __data_table_get_internal_var_name(index: int) -> str:
        """Return a safe internal variable stem for data-table SPARQL queries."""
        return f"col_{index}"

    def __data_table_get_column_var_name(
        self, property: Property, index: int, class_uri: str
    ) -> str:
        property_label = self.__data_table_get_internal_var_name(index)
        if property.domain and property.domain.uri == class_uri:
            return property_label
        return f"{property_label}_inc"

    def __data_table_get_display_name(self, property: Property, class_uri: str) -> str:
        range_label = (
            property.range.label
            if property.range and property.range.label
            else property.range.uri
            if property.range and property.range.uri
            else ""
        )
        label = f"{property.label} ({range_label})" if range_label else property.label
        if not (property.domain and property.domain.uri == class_uri):
            label = f"{label} (incoming)"
        return label

    def __data_table_get_properties(self, class_uri: str) -> List[Property]:
        properties = [
            prop
            for prop in self.model.properties
            if prop.card_of and prop.card_of.uri == class_uri
        ]
        properties.sort(key=lambda prop: prop.order or 10**18)
        return properties

    def __data_table_get_display_names(
        self, properties: List[Property], class_uri: str
    ) -> List[str]:
        base_names = [
            self.__data_table_get_display_name(prop, class_uri) for prop in properties
        ]
        fixed_names = {
            "URI",
            "Outgoing count",
            "Incoming count",
            "Open in Logre",
            "Open external",
        }
        reserved = set(base_names) | fixed_names
        used = set()
        names = []
        for base_name in base_names:
            name = base_name
            if name in used or name in fixed_names:
                suffix = 2
                name = f"{base_name} [{suffix}]"
                while name in reserved or name in used:
                    suffix += 1
                    name = f"{base_name} [{suffix}]"
            names.append(name)
            used.add(name)
        return names

    @staticmethod
    def __as_sparql_uri_term(uri: str) -> str | None:
        """
        Convert a raw URI/bnode string to a safe SPARQL term for VALUES.
        """
        if not uri:
            return None
        text = str(uri).strip()
        if not text:
            return None
        if text.startswith("_:"):
            return text
        if text.startswith("<") and text.endswith(">"):
            return text
        return f"<{text}>"

    def get_data_table_columns_names(self, cls: Resource) -> List[str]:
        """
        Get the display names of the data table columns for a given class.

        Filters properties that are associated with the class as cards, sorts them
        by their order attribute, and formats them as "label (range label)".

        Args:
            cls (Resource): The class whose data table column names are retrieved.

        Returns:
            List[str]: A list of column names for the data table.
        """
        needed_properties = self.__data_table_get_properties(cls.uri)
        return self.__data_table_get_display_names(needed_properties, cls.uri)

    def get_data_table(
        self,
        cls: Resource,
        limit: int = None,
        offset: int = 0,
        sort_col: str = None,
        sort_way: str = None,
        filter_col: str = None,
        filter_value: str = None,
        filters: List[Tuple[str, str] | EntityFilter] | None = None,
        filter_operator: str = "AND",
    ) -> pd.DataFrame:
        """
        Generate a data table for a given class, optionally supporting pagination, sorting, and filtering.

        Builds and executes a SPARQL query to fetch all instances of the class, along with
        their card properties. Supports filtering by a specific column and value, sorting
        by a column, and paginating results with limit and offset. Also computes counts
        of incoming and outgoing triples for each instance and returns a formatted DataFrame.

        Args:
            cls (Resource): The class whose data table is generated.
            limit (int, optional): Maximum number of instances to return. Defaults to None (no limit).
            offset (int, optional): Number of instances to skip for pagination. Defaults to 0.
            sort_col (str, optional): Column label to sort by. Defaults to None.
            sort_way (str, optional): Sorting direction, 'ASC' or 'DESC'. Defaults to None.
            filter_col (str, optional): Legacy single column filter. Defaults to None.
            filter_value (str, optional): Legacy filter value. Defaults to None.
            filters (list, optional): Column/value pairs to combine. Defaults to None.
            filter_operator (str, optional): "AND" or "OR". Defaults to "AND".

        Returns:
            pd.DataFrame: A DataFrame containing the instances, their properties, and counts of incoming and outgoing triples.
        """
        # List all wanted properties for this class (according to ontology)
        needed_properties = self.__data_table_get_properties(cls.uri)

        class_uri = cls.uri
        class_uri_prepared = prepare(class_uri, self.prefixes.shorts())

        # Prepare Sorting
        sort_prop_str1, order_by = self.__data_table_prepare_sorting(
            sort_col, sort_way, needed_properties, class_uri
        )

        # Prepare filtering (keep single-filter calls compatible).
        active_filters = filters if filters is not None else [(filter_col, filter_value)]
        filter_clause = self.__data_table_prepare_filtering(
            active_filters, filter_operator, class_uri
        )

        # For each wanted properties, used the small private function to build SPARQL "select" text
        select_properties = "\n                ".join(
            [
                self.__data_table_get_select_property(prop, i, class_uri)
                for i, prop in enumerate(needed_properties)
            ]
        )
        # For each wanted properties, used the small private function to build SPARQL "where" text
        where_properties = "\n                    ".join(
            [
                self.__data_table_get_where_property(prop, i, class_uri)
                for i, prop in enumerate(needed_properties)
            ]
        )

        # Add the pagination
        limit = f"LIMIT {limit}" if limit else ""
        offset = f"OFFSET {offset}" if offset else ""

        # Build the query
        query = f"""
            # DataBundle.get_data_table()
            SELECT
                (COALESCE(?uri_, '') as ?uri)
                {select_properties}
            WHERE {{
                {self.data.sparql_begin}
                    {{
                        SELECT {"DISTINCT " if sort_col is None else ""}?uri_
                        WHERE {{ 
                            ?uri_ {self.model.type_property} {class_uri_prepared} . 
                            {filter_clause}
                            {sort_prop_str1}
                        }}
                        {order_by}
                        {offset}
                        {limit}
                    }}
                    {where_properties}
                {self.data.sparql_end}
            }}
            GROUP BY ?uri_
        """

        # Execute the query (fetch instances with labels etc)
        instances = self.data.sparql.run(query, self.prefixes)

        # If there is no row at all, avoid count queries with empty VALUES
        if not instances:
            return pd.DataFrame()

        # For each class instance, count outgoings/incomings triples number
        uris = []
        for record in instances:
            raw_uri = record.get("uri")
            prepared_uri = self.__as_sparql_uri_term(raw_uri)
            if prepared_uri:
                uris.append(prepared_uri)

        # Keep unique URIs while preserving order
        uris = list(dict.fromkeys(uris))

        if uris:
            try:
                outgoings = self.data.sparql.run(
                    f"""
                    # DataBundle.get_data_table() request 2: outgoing count
                    SELECT ?uri (COALESCE(COUNT(?outgoing), '0') as ?outgoing_count) 
                    WHERE {{
                        {self.data.sparql_begin}
                            VALUES ?uri {{ {" ".join(uris)} }}
                            ?uri ?p ?outgoing .
                        {self.data.sparql_end}
                    }} GROUP BY ?uri
                """,
                    self.prefixes,
                )
                outgoings = pd.DataFrame(outgoings)
            except HTTPError as err:
                print(
                    f"[DATA TABLE WARNING] Outgoing count query failed ({err.response.status_code}): {err.response.reason}"
                )
                outgoings = pd.DataFrame()

            try:
                incomings = self.data.sparql.run(
                    f"""
                    # DataBundle.get_data_table() request 3: incoming count
                    SELECT ?uri (COALESCE(COUNT(?incoming), '0') as ?incoming_count) 
                    WHERE {{
                        {self.data.sparql_begin}
                            VALUES ?uri {{ {" ".join(uris)} }}
                            ?incoming ?p ?uri .
                        {self.data.sparql_end}
                    }} GROUP BY ?uri
                """,
                    self.prefixes,
                )
                incomings = pd.DataFrame(incomings)
            except HTTPError as err:
                print(
                    f"[DATA TABLE WARNING] Incoming count query failed ({err.response.status_code}): {err.response.reason}"
                )
                incomings = pd.DataFrame()
        else:
            outgoings = pd.DataFrame()
            incomings = pd.DataFrame()

        # Final DataFrame
        df = pd.DataFrame(data=instances)

        # Append the outgoings counts
        if len(outgoings):
            df = df.merge(outgoings, how="left").copy()
            df["outgoing_count"] = df["outgoing_count"].fillna(0)
        else:
            df["outgoing_count"] = "0"

        # Append the incoming counts
        if len(incomings):
            df = df.merge(incomings, how="left").copy()
            df["incoming_count"] = df["incoming_count"].fillna(0)
        else:
            df["incoming_count"] = "0"

        prop_var_names = [
            self.__data_table_get_column_var_name(prop, i, class_uri)
            for i, prop in enumerate(needed_properties)
        ]
        display_names = self.__data_table_get_display_names(needed_properties, class_uri)
        if len(df) != 0:
            ordered_columns = (
                ["uri"] + prop_var_names + ["outgoing_count", "incoming_count"]
            )
            df = df[ordered_columns]
            df.columns = ["URI"] + display_names + ["Outgoing count", "Incoming count"]

        return df

    def get_class_instances_count(
        self, cls: Resource, filter_col_name: str = None, filter_content: str = None
    ) -> int:
        """
        Count the number of instances of a given class, optionally applying a filter on a property.

        Builds and executes a SPARQL query to count instances of the class. If a filter
        column and value are provided, only instances matching the filter are counted.
        Supports filtering on both outgoing and incoming properties.

        Args:
            cls (Resource): The class whose instances are counted.
            filter_col_name (str, optional): The label of the property to filter on. Defaults to None.
            filter_content (str, optional): The value to filter the property by. Defaults to None.

        Returns:
            int: The number of class instances matching the criteria.
        """
        # Prepare the filter text
        filter_ = ""
        if filter_col_name and filter_content:
            # List all wanted properties for this class (according to ontology)
            needed_properties = [
                prop for prop in self.model.properties if prop.card_of.uri == cls.uri
            ]
            needed_properties.sort(key=lambda x: x.order)

            # Find the property to filter on
            target_property = next(
                prop
                for prop in needed_properties
                if prop.label == filter_col_name.replace("(inc)", "").strip()
            )

            if "(inc)" in filter_col_name:  # i.e. property is incoming
                filter_ = f'?value {prepare(target_property.uri, self.prefixes.shorts())} ?uri . ?value {self.model.label_property} ?label . FILTER(CONTAINS(LCASE(STR(?label)), LCASE("{filter_content}")))'
            else:  # i.e. property is outgoing
                filter_ = f'?uri {prepare(target_property.uri, self.prefixes.shorts())} ?value . ?value {self.model.label_property} ?label . FILTER(CONTAINS(LCASE(STR(?label)), LCASE("{filter_content}")))'

        # Make sure the class URI is correctly formated
        class_uri = prepare(cls.uri, self.prefixes.shorts())

        # Build the query
        query = f"""
            # DataBundle.get_class_count()
            SELECT (COUNT(?uri) AS ?count)
            WHERE {{
                {self.data.sparql_begin}
                    ?uri {self.model.type_property} {class_uri} .
                    {filter_}
                {self.data.sparql_end}
            }}
        """

        # Execute the query (count instances)
        counts = self.data.sparql.run(query, self.prefixes)

        return int(counts[0]["count"])

    def get_entity_basics(self, uri: str) -> Resource:
        """
        Retrieve basic information about an entity, including its label, comment, and class.

        Executes a SPARQL query to fetch optional details for the entity URI and returns
        them as a Resource object.

        Args:
            uri (str): The URI of the entity to retrieve.

        Returns:
            Resource: An object containing the entity's URI, label, comment, and class URI.
        """
        # Make sure the URI is correctly formated
        entity_uri = prepare(uri, self.prefixes.shorts())

        # Build the query text
        query = f"""
            # DataBundle.get_entity_basics()
            SELECT 
                (COALESCE(?label_, '') as ?label)
                (COALESCE(?comment_, '') as ?comment)
                (COALESCE(?class_uri_, '') as ?class_uri)
            WHERE {{
                {self.data.sparql_begin}
                    OPTIONAL {{ {entity_uri} {self.model.label_property} ?label_ . }}
                    OPTIONAL {{ {entity_uri} {self.model.comment_property} ?comment_ . }}
                    OPTIONAL {{ {entity_uri} {self.model.type_property} ?class_uri_ . }}
                {self.data.sparql_end}
            }}
        """

        # Execute the query
        infos = self.data.run(query)[0]

        # Build the resource
        resource = Resource(uri, infos["label"], infos["comment"], infos["class_uri"])

        return resource

    def dump_nq(self) -> str:
        """
        Export the entire data bundle in N-Quads (NQ) format as a single string.

        Combines the model, data, and metadata graphs into a single N-Quads representation,
        including graph information for each triple.

        Returns:
            str: The N-Quads representation of the data bundle.
        """
        # In nq format, triples are actually not triples, but quads.
        # It means that all information are in actually one single file, with graph information in it.
        # Therefore, everything can be return as a single string.
        content = ""
        content += self.model.dump_nquad()  # Add the data bundle model
        content += self.data.dump_nquad()  # Add the data bundle data
        content += self.metadata.dump_nquad()  # Add the data bundle metadata
        return content

    def dump_ttl(self) -> Dict[str, str]:
        """
        Export the data bundle in Turtle (TTL) format, split by graph type.

        Since Turtle format does not include graph information, the data, model, and
        metadata graphs are exported separately. Returns a dictionary mapping graph
        types to their TTL string representation.

        Returns:
            Dict[str, str]: A dictionary with keys 'data', 'model', 'metadata' and their
                            corresponding Turtle content as values.
        """
        # In ttl format, graph information are not present.
        # Therefore, there is the need to split information in 3 differents extractions (data, model, metadata)
        # Hence the returned thing is a dictionary of strings (data, model, metadata)
        return {
            "data": self.data.dump_turtle(),  # Data bundle data
            "model": self.model.dump_turtle(),  # Data bundle model
            "metadata": self.metadata.dump_turtle(),  # Data bundle metadata
        }

    def dump_csv(self) -> Dict[str, pd.DataFrame]:
        """
        Export the data bundle as CSVs, organized for human readability.

        Generates a dictionary of DataFrames where each class from the model has its
        own CSV with columns representing card properties and rows representing instance
        values. Additionally, includes two CSVs describing the model itself: one for
        classes and one for properties.

        Returns:
            Dict[str, pd.DataFrame]: A dictionary mapping class and model identifiers to
                                    their corresponding CSV DataFrames.
        """
        # The CSV format dump is different than the two others:
        # Two others extract raw triples, usefull to make saving or to publish, or to import in another SPARQL endpoint
        # But the CSV dump is more for humans:
        # Basically, CSV dump will have a single CSV for each class from the model.
        # And each Class CSV will have as columns, property names that are in the card, and as cells, the values of the right triples (as URI)

        # Also, add 2 additional CSV which basically adds the model to the dump: one for classes, and one for properties (which needs to be flatten)
        to_return = {
            "model-classes": pd.DataFrame(
                data=[cls.to_dict() for cls in self.model.classes]
            ),
            "model-properties": pd.DataFrame(
                data=[
                    {
                        **(prop.card_of.to_dict("card_of_") if prop.card_of else {}),
                        **(prop.domain.to_dict("domain_") if prop.domain else {}),
                        "property_uri": prop.uri,
                        "property_label": prop.label,
                        "property_comment": prop.comment,
                        **(prop.range.to_dict() if prop.range else {}),
                        "property_order": prop.order,
                        "property_min_count": prop.min_count,
                        "property_max_count": prop.max_count,
                    }
                    for prop in self.model.properties
                ]
            ),
        }

        # Build all the classes DataFrames (only for classes)
        for cls in self.model.classes:
            if cls.class_uri != "rdfs:Datatype":
                to_return[to_snake_case(cls.get_text())] = (
                    self.download_class_instances(cls)
                )

        return to_return

    def download_class_instances(self, cls: Resource) -> pd.DataFrame:
        """
        Download all instances of a given class as a pandas DataFrame.

        Each row represents an instance of the class, with columns for the instance URI,
        its type, and values of all outgoing properties defined in the class's card.

        Args:
            cls (Resource): The class whose instances should be downloaded.

        Returns:
            pd.DataFrame: A DataFrame containing all instances of the class with their
                        outgoing property values.
        """
        # Get the ontology properties of this class (only outgoing)
        properties_outgoing = [
            prop for prop in self.model.properties if prop.card_of.uri == cls.uri
        ]
        properties_outgoing.sort(key=lambda x: x.order or 10**18)

        #  Compute the property name for the query
        def get_property_name(prop: Property) -> str:
            return (
                to_snake_case(prop.label)
                .replace("-", "_")
                .replace("(", "")
                .replace(")", "")
                .replace("'", "_")
            )

        # Prepare the query: make all lines from the query
        properties_outgoing_names = list(
            set(
                [
                    f"(COALESCE(?{get_property_name(prop)}_, '') as ?{get_property_name(prop)})"
                    for prop in properties_outgoing
                ]
            )
        )
        properties_outgoing_names_str = "\n                ".join(
            properties_outgoing_names
        )
        triples_outgoings = list(
            set(
                [
                    f"OPTIONAL {{ ?instance {prepare(prop.uri, self.prefixes.shorts())} ?{get_property_name(prop)}_ . }}"
                    for prop in properties_outgoing
                ]
            )
        )
        triples_outgoings_str = "\n                    ".join(triples_outgoings)

        # Make sure the class URI is correctly formated
        class_uri = prepare(cls.uri, self.prefixes.shorts())

        # Build the query
        query = f"""
            # DataBundle.download_class({cls.label} ({cls.uri}))
            SELECT
                ?uri
                ('{class_uri}' as ?type)
                {properties_outgoing_names_str}
            WHERE {{
                {self.data.sparql_begin}
                    ?uri {self.model.type_property} {class_uri} .
                    {triples_outgoings_str}
                {self.data.sparql_end}
            }}
        """

        # Execute the query
        instances = self.data.sparql.run(query, self.prefixes)

        return pd.DataFrame(data=instances)

    def get_model_as_turtle(self) -> str:
        query = f"""
            CONSTRUCT {{
                ?s ?p ?o
            }}
            WHERE {{
                {self.model.sparql_begin}
                    ?s ?p ?o
                {self.model.sparql_end}
            }}
        """
        response = self.run(query)

        return response

    @staticmethod
    def from_dict(
        obj: dict, prefixes: Prefixes, endpoints: List[Sparql]
    ) -> "DataBundle":
        """
        Create a DataBundle instance from a dictionary.

        Converts a dictionary representation of a DataBundle into a fully initialized
        DataBundle object, using the provided prefixes for URI shortening and expansion.

        Args:
            obj (dict): Dictionary containing the DataBundle attributes.
            endpoint (Endpoint): Endpoint instance associated with the bundle.
            prefixes (Prefixes): Prefixes object used for URI handling.

        Returns:
            DataBundle: An initialized DataBundle instance.
        """

        # Find the right endpoint
        endpoint = next(
            (end for end in endpoints if end.name == obj.get("endpoint_name")), None
        )
        if endpoint is None:
            raise Exception(
                f'Endpoint "{obj.get("endpoint_name")}" not found when creating Data Bundle "{obj.get("name")}"'
            )

        return DataBundle(
            name=obj.get("name"),
            base_uri=obj.get("base_uri"),
            prefixes=prefixes,
            endpoint=endpoint,
            model_framework=obj.get("model_framework"),
            prop_type_uri=obj.get("prop_type_uri"),
            prop_label_uri=obj.get("prop_label_uri"),
            prop_comment_uri=obj.get("prop_comment_uri"),
            graph_data_uri=obj.get("graph_data_uri"),
            graph_model_uri=obj.get("graph_model_uri"),
            graph_metadata_uri=obj.get("graph_metadata_uri"),
        )

    def to_dict(self) -> dict:
        """
        Convert the DataBundle instance into a dictionary.

        This dictionary representation is suitable for serialization (e.g., YAML, JSON)
        or for saving configuration files.

        Returns:
            dict: Dictionary containing all relevant DataBundle attributes.
        """
        return {
            "name": self.name,
            "base_uri": self.base_uri,
            "endpoint_name": self.endpoint.name,
            "model_framework": self.model.framework_name,
            "prop_type_uri": self.model.type_property,
            "prop_label_uri": self.model.label_property,
            "prop_comment_uri": self.model.comment_property,
            "graph_data_uri": self.data.uri,
            "graph_model_uri": self.model.uri,
            "graph_metadata_uri": self.metadata.uri,
        }
