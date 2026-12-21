"""Plan dependency updates outside the writer transaction."""

import json

from dataclasses import dataclass, field

from project_org.indexing.import_resolution import ImportResolver
from project_org.storage import imports
from project_org.storage.repository import StorageError


ROOTS = (".", "src")

RULE = "local-v1:" + json.dumps(ROOTS)


def upgrade(db):
    """Upgrade the import cache from schema 2 to schema 3."""

    if imports.version(db) != 2:
        raise StorageError(
            "Expected schema 2"
        )

    db.execute(
        "ALTER TABLE meta ADD COLUMN resolver TEXT"
    )

    db.execute(
        """
        CREATE TABLE import_resolutions(
            source TEXT NOT NULL,
            ordinal INTEGER NOT NULL,
            part INTEGER NOT NULL,

            specifier TEXT NOT NULL,
            status TEXT NOT NULL,
            target TEXT,
            candidates TEXT NOT NULL,
            reason TEXT NOT NULL,

            PRIMARY KEY(source, ordinal, part),

            FOREIGN KEY(source, ordinal)
                REFERENCES imports(path, ordinal)
                ON DELETE CASCADE,

            FOREIGN KEY(target)
                REFERENCES files(path)
                DEFERRABLE INITIALLY DEFERRED,

            CHECK(
                status IN (
                    'resolved',
                    'unresolved',
                    'ambiguous',
                    'unsupported'
                )
            ),

            CHECK(
                (status='resolved')
                =
                (target IS NOT NULL)
            )
        ) WITHOUT ROWID
        """
    )

    db.execute(
        """
        CREATE INDEX reverse_deps
        ON import_resolutions(target, source)
        """
    )

    db.execute(
        """
        CREATE TABLE import_probes(
            candidate TEXT NOT NULL,

            source TEXT NOT NULL
                REFERENCES files(path)
                ON DELETE CASCADE,

            PRIMARY KEY(candidate, source)
        ) WITHOUT ROWID
        """
    )

    db.execute(
        """
        CREATE INDEX probes_by_source
        ON import_probes(source)
        """
    )

    db.execute("PRAGMA user_version=3")


@dataclass
class Plan:
    """Hold dependency changes until the graph transaction commits."""

    rebuild: bool = False

    sources: set[str] = field(
        default_factory=set
    )

    rows: list[tuple] = field(
        default_factory=list
    )

    probes: set[tuple[str, str]] = field(
        default_factory=set
    )

    def apply(self, db):
        """Apply the planned changes inside an existing transaction."""

        if self.rebuild:
            db.execute(
                """
                UPDATE meta
                SET resolver=?
                WHERE singleton=1
                """,
                (RULE,),
            )

        for source in sorted(self.sources):
            db.execute(
                """
                DELETE FROM import_resolutions
                WHERE source=?
                """,
                (source,),
            )

            db.execute(
                """
                DELETE FROM import_probes
                WHERE source=?
                """,
                (source,),
            )

        db.executemany(
            """
            INSERT INTO import_resolutions
            VALUES(?,?,?,?,?,?,?,?)
            """,
            self.rows,
        )

        db.executemany(
            """
            INSERT INTO import_probes
            VALUES(?,?)
            """,
            sorted(self.probes),
        )


def plan(db, paths, files, removed):
    """Determine which sources require dependency resolution."""

    rebuild = (
        imports.version(db) < 3
        or db.execute(
            """
            SELECT resolver
            FROM meta
            WHERE singleton=1
            """
        ).fetchone()[0] != RULE
    )

    # Prefer freshly parsed import declarations.
    fresh = {
        row[0]: row[-1]
        for row in files
    }

    result = Plan(
        rebuild,
        set(paths) if rebuild else set(fresh),
    )

    if not rebuild:
        # Added and removed paths can change other files' imports.
        changed = set(removed)

        for path in fresh:
            if not db.execute(
                """
                SELECT 1
                FROM files
                WHERE path=?
                """,
                (path,),
            ).fetchone():
                changed.add(path)

        # Find existing importers affected by membership changes.
        for path in changed:
            result.sources.update(
                source
                for (source,) in db.execute(
                    """
                    SELECT source
                    FROM import_probes
                    WHERE candidate=?
                    """,
                    (path,),
                )
                if source in paths
            )

    if not result.sources:
        return result

    resolver = ImportResolver(
        paths,
        python_roots=ROOTS,
    )

    for source in sorted(result.sources):

        facts = (
            fresh[source]
            if source in fresh
            else imports.read_imports(db, source)
        )

        if facts is None:
            raise StorageError(
                f"Missing import facts: {source}"
            )

        for i, declaration in enumerate(facts):

            resolutions = resolver.resolve(
                source,
                declaration,
            )

            for j, item in enumerate(resolutions):

                result.rows.append(
                    (
                        source,
                        i,
                        j,
                        item.specifier,
                        item.status,
                        item.target,
                        json.dumps(item.candidates),
                        item.reason,
                    )
                )

                result.probes.update(
                    (path, source)
                    for path in item.probes
                )

    return result