"""Verify graph invariants, queries, and failed-write atomicity."""

import unittest
from uuid import uuid4

from pydantic import ValidationError

from project_org.model.edge import Edge, RelationType
from project_org.model.graph import Direction, GraphError, ProjectGraph
from project_org.model.node import Node, Responsibility


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.graph = ProjectGraph()

        self.a, self.b, self.c = tuple(
            Node(
                name=name,
                node_type="capability",
                responsibility=Responsibility(
                    purpose=f"Provide capability {name}."
                ),
            )
            for name in ("A", "B", "C")
        )

        for node in (self.a, self.b, self.c):
            self.graph.add_node(node)

    def connect(self, source, target, relation="contains"):
        edge = Edge(
            source_node_id=source.id,
            target_node_id=target.id,
            relation_type=relation,
        )
        self.graph.add_edge(edge)
        return edge

    def assert_rejected_without_changes(self, edge):
        before = (self.graph.list_nodes(), self.graph.list_edges())

        with self.assertRaises(GraphError):
            self.graph.add_edge(edge)

        self.assertEqual(
            before,
            (self.graph.list_nodes(), self.graph.list_edges()),
        )

    def test_empty_graph_and_isolated_roots(self):
        self.assertEqual(ProjectGraph().list_nodes(), ())
        self.assertEqual(self.graph.list_edges(), ())

        for node in (self.a, self.b, self.c):
            self.assertIsNone(self.graph.get_parent(node.id))

    def test_duplicate_node_id_is_rejected(self):
        before = self.graph.list_nodes()

        with self.assertRaises(GraphError):
            self.graph.add_node(self.a)

        self.assertEqual(self.graph.list_nodes(), before)

    def test_parent_and_direct_children(self):
        self.connect(self.a, self.b)
        self.connect(self.b, self.c)

        self.assertEqual(self.graph.get_parent(self.b.id), self.a)
        self.assertEqual(self.graph.list_children(self.a.id), (self.b,))
        self.assertEqual(self.graph.list_children(self.c.id), ())

    def test_missing_endpoints_are_rejected_atomically(self):
        for field in ("source_node_id", "target_node_id"):
            with self.subTest(field=field):
                data = dict(
                    source_node_id=self.a.id,
                    target_node_id=self.b.id,
                    relation_type="calls",
                )
                data[field] = uuid4()

                self.assert_rejected_without_changes(Edge(**data))

    def test_second_containment_parent_is_rejected_atomically(self):
        self.connect(self.a, self.c)

        self.assert_rejected_without_changes(
            Edge(
                source_node_id=self.b.id,
                target_node_id=self.c.id,
                relation_type="contains",
            )
        )

    def test_indirect_containment_cycle_is_rejected_atomically(self):
        self.connect(self.a, self.b)
        self.connect(self.b, self.c)

        self.assert_rejected_without_changes(
            Edge(
                source_node_id=self.c.id,
                target_node_id=self.a.id,
                relation_type="contains",
            )
        )

    def test_call_cycles_and_recursion_are_allowed(self):
        self.connect(self.a, self.b, "calls")
        self.connect(self.b, self.a, "calls")
        recursive = self.connect(self.a, self.a, "calls")

        self.assertEqual(len(self.graph.list_edges()), 3)
        self.assertEqual(self.graph.get_edge(recursive.id), recursive)

    def test_duplicate_edge_id_is_rejected_atomically(self):
        edge = self.connect(self.a, self.b, "calls")
        self.assert_rejected_without_changes(edge)

    def test_duplicate_relationship_is_rejected_atomically(self):
        self.connect(self.a, self.b, "calls")

        self.assert_rejected_without_changes(
            Edge(
                source_node_id=self.a.id,
                target_node_id=self.b.id,
                relation_type="calls",
                status="confirmed",
            )
        )

    def test_different_relations_can_share_endpoints(self):
        self.connect(self.a, self.b, "calls")
        self.connect(self.a, self.b, "depends_on")

        self.assertEqual(len(self.graph.list_edges()), 2)

    def test_edge_filters_respect_direction_and_relation(self):
        outgoing = self.connect(self.a, self.b, "calls")
        incoming = self.connect(self.c, self.a, "calls")
        self.connect(self.a, self.c, "depends_on")

        self.assertEqual(
            self.graph.get_edges(
                self.a.id,
                RelationType.CALLS,
                Direction.OUTGOING,
            ),
            (outgoing,),
        )
        self.assertEqual(
            self.graph.get_edges(
                self.a.id,
                RelationType.CALLS,
                Direction.INCOMING,
            ),
            (incoming,),
        )

    def test_neighbors_are_unique(self):
        self.connect(self.a, self.b, "calls")
        self.connect(self.a, self.b, "depends_on")
        self.connect(self.c, self.a, "calls")

        self.assertEqual(
            self.graph.get_neighbors(self.a.id),
            (self.b, self.c),
        )
        self.assertEqual(
            self.graph.get_neighbors(
                self.a.id,
                direction=Direction.INCOMING,
            ),
            (self.c,),
        )

    def test_self_loop_is_returned_once(self):
        edge = self.connect(self.a, self.a, "calls")

        self.assertEqual(self.graph.get_edges(self.a.id), (edge,))
        self.assertEqual(self.graph.get_neighbors(self.a.id), (self.a,))

    def test_missing_node_queries_raise_errors(self):
        for query in (
            self.graph.get_node,
            self.graph.get_parent,
            self.graph.list_children,
            self.graph.get_edges,
            self.graph.get_neighbors,
        ):
            with self.subTest(query=query.__name__):
                with self.assertRaises(GraphError):
                    query(uuid4())

        with self.assertRaises(GraphError):
            self.graph.get_edge(uuid4())

    def test_query_snapshots_do_not_change_after_insertion(self):
        old_edges = self.graph.list_edges()
        self.connect(self.a, self.b)

        self.assertEqual(old_edges, ())
        self.assertEqual(len(self.graph.list_edges()), 1)

    def test_unvalidated_model_copies_are_rechecked(self):
        invalid_node = self.a.model_copy(
            update={"id": uuid4(), "name": " "}
        )

        with self.assertRaises(ValidationError):
            self.graph.add_node(invalid_node)

        edge = Edge(
            source_node_id=self.a.id,
            target_node_id=self.b.id,
            relation_type="contains",
        )
        invalid_edge = edge.model_copy(
            update={"target_node_id": self.a.id}
        )

        with self.assertRaises(ValidationError):
            self.graph.add_edge(invalid_edge)

        self.assertEqual(len(self.graph.list_nodes()), 3)
        self.assertEqual(self.graph.list_edges(), ())

    def test_invalid_query_filters_are_rejected(self):
        with self.assertRaises(ValueError):
            self.graph.get_edges(self.a.id, direction="sideways")

        with self.assertRaises(ValueError):
            self.graph.get_edges(
                self.a.id,
                relation_type="unknown_relation",
            )

    def test_noncontainment_edges_do_not_assign_parent(self):
        self.connect(self.a, self.c, "implements")
        self.connect(self.b, self.c, "implements")

        self.assertIsNone(self.graph.get_parent(self.c.id))
        self.assertEqual(self.graph.list_children(self.a.id), ())


if __name__ == "__main__":
    unittest.main()