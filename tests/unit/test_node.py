"""Test node contracts, validation boundaries, and identity round trips."""

import unittest

from pydantic import ValidationError

from project_org.model.node import (
    Contract, FactSet, KnowledgeStatus, Node, NodeType,
    Operation, Responsibility, ValueSpec,
)


def make_node(**changes: object) -> Node:
    data = {
        "name": "Goal validation",
        "node_type": NodeType.CAPABILITY,
        "responsibility": Responsibility(purpose="Validate navigation goals."),
    }
    data.update(changes)
    return Node.model_validate(data)


class NodeTests(unittest.TestCase):
    def test_capability_needs_no_source_location(self):
        node = make_node()
        self.assertEqual(node.node_type, NodeType.CAPABILITY)
        self.assertEqual(node.interface_status, KnowledgeStatus.UNKNOWN)

    def test_operations_own_their_parameters(self):
        node = make_node(
            interface_status=KnowledgeStatus.PROPOSED,
            operations=(
                Operation(name="plan", inputs=(ValueSpec(
                    name="goal", declared_type="Pose2D",
                    meaning="The original destination requested by the user.",
                ),)),
                Operation(name="replan", inputs=(ValueSpec(
                    name="current_pose", declared_type="Pose2D",
                    meaning="The robot's current position and orientation.",
                ),)),
            ),
        )
        self.assertEqual(node.operations[0].inputs[0].name, "goal")
        self.assertEqual(node.operations[1].inputs[0].name, "current_pose")
        self.assertNotEqual(
            node.operations[0].inputs[0].meaning,
            node.operations[1].inputs[0].meaning,
        )

    def test_unknown_is_not_confirmed_empty(self):
        unknown = Contract().side_effects
        empty = FactSet(status=KnowledgeStatus.CONFIRMED)
        self.assertEqual(unknown.items, empty.items)
        self.assertNotEqual(unknown.status, empty.status)

    def test_unknown_cannot_contain_assertions(self):
        with self.assertRaises(ValidationError):
            FactSet(items=("Writes a file.",))

    def test_invalid_identity_fields_are_rejected(self):
        for changes in ({"name": "  "}, {"id": "bad-id"}, {"node_type": "robot"}):
            with self.subTest(changes=changes):
                with self.assertRaises(ValidationError):
                    make_node(**changes)

    def test_missing_required_fields_are_rejected(self):
        with self.assertRaises(ValidationError):
            Node.model_validate({"name": "Incomplete"})

    def test_unknown_fields_are_rejected(self):
        with self.assertRaises(ValidationError):
            make_node(responsiblity="A misspelled field.")

    def test_duplicate_operations_are_rejected(self):
        with self.assertRaises(ValidationError):
            make_node(
                interface_status="proposed",
                operations=(Operation(name="plan"), Operation(name="plan")),
            )

    def test_duplicate_parameter_names_are_rejected(self):
        value = ValueSpec(name="goal", meaning="The requested destination.")
        for field in ("inputs", "outputs"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    Operation.model_validate({"name": "plan", field: (value, value)})

    def test_populated_interface_requires_status(self):
        with self.assertRaises(ValidationError):
            make_node(operations=(Operation(name="plan"),))

    def test_json_round_trip_preserves_identity_and_meaning(self):
        node = make_node(contract=Contract(
            side_effects=FactSet(status="confirmed"),
        ))
        restored = Node.model_validate_json(node.model_dump_json())
        self.assertEqual(restored, node)
        self.assertEqual(restored.id, node.id)

    def test_rename_preserves_identity_when_id_is_retained(self):
        node = make_node()
        data = node.model_dump()
        data["name"] = "Navigation goal validation"
        renamed = Node.model_validate(data)
        self.assertEqual(renamed.id, node.id)
        self.assertNotEqual(renamed.name, node.name)


if __name__ == "__main__":
    unittest.main()