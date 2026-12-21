"""Read one consistent revision using narrow SQL projections."""

from collections import deque
from sqlite3 import Connection, Row

from project_org.query.context import text_summary, page
from project_org.storage.sqlite import FULL, read_node, revision


FIELDS = """n.id, n.kind, substr(n.name,1,241) AS name, substr(n.purpose,1,241) AS purpose,
 n.review,n.interface_status,substr(n.path,1,241) AS path,
 substr(n.qualified,1,241) AS qualified,n.first_line,n.last_line"""


def summary(row: Row) -> dict:
    source = None

    if row["path"] is not None:
        source = dict(
            path=text_summary(row["path"]),
            qualified_name=(
                text_summary(row["qualified"])
                if row["qualified"]
                else None
            ),
            start_line=row["first_line"],
            end_line=row["last_line"],
        )

    return dict(
        id=row["id"],
        name=text_summary(row["name"]),
        node_type=row["kind"],
        purpose=text_summary(row["purpose"]),
        responsibility_status=row["review"],
        interface_status=row["interface_status"],
        source=source,
        details_available=[
            "operations",
            "contract",
            "non_responsibilities",
        ],
    )


def root_id(db: Connection) -> str:
    roots = db.execute(
        """
        SELECT id FROM nodes
        WHERE kind='project'
        AND NOT EXISTS (
            SELECT 1 FROM edges
            WHERE dst=nodes.id
            AND rel='contains'
        )
        LIMIT 2
        """
    ).fetchall()

    if len(roots) != 1:
        raise ValueError(
            "Expected exactly one project root; specify an explicit scope."
        )

    return roots[0][0]


