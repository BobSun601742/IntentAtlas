"""Run from an installed checkout. Timings exclude import and dataset construction."""

import json
import tempfile
import time
import tracemalloc
from pathlib import Path
from uuid import UUID

from project_org.bootstrap import build_repository
from project_org.knowledge.incremental import synchronize
from project_org.model.edge import Edge
from project_org.model.graph import ProjectGraph
from project_org.model.node import Node, Responsibility
from project_org.storage.sqlite import insert_node, insert_edge


def measure(operation):
    tracemalloc.start()
    start = time.perf_counter()
    result = operation()
    ms = (time.perf_counter() - start) * 1000
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return dict(ms=round(ms, 3), python_peak_kib=round(peak / 1024, 1)), result


def run(directory):
    repo = build_repository(directory)
    graph = ProjectGraph()
    root = Node(id=UUID(int=1), name="Root", node_type="project",
                responsibility=Responsibility(purpose="Benchmark"))
    graph.add_node(root)
    repo.create(graph)
    source = directory / "sample.py"
    source.write_text("def example(): return 0")
    synchronize(repo, False)
    previous = 3
    for size in (1000, 10000, 100000):
        with repo.queries() as q:
            base = q.rev
        with repo.transaction(base) as db:
            for index in range(previous + 1, size + 1):
                node = Node(id=UUID(int=index), name=f"Module {index:06d}", node_type="module",
                            responsibility=Responsibility(purpose="test " + "x" * 250))
                insert_node(db, node)
                parent = 1 if index <= 100 or index % 2 == 0 else 4
                insert_edge(db, Edge(source_node_id=UUID(int=parent), target_node_id=node.id,
                                     relation_type="contains"))
                if index % 10 == 0:
                    insert_edge(db, Edge(source_node_id=node.id, target_node_id=root.id,
                                         relation_type="calls"))
        previous = size
        with repo.queries(limit=5) as q:
            browse, result = measure(q.browse)
            assert len(result["children"]["items"]) == 5
            search, hits = measure(lambda: q.search("Module 000101", UUID(int=4)))
            assert hits["total"] == 1
            plan = [r[3] for r in q.db.execute("""EXPLAIN QUERY PLAN SELECT n.name
                FROM edges e INDEXED BY children CROSS JOIN nodes n ON n.id=e.dst
                WHERE e.src=? AND e.rel='contains' ORDER BY e.sort_key,e.dst LIMIT 5""", (str(root.id),))]
        source.write_text(f"def example(): return {size}")
        sync, report = measure(lambda: synchronize(repo, False))
        assert report["parsed_files"] == 1 and report["updated_nodes"] == 2
        print(json.dumps(dict(nodes=size, browse=browse, search=search,
                              search_scope=hits["scope_node_count"], sync=sync, plan=plan)), flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temporary:
        run(Path(temporary))
