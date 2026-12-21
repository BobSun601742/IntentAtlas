"""Test edge direction, local constraints, and serialization."""

import unittest
from uuid import uuid4

from pydantic import ValidationError

from project_org.model.edge import Edge, RelationType
from project_org.model.node import ReviewStatus


def make_edge(**changes: object) -> Edge:
    data = {
        "source_node_id": uuid4(),
        "target_node_id": uuid4(),
        "relation_type": RelationType.CALLS,
    }
    data.update(changes)
    return Edge.model_validate(data)


class EdgeTests(unittest.TestCase):
    def test_supported_relations_preserve_direction(self):
        source, target = uuid4(), uuid4()
        for relation in RelationType:
            with self.subTest(relation=relation):
                edge = make_edge(
                    source_node_id=source,
                    target_node_id=target,
                    relation_type=relation,
                )
                self.assertEqual(edge.source_node_id, source)
                self.assertEqual(edge.target_node_id, target)
                self.assertEqual(edge.status, ReviewStatus.PROPOSED)

    def test_self_containment_is_rejected(self):
        node_id = uuid4()
        with self.assertRaises(ValidationError):
            make_edge(
                source_node_id=node_id,
                target_node_id=node_id,
                relation_type="contains",
            )

    def test_recursive_call_is_allowed(self):
        node_id = uuid4()
        edge = make_edge(source_node_id=node_id, target_node_id=node_id)
        self.assertEqual(edge.relation_type, RelationType.CALLS)
        self.assertEqual(edge.source_node_id, edge.target_node_id)

    def test_invalid_uuids_are_rejected(self):
        for field in ("id", "source_node_id", "target_node_id"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    make_edge(**{field: "bad-id"})

    def test_missing_required_fields_are_rejected(self):
        complete = make_edge().model_dump()
        for field in ("source_node_id", "target_node_id", "relation_type"):
            with self.subTest(field=field):
                data = dict(complete)
                del data[field]
                with self.assertRaises(ValidationError):
                    Edge.model_validate(data)

    def test_unsupported_relation_is_rejected(self):
        with self.assertRaises(ValidationError):
            make_edge(relation_type="somehow_related")

    def test_invalid_status_is_rejected(self):
        with self.assertRaises(ValidationError):
            make_edge(status="unknown")

    def test_unknown_fields_are_rejected(self):
        with self.assertRaises(ValidationError):
            make_edge(source_id=uuid4())

    def test_meaning_is_optional_but_not_blank(self):
        self.assertIsNone(make_edge().meaning)
        with self.assertRaises(ValidationError):
            make_edge(meaning="   ")
        self.assertEqual(make_edge(meaning="  Calls the planner.  ").meaning,
                         "Calls the planner.")

    def test_json_round_trip_preserves_all_fields(self):
        edge = make_edge(
            relation_type="tested_by",
            status="confirmed",
            meaning="Checks the goal validation contract.",
        )
        restored = Edge.model_validate_json(edge.model_dump_json())
        self.assertEqual(restored, edge)
        self.assertEqual(restored.id, edge.id)

    def test_fields_cannot_be_reassigned(self):
        edge = make_edge()
        with self.assertRaises(ValidationError):
            edge.target_node_id = uuid4()

    def test_edge_does_not_resolve_endpoints(self):
        # UUID validity does not establish membership in any project graph.
        edge = make_edge()
        self.assertIsNotNone(edge.source_node_id)
        self.assertIsNotNone(edge.target_node_id)


if __name__ == "__main__":
    unittest.main()