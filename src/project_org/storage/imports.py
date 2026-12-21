"""Store ordered import declarations in the source cache transaction."""

import json

from dataclasses import asdict

from project_org.indexing.parser import (
    ImportDeclaration,
    ImportName,
)
from project_org.storage.repository import StorageError


def version(db):
    """Read the SQLite schema version."""

    return db.execute(
        "PRAGMA user_version"
    ).fetchone()[0]


def upgrade(db):
    """Run inside the caller's transaction, including on fresh databases."""

    if version(db) != 1:
        raise StorageError(
            "Expected SQLite schema 1"
        )

    # Legacy file caches do not contain complete import facts.
    db.execute("DELETE FROM files")

    db.execute(
        """
        ALTER TABLE files
        ADD COLUMN import_count INTEGER
        NOT NULL DEFAULT 0
        CHECK(import_count >= 0)
        """
    )

    db.execute(
        """
        CREATE TABLE imports(
            path TEXT NOT NULL
                REFERENCES files(path)
                ON DELETE CASCADE,

            ordinal INTEGER NOT NULL
                CHECK(ordinal >= 0),

            module TEXT,

            names TEXT NOT NULL,

            relative_level INTEGER NOT NULL
                CHECK(relative_level >= 0),

            line INTEGER NOT NULL
                CHECK(line > 0),

            scope_key TEXT,

            PRIMARY KEY(path, ordinal)
        ) WITHOUT ROWID
        """
    )

    db.execute("PRAGMA user_version=2")


def replace_files(db, removed, files):
    """Replace import records for changed and removed source files."""

    db.executemany(
        "DELETE FROM files WHERE path=?",
        (
            (path,)
            for path in removed
        ),
    )

    for path, digest, parser, retained, declarations in files:

        db.execute(
            "DELETE FROM imports WHERE path=?",
            (path,),
        )

        db.execute(
            """
            INSERT INTO files(
                path,
                digest,
                parser,
                retained,
                import_count
            )
            VALUES(?,?,?,?,?)

            ON CONFLICT(path) DO UPDATE SET
                digest=excluded.digest,
                parser=excluded.parser,
                retained=excluded.retained,
                import_count=excluded.import_count
            """,
            (
                path,
                digest,
                parser,
                retained,
                len(declarations),
            ),
        )

        db.executemany(
            """
            INSERT INTO imports
            VALUES(?,?,?,?,?,?,?)
            """,
            (
                (
                    path,
                    i,
                    declaration.module,
                    json.dumps(
                        [
                            asdict(name)
                            for name in declaration.names
                        ]
                    ),
                    declaration.relative_level,
                    declaration.line,
                    declaration.scope_key,
                )
                for i, declaration in enumerate(declarations)
            ),
        )


def read_imports(db, path):
    """Return None for missing facts, or a tuple for an indexed file."""

    if version(db) == 1:
        return None

    row = db.execute(
        """
        SELECT import_count
        FROM files
        WHERE path=?
        """,
        (path,),
    ).fetchone()

    if row is None:
        return None

    result = []

    for i, module, names, level, line, scope in db.execute(
        """
        SELECT
            ordinal,
            module,
            names,
            relative_level,
            line,
            scope_key
        FROM imports
        WHERE path=?
        ORDER BY ordinal
        """,
        (path,),
    ):
        if i != len(result):
            raise StorageError(
                f"Invalid import order: {path}"
            )

        try:
            items = tuple(
                ImportName(**name)
                for name in json.loads(names)
            )

        except (ValueError, TypeError) as exc:
            raise StorageError(
                f"Invalid import names: {path}"
            ) from exc

        result.append(
            ImportDeclaration(
                module,
                items,
                level,
                line,
                scope,
            )
        )

    if len(result) != row[0]:
        raise StorageError(
            f"Invalid import count: {path}"
        )

    return tuple(result)