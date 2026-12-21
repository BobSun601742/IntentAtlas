"""Build bounded node summaries and explicit pages for query responses."""

from project_org.model.node import Node


def text_summary(value: str, maximum: int = 240) -> dict:
    return {
        "text": value[:maximum],
        "truncated": len(value) > maximum,
    }


def node_summary(node: Node) -> dict:
    source = None
    if node.source is not None:
        source = {
            "path": text_summary(node.source.relative_path),
            "qualified_name": (
                text_summary(node.source.qualified_name)
                if node.source.qualified_name is not None else None
            ),
            "start_line": node.source.start_line,
            "end_line": node.source.end_line,
        }

    return {
        "id": str(node.id),
        "name": text_summary(node.name),
        "node_type": node.node_type.value,
        "purpose": text_summary(node.responsibility.purpose),
        "responsibility_status": node.responsibility.status.value,
        "interface_status": node.interface_status.value,
        "source": source,
        "details_available": [
            "operations",
            "contract",
            "non_responsibilities",
        ],
    }


def page(items: list, limit: int = 20, offset: int = 0) -> dict:
    """Paginate a stable ordered list; offsets assume an unchanged graph."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a nonnegative integer.")

    selected = items[offset:offset + limit]
    next_offset = offset + len(selected)
    has_more = next_offset < len(items)

    return {
        "items": selected,
        "total": len(items),
        "limit": limit,
        "offset": offset,
        "has_more": has_more,
        "next_offset": next_offset if has_more else None,
    }


def bounded_detail(value):
    """Bound nested diagnostics and mark every shortened string or sequence."""
    if isinstance(value, str):
        return text_summary(value)
    if isinstance(value, list):
        return {
            "items": [bounded_detail(item) for item in value[:5]],
            "total": len(value),
            "omitted": max(0, len(value) - 5),
        }
    if isinstance(value, dict):
        return {
            key: bounded_detail(item)
            for key, item in value.items()
        }
    return value