class Queries:

    def __init__(
        self,
        db: Connection,
        limit: int = 20,
        offset: int = 0,
        expected: int | None = None,
    ):
        page([], limit, offset)

        if offset and expected is None:
            raise ValueError(
                "Pass --revision from the first page with --offset"
            )

        self.db = db
        self.limit = limit
        self.offset = offset

        self.rev = revision(db, expected)

    def _page(
        self,
        items: list,
        total: int,
    ) -> dict:
        end = self.offset + len(items)

        return dict(
            items=items,
            total=total,
            offset=self.offset,
            limit=self.limit,
            has_more=end < total,
            next_offset=end if end < total else None,
            revision=self.rev,
        )

    def _get(
        self,
        key: str,
        full: bool = False,
    ) -> dict:
        sql = (
            FULL
            if full
            else "SELECT " + FIELDS + " FROM nodes n"
        )

        row = self.db.execute(
            sql + " WHERE n.id=?",
            (key,),
        ).fetchone()

        if row is None:
            raise ValueError(
                f"Node does not exist: {key}"
            )

        return (
            read_node(row).model_dump(mode="json")
            if full
            else summary(row)
        )

    def _location(self, key: str) -> dict:
        recent = deque(maxlen=8)

        depth = 0
        parent = None

        while True:
            row = self.db.execute(
                """
                SELECT src, substr(name,1,241)
                FROM edges
                JOIN nodes ON nodes.id=src
                WHERE dst=?
                AND rel='contains'
                """,
                (key,),
            ).fetchone()

            if row is None:
                break

            key = row[0]

            parent = parent or key

            depth += 1

            recent.appendleft(
                dict(
                    id=key,
                    name=text_summary(row[1]),
                )
            )

            if len(recent) == 8:
                break

        if depth == 8:
            depth += self.db.execute(
                """
                WITH RECURSIVE up(id) AS (
                    SELECT src
                    FROM edges
                    WHERE dst=?
                    AND rel='contains'

                    UNION

                    SELECT src
                    FROM edges
                    JOIN up ON dst=up.id
                    WHERE rel='contains'
                )
                SELECT count(*) FROM up
                """,
                (key,),
            ).fetchone()[0]

        return dict(
            parent_id=parent,
            ancestors=list(recent),
            omitted_ancestor_count=max(0, depth - 8),
        )

    def _count(self, key: str) -> int:
        return self.db.execute(
            "SELECT children FROM counts WHERE id=?",
            (key,),
        ).fetchone()[0]

    def nodes(
        self,
        all_nodes: bool = False,
    ) -> dict:
        rows = self.db.execute(
            "SELECT "
            + FIELDS
            + """
            FROM nodes n
            ORDER BY sort_key,id
            LIMIT ? OFFSET ?
            """,
            (
                -1 if all_nodes else self.limit,
                0 if all_nodes else self.offset,
            ),
        )

        items = [
            summary(row)
            for row in rows
        ]

        if all_nodes:
            return dict(
                items=items,
                total=len(items),
                has_more=False,
                revision=self.rev,
            )

        return self._page(
            items,
            self.db.execute(
                "SELECT count(*) FROM nodes"
            ).fetchone()[0],
        )

    def browse(
        self,
        node_id=None,
        *,
        full=False,
        edges=False,
    ) -> dict:
        key = (
            str(node_id)
            if node_id
            else root_id(self.db)
        )

        result = dict(
            node=self._get(key, full),
            revision=self.rev,
        )

        if full:
            return result

        incident = " FROM edges WHERE src=? OR dst=?"

        count = self.db.execute(
            "SELECT incident FROM counts WHERE id=?",
            (key,),
        ).fetchone()[0]

        if edges:
            rows = self.db.execute(
                """
                SELECT
                    id,
                    src,
                    dst,
                    rel,
                    status,
                    substr(meaning,1,241)
                """
                + incident
                + " ORDER BY rel,src,dst,id LIMIT ? OFFSET ?",
                (
                    key,
                    key,
                    self.limit,
                    self.offset,
                ),
            )

            items = [
                dict(
                    id=r[0],
                    source_node_id=r[1],
                    target_node_id=r[2],
                    relation_type=r[3],
                    status=r[4],
                    meaning=(
                        text_summary(r[5])
                        if r[5]
                        else None
                    ),
                )
                for r in rows
            ]

            return dict(
                result,
                edges=self._page(items, count),
            )

        rows = self.db.execute(
            "SELECT "
            + FIELDS
            + """
            FROM edges e INDEXED BY children
            CROSS JOIN nodes n ON n.id=e.dst
            WHERE e.src=?
            AND e.rel='contains'
            ORDER BY e.sort_key,e.dst
            LIMIT ? OFFSET ?
            """,
            (
                key,
                self.limit,
                self.offset,
            ),
        )

        items = [
            dict(
                summary(r),
                child_count=self._count(r["id"]),
            )
            for r in rows
        ]

        total = self._count(key)

        return dict(
            result,
            **self._location(key),
            child_count=total,
            edge_count=count,
            children=self._page(items, total),
        )

    def search(
        self,
        query: str,
        within=None,
        kind=None,
    ) -> dict:
        query = query.strip()

        if not query or len(query) > 256:
            raise ValueError(
                "Search text must contain 1 to 256 characters."
            )

        key = (
            str(within)
            if within
            else root_id(self.db)
        )

        scope = self._get(key)

        cte = """
        WITH RECURSIVE scope(id) AS (
            SELECT :key

            UNION ALL

            SELECT dst
            FROM scope s
            JOIN edges e
            ON e.src=s.id
            WHERE e.rel='contains'
        )
        """

        fields = dict(
            name="sort_key",
            purpose="fold(n.purpose)",
            source_path="fold(coalesce(n.path,''))",
            qualified_name="fold(coalesce(n.qualified,''))",
        )

        flags = [
            f"instr({expr},:needle)>0"
            for expr in fields.values()
        ]

        source = (
            """
            FROM scope s
            CROSS JOIN nodes n ON n.id=s.id
            WHERE (:kind IS NULL OR n.kind=:kind)
            AND (
            """
            + " OR ".join(flags)
            + ")"
        )

        args = dict(
            key=key,
            needle=query.casefold(),
            kind=kind,
            limit=self.limit,
            offset=self.offset,
        )

        size, total = self.db.execute(
            cte
            + "SELECT (SELECT count(*) FROM scope),count(*)"
            + source,
            args,
        ).fetchone()

        sql = (
            cte
            + "SELECT "
            + FIELDS
            + ","
            + ",".join(flags)
            + source
        )

        rows = self.db.execute(
            sql
            + " ORDER BY n.sort_key,n.id LIMIT :limit OFFSET :offset",
            args,
        )

        items = []

        for row in rows:
            matched = [
                name
                for name, flag in zip(fields, row[-4:])
                if flag
            ]

            items.append(
                dict(
                    summary(row),
                    matched_fields=matched,
                    **self._location(row["id"]),
                    child_count=self._count(row["id"]),
                )
            )

        return dict(
            self._page(items, total),
            query=text_summary(query),
            scope=scope,
            match_mode="case_insensitive_literal_substring",
            scope_includes_self=True,
            scope_node_count=size,
            node_type_filter=kind,
        )