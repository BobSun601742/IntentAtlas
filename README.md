<div align="center">

# IntentAtlas

### Understand the structure. Trace the dependencies. Preserve the intent.

A structured codebase knowledge system for humans and AI agents.

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![SQLite](https://img.shields.io/badge/Storage-SQLite-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Tree-sitter](https://img.shields.io/badge/Parsing-Tree--sitter-16A34A)](https://tree-sitter.github.io/tree-sitter/)
![Status](https://img.shields.io/badge/Status-Early%20Development-orange)
![Local First](https://img.shields.io/badge/Local--First-Yes-0D9488)

[Why IntentAtlas?](#why-intentatlas) ·
[Features](#features) ·
[Quick Start](#quick-start) ·
[Architecture](#architecture) ·
[Roadmap](#roadmap)

</div>

---

**IntentAtlas** transforms source code into a persistent, hierarchical
knowledge graph that developers and AI coding agents can explore one
level at a time.

It provides a structured representation of project components,
source locations, and dependencies, helping users navigate unfamiliar
codebases, locate existing implementations, and understand the potential
impact of code changes.

The long-term goal is to preserve the knowledge behind a software
project, including its architecture, responsibilities, interfaces,
constraints, and original design intent.

> **Development status**
>
> IntentAtlas is currently in early development. Its core indexing,
> hierarchical navigation, SQLite persistence, and static import
> resolution systems are implemented. Advanced semantic analysis,
> interactive visualization, and direct AI agent integrations are
> under development or planned.

## Table of Contents

- [Why IntentAtlas?](#why-intentatlas)
- [Core Philosophy](#core-philosophy)
- [Features](#features)
- [How It Works](#how-it-works)
- [Quick Start](#quick-start)
- [Usage Examples](#usage-examples)
- [Architecture](#architecture)
- [Current Limitations](#current-limitations)
- [Roadmap](#roadmap)
- [Contributing and License](#contributing-and-license)

---

## Why IntentAtlas?

### The growing complexity of software

As a software project grows, understanding its structure becomes
increasingly difficult.

A developer joining an unfamiliar repository may spend hours answering
seemingly simple questions.

- Where is this functionality implemented?
- Which module is responsible for this behavior?
- Does an existing implementation already solve this problem?
- What depends on the component I am about to modify?
- Which tests should I run after making a change?
- Why was this component designed this way?

Source code contains much of the information needed to answer these
questions, but that information is often distributed across hundreds
or thousands of files.

Documentation can help, although it may become outdated as the
implementation evolves.

### The context problem in AI-assisted development

AI coding agents introduce another challenge.

An agent working on a large repository must continuously decide which
files to inspect, which abstractions to trust, and which dependencies
to consider before making a change.

Without persistent project knowledge, an agent may repeatedly:

- Read the same source files across different sessions.
- Reconstruct architectural relationships from scratch.
- Implement functionality that already exists elsewhere.
- Modify a component without understanding its dependents.
- Lose track of earlier design decisions.
- Spend context on implementation details unrelated to the task.

These problems become more significant as repositories grow and
development spans multiple developers, agents, and conversations.

### A shared project knowledge layer

IntentAtlas was created around a simple question.

> What if a codebase could explain its structure, dependencies,
> and design intent before you read a single line of implementation?

Our goal is to introduce a persistent knowledge layer between the
source code and the people or agents working with it.

```mermaid
flowchart TD
    H["Human Developers"]
    A["AI Coding Agents"]
    T["Development Tools"]

    H --> K
    A --> K
    T --> K

    K["IntentAtlas<br/>Project Knowledge Layer"]

    K --> S["Project Structure"]
    K --> I["Interfaces and Contracts"]
    K --> D["Dependencies"]
    K --> P["Design Intent"]

    S --> C["Source Code"]
    I --> C
    D --> C
    P --> C

    classDef actor fill:#334155,stroke:#64748B,color:#FFFFFF
    classDef core fill:#2563EB,stroke:#1D4ED8,color:#FFFFFF,stroke-width:3px
    classDef knowledge fill:#0F766E,stroke:#0D9488,color:#FFFFFF
    classDef source fill:#475569,stroke:#64748B,color:#FFFFFF

    class H,A,T actor
    class K core
    class S,I,D,P knowledge
    class C source
```

*Conceptual architecture. Interface contracts and design intent
management represent the long-term product vision.*

This knowledge layer should remain useful across development sessions,
programming languages, and AI models.

---

## Core Philosophy

### 1. Hierarchical abstraction

A software project is naturally composed of multiple levels of
abstraction.

A project contains subsystems. Subsystems contain directories and
files. Files contain classes and functions. Classes contain methods.

IntentAtlas represents these relationships through a hierarchy of
individually addressable nodes.

Consider a simplified authentication system.

```mermaid
flowchart TD
    P["Project"]

    P --> A["Authentication"]
    P --> B["Data Processing"]
    P --> C["User Interface"]

    A --> D["auth.py"]
    A --> E["session.py"]

    D --> F["AuthService"]
    D --> G["validate_token()"]

    F --> H["login()"]
    F --> I["logout()"]

    B --> J["Collapsed"]
    C --> K["Collapsed"]

    classDef root fill:#2563EB,stroke:#1D4ED8,color:#FFFFFF,stroke-width:3px
    classDef active fill:#0F766E,stroke:#0D9488,color:#FFFFFF
    classDef target fill:#D97706,stroke:#B45309,color:#FFFFFF,stroke-width:3px
    classDef inactive fill:#64748B,stroke:#94A3B8,color:#FFFFFF
    classDef collapsed fill:#475569,stroke:#94A3B8,color:#FFFFFF,stroke-dasharray:5 5

    class P root
    class A,D,F active
    class H target
    class B,C,E,G,I inactive
    class J,K collapsed
```

A developer investigating a login issue can follow the relevant path:

**Project → Authentication → auth.py → AuthService → login()**

Unrelated subsystems can remain collapsed until additional information
is needed.

### 2. Interface-first understanding

A component should be understandable through its externally observable
behavior before its internal implementation is inspected.

This principle draws inspiration from black-box abstraction,
modular software engineering, and interface-driven design.

The long-term IntentAtlas node model is designed around the following
information.

| Property | Purpose |
|---|---|
| Identity | Uniquely identify a component |
| Responsibility | Describe what the component is expected to do |
| Interface | Describe how other components interact with it |
| Inputs | Define the information it receives |
| Outputs | Define the information it produces |
| Dependencies | Identify the components it relies on |
| Constraints | Describe conditions that must remain true |
| Source Location | Locate the underlying implementation |
| Tests | Identify how its behavior can be verified |
| Design Intent | Preserve the reasoning behind its design |

The current implementation establishes the structural foundation for
this model. Complete contract management and automated responsibility
analysis remain future work.

### 3. Progressive disclosure

Project exploration should begin with a small amount of relevant
information.

A typical workflow might involve:

1. Inspecting the project's top-level components.
2. Selecting a relevant subsystem.
3. Exploring its files and public interfaces.
4. Examining dependencies and related components.
5. Reading individual implementations when necessary.
6. Validating the affected behavior.

This approach allows developers and agents to control how much
information they retrieve at each step.

### 4. Separation of facts and intent

Source code can reveal what a program currently implements.

It cannot always explain why a particular implementation was chosen,
which alternatives were rejected, or which architectural constraints
must be preserved.

IntentAtlas distinguishes between two categories of project knowledge.

| Source-derived facts | Design knowledge |
|---|---|
| File paths | Architectural decisions |
| Class and function declarations | Intended responsibilities |
| Function parameters | Behavioral expectations |
| Import declarations | Interface contracts |
| Source locations | Design constraints |
| Resolved local dependencies | Implementation rationale |

Source-derived facts can be refreshed through static analysis.

Design knowledge requires explicit documentation, human review,
or carefully validated assistance.

The distinction is important for preserving intentional architectural
decisions as the underlying implementation changes.

### 5. Persistent project knowledge

Project understanding should survive beyond an individual editor
session, terminal process, or AI conversation.

IntentAtlas stores project knowledge locally in SQLite, allowing
subsequent sessions to reuse previously indexed information and
incrementally update it as the codebase evolves.

---

## Features

### Multi-language source analysis

IntentAtlas uses a parser registry to support multiple programming
languages through a common indexing model.

| Language | Extensions | Parser |
|---|---|---|
| Python | `.py` | Python AST |
| JavaScript | `.js` | Tree-sitter |
| JSX | `.jsx` | Tree-sitter |
| TypeScript | `.ts` | Tree-sitter |
| TSX | `.tsx` | Tree-sitter |

The parsing layer extracts supported declarations, source locations,
parameters, and import information without executing the indexed
source code.

### Hierarchical navigation

- Explore project components one level at a time.
- Inspect individual nodes using stable identifiers.
- Navigate parent-child relationships.
- Search within a selected subtree.
- Filter search results by node type.
- Retrieve paginated results for large collections.

### Incremental indexing

- Detect changed files using content hashes.
- Reuse cached information from unchanged files.
- Reparse modified source files.
- Update affected dependency resolutions.
- Retain previously recorded knowledge when source declarations
  are no longer observed.
- Preview synchronization changes before saving.

### Static import and dependency analysis

- Extract supported import declarations.
- Resolve local Python modules and relative imports.
- Resolve supported JavaScript and TypeScript relative imports.
- Record resolved, unresolved, ambiguous, and unsupported imports.
- Maintain reverse dependency indexes.
- Track candidate paths for incremental dependency invalidation.
- Preserve source-line evidence for import declarations.

Dependency information is currently available through the SQLite
storage layer. Dedicated dependency query commands are planned.

### SQLite-backed persistence

- Persistent, project-local storage.
- Transactional synchronization.
- Schema upgrades with automatic backups during supported upgrades.
- Revision-based concurrency checks.
- Consistent SQLite backups.
- Deterministically ordered graph exports.
- Legacy JSON migration.

### Local-first operation

The core indexing and navigation workflow runs locally.

- No LLM API key required.
- No cloud database required.
- No external AI service required.
- No background server required.
- No execution of indexed application code required for static analysis.

---

## How It Works

IntentAtlas separates source discovery, language-specific parsing,
knowledge synchronization, dependency resolution, and persistent
storage.

```mermaid
flowchart TD
    A["Source Code Repository"]
    B["File Scanner"]
    C{"Reusable Cache?"}

    A --> B --> C

    C -->|No| D["Parser Registry"]
    C -->|Yes| E["Cached Source Facts"]

    D --> F["Python AST"]
    D --> G["Tree-sitter"]

    F --> H["Symbols and Imports"]
    G --> H

    H --> I["Incremental Synchronization"]
    E --> I

    I --> J["Dependency Resolution"]
    J --> K{"Ready to Commit?"}

    K -->|No| X["Preview or Diagnostics"]
    K -->|Yes| L["Transactional Update"]

    L --> M[("SQLite Knowledge Database")]

    M --> N["Browse"]
    M --> O["Search"]
    M --> P["Inspect"]
    M --> Q["Export"]

    classDef source fill:#334155,stroke:#64748B,color:#FFFFFF
    classDef process fill:#2563EB,stroke:#1D4ED8,color:#FFFFFF
    classDef decision fill:#B45309,stroke:#D97706,color:#FFFFFF
    classDef database fill:#0F766E,stroke:#0D9488,color:#FFFFFF,stroke-width:3px
    classDef output fill:#475569,stroke:#64748B,color:#FFFFFF

    class A source
    class B,D,E,F,G,H,I,J,L process
    class C,K decision
    class M database
    class N,O,P,Q,X output
```

### Step 1 — Discover source files

The scanner traverses the project directory and identifies supported
source files.

Common generated directories, virtual environments, dependency
directories, and local IntentAtlas state are excluded from scanning.

### Step 2 — Identify changes

IntentAtlas compares source file information with the existing index.

Unchanged files with compatible cached data can reuse their previous
analysis results.

New or modified files are passed to the appropriate parser.

### Step 3 — Extract source facts

Language-specific parsers convert source code into a shared
representation of supported symbols and import declarations.

The parser registry allows additional languages to be introduced
without redesigning the entire synchronization pipeline.

### Step 4 — Synchronize project knowledge

Extracted declarations are compared with previously stored knowledge.

IntentAtlas updates observed structure and source information while
retaining historical knowledge for declarations that are no longer
observed.

### Step 5 — Resolve dependencies

Import declarations are evaluated against the indexed project files.

The resolver records matching targets, candidate paths, resolution
status, and evidence.

A change in the available file paths can trigger dependency
re-evaluation even when the importing file itself has not changed.

### Step 6 — Commit changes

Validated changes are written through a SQLite transaction.

Revision checks help prevent stale synchronization results from
overwriting newer project state.

A dry run performs the preview without committing the proposed changes.

---

## Quick Start

### Prerequisites

- Python 3.11 or later
- Git
- pip

SQLite is provided through Python's standard `sqlite3` module.

### 1. Clone the repository

```bash
git clone https://github.com/BobSun601742/IntentAtlas.git
cd IntentAtlas
```

### 2. Create a virtual environment

Using a dedicated virtual environment is recommended.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**Linux / macOS**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

**Alternatively, using Conda**

```bash
conda create -n intentatlas python=3.11 -y
conda activate intentatlas
```

Choose one of the environment options above.

### 3. Install IntentAtlas

```bash
python -m pip install -e .
```

Verify the installation:

```bash
python -m project_org.interfaces.cli --help
```

The installation also provides the `intentatlas` command-line entry
point.

```bash
intentatlas --help
```

The examples below use the Python module entry point for consistency.

> The current Python package is named `project_org`, while the
> product and command-line interface are named `IntentAtlas` and
> `intentatlas`, respectively.

### 4. Initialize a project

You can use IntentAtlas to analyze its own repository.

From the repository root, run:

```bash
python -m project_org.interfaces.cli init --name IntentAtlas
```

This creates a project-local knowledge database at:

```text
.intentatlas/graph.sqlite3
```

Initialization is required only once for a new project.

If an IntentAtlas database already exists, continue with
synchronization.

### 5. Preview the index

```bash
python -m project_org.interfaces.cli sync --dry-run
```

Review the proposed changes before saving.

A shortened example of a successful preview:

```json
{
  "dry_run": true,
  "saved": false,
  "blocked": false,
  "status": "preview",
  "candidate_changed": true
}
```

### 6. Index the codebase

```bash
python -m project_org.interfaces.cli sync
```

IntentAtlas will discover supported files, extract source structure,
resolve supported imports, and persist the resulting information.

### 7. Explore the project

```bash
python -m project_org.interfaces.cli browse --limit 10
```

Inspect the root node and its immediate children.

### 8. Search for a component

```bash
python -m project_org.interfaces.cli search PythonParser --type class
```

The result includes matching nodes, source locations, identifiers,
and hierarchical context.

### 9. Validate the stored graph

```bash
python -m project_org.interfaces.cli check
```

Example output from a development snapshot:

```json
{
  "status": "valid",
  "scope": "stored_graph_structure",
  "node_count": 496,
  "edge_count": 495
}
```

Exact counts depend on the repository revision.

You now have a persistent, locally indexed representation of the
project.

### Analyze another repository

Once installed, IntentAtlas can be used from another project directory.

```bash
cd path/to/another-project

python -m project_org.interfaces.cli init --name MyProject
python -m project_org.interfaces.cli sync --dry-run
python -m project_org.interfaces.cli sync
python -m project_org.interfaces.cli browse
```

Alternatively, use the `--project` option to specify an existing
directory explicitly.

```bash
python -m project_org.interfaces.cli browse --project "/path/to/project"
```

---

## Usage Examples

### Example 1 — Exploring an unfamiliar codebase

Suppose you have just joined a project and need to understand how its
source code is organized.

Start by browsing the project root.

```bash
python -m project_org.interfaces.cli browse --limit 10
```

Select a child node from the returned JSON and use its UUID to explore
the next level.

```bash
python -m project_org.interfaces.cli browse <node-uuid>
```

Inspect additional information about a specific component.

```bash
python -m project_org.interfaces.cli show <node-uuid> --full
```

Replace `<node-uuid>` with an actual UUID returned by the CLI.

This workflow allows you to explore a selected part of the codebase
without requesting the entire stored graph.

### Example 2 — Finding an existing implementation

Before implementing a new parser, search the indexed project for
existing parsing components.

```bash
python -m project_org.interfaces.cli search Parser --type class
```

A shortened result for `PythonParser` might contain:

```json
{
  "name": {
    "text": "PythonParser",
    "truncated": false
  },
  "node_type": "class",
  "source": {
    "path": {
      "text": "src/project_org/indexing/python_parser.py",
      "truncated": false
    },
    "qualified_name": {
      "text": "PythonParser",
      "truncated": false
    },
    "start_line": 219,
    "end_line": 383
  }
}
```

Source ranges may change between revisions.

Search can also be restricted to a specific subtree.

```bash
python -m project_org.interfaces.cli search Parser --within <node-uuid>
```

This is useful when multiple subsystems contain similarly named
components.

### Example 3 — Understanding dependencies

Consider the following file from IntentAtlas itself.

```text
src/project_org/indexing/registry.py
```

The parser registry depends on several local modules and is imported
by synchronization components and unit tests.

The following diagram was constructed from actual import resolution
records stored during the indexing of IntentAtlas.

```mermaid
flowchart TD
    A["incremental.py"]
    B["project_sync.py"]
    C["sync.py"]
    D["4 Test Files"]

    A --> R
    B --> R
    C --> R
    D --> R

    R["registry.py"]

    R --> E["parser.py"]
    R --> F["python_parser.py"]
    R --> G["tree_sitter_parser.py"]

    classDef dependent fill:#0F766E,stroke:#0D9488,color:#FFFFFF
    classDef target fill:#2563EB,stroke:#1D4ED8,color:#FFFFFF,stroke-width:3px
    classDef dependency fill:#B45309,stroke:#D97706,color:#FFFFFF

    class A,B,C,D dependent
    class R target
    class E,F,G dependency
```

Each arrow represents a direct static import relationship, pointing
from the importing file to the imported file.

| Relationship | Count |
|---|---:|
| Resolved local dependencies | 3 |
| Direct importing source files | 3 |
| Direct importing test files | 4 |
| Standard library imports without local targets | 4 |

The four directly importing test files are:

- `test_import_resolution.py`
- `test_import_storage.py`
- `test_registry.py`
- `test_tree_sitter_parser.py`

This information provides a starting point for change-impact analysis
and test selection.

Static import relationships do not guarantee runtime execution or
complete behavioral coverage.

### Example 4 — Incremental synchronization

After modifying source files, preview the next synchronization.

```bash
python -m project_org.interfaces.cli sync --dry-run
```

Apply the changes when the preview is satisfactory.

```bash
python -m project_org.interfaces.cli sync
```

A subsequent preview can confirm whether further changes are pending.

```bash
python -m project_org.interfaces.cli sync --dry-run
```

The following results were observed during development while
upgrading IntentAtlas's own knowledge database from schema version
2 to version 3.

| Metric | Upgrade Sync | Subsequent Unchanged Preview |
|---|---:|---:|
| Scanned files | 57 | 57 |
| Parsed files | 6 | 0 |
| Cached files | 51 | 57 |
| Dependency files recomputed | 57 | 0 |
| Resolution rows processed | 326 | 0 |
| Created nodes | 14 | 0 |
| Updated nodes | 44 | 0 |
| Additional changes detected | Yes | No |

The unchanged preview reused all 57 cached files and required no
dependency recomputation.

File discovery and content verification still occur during
synchronization.

These results demonstrate cache behavior for a specific development
snapshot. They are not general performance benchmarks.

### Example 5 — Backing up project knowledge

Create a consistent SQLite backup.

```bash
python -m project_org.interfaces.cli backup snapshot-01.sqlite3
```

Export the stored knowledge graph as JSON.

```bash
python -m project_org.interfaces.cli export knowledge-01.json
```

Both commands require a destination that does not already exist.

SQLite backups preserve the database state. Graph exports provide
a portable representation of graph knowledge and exclude internal
indexing caches.

Store backups and exports in an appropriate location and review their
contents before sharing them publicly.

### CLI reference

| Command | Description |
|---|---|
| `init` | Initialize a project knowledge database |
| `sync` | Synchronize indexed source structure |
| `browse` | Inspect one level of the hierarchy |
| `nodes` | List stored nodes |
| `show` | Inspect an individual node |
| `search` | Find nodes using literal text |
| `check` | Validate the stored graph structure |
| `backup` | Create a consistent SQLite backup |
| `export` | Export stored graph knowledge as JSON |
| `migrate` | Import a supported legacy JSON knowledge graph |

For detailed options, use `--help` with the relevant command.

```bash
python -m project_org.interfaces.cli sync --help
python -m project_org.interfaces.cli search --help
python -m project_org.interfaces.cli browse --help
```

---

## Architecture

IntentAtlas is organized into modules with distinct responsibilities.

### Project structure

```text
IntentAtlas/
├── benchmarks/
│   └── records.py
├── docs/
│   └── benchmark.jsonl
├── src/
│   └── project_org/
│       ├── indexing/
│       ├── interfaces/
│       ├── knowledge/
│       ├── model/
│       ├── query/
│       ├── storage/
│       ├── validation/
│       └── bootstrap.py
├── tests/
│   └── unit/
├── pyproject.toml
└── README.md
```

### Module responsibilities

| Module | Responsibility |
|---|---|
| `indexing/` | File discovery, source parsing, parser registration, and import resolution |
| `interfaces/` | Command-line interface and external integration entry points |
| `knowledge/` | Source synchronization and knowledge updates |
| `model/` | Core node, edge, and graph representations |
| `query/` | Navigation, search, and bounded graph retrieval |
| `storage/` | SQLite persistence, schema management, and dependency storage |
| `validation/` | Validation-related components |
| `bootstrap.py` | Application initialization and repository construction |

### Technology stack

| Technology | Role |
|---|---|
| Python | Core application and CLI |
| Python AST | Python source analysis |
| Tree-sitter | JavaScript, JSX, TypeScript, and TSX parsing |
| Pydantic | Structured data models and validation |
| SQLite | Persistent project knowledge and indexing data |
| unittest | Automated testing |

### Knowledge representation

IntentAtlas combines hierarchical containment with graph-based
relationships.

The containment hierarchy supports progressive navigation.

Additional relationships allow components to reference one another
across hierarchical boundaries.

Each stored node has an identifier that allows it to be addressed
independently of its display name.

Source-derived import resolutions are maintained separately from
general graph relationships. This separation allows dependency
information to be recalculated without treating every inferred
relationship as manually documented design knowledge.

### Incremental dependency invalidation

Consider a source file containing the following import.

```python
from .utilities import normalize
```

If `utilities.py` does not exist, the import may initially have no
resolved local target.

Later, a developer creates `utilities.py` without modifying the
original importing file.

A cache based exclusively on the importing file's content would miss
this change.

IntentAtlas records candidate paths examined during import resolution.
When indexed paths are added or removed, affected importers can be
identified and re-evaluated using their stored import declarations.

This allows dependency information to change independently of the
importing file's source hash.

### Storage and consistency

The current SQLite storage implementation maintains information
including:

- Project metadata and revisions.
- Knowledge nodes and graph relationships.
- Indexed files and parser cache information.
- Import declarations.
- Import resolution records.
- Dependency candidate paths.

Synchronization uses transactional writes and revision checks.

A client can provide an expected revision when applying changes.

```bash
python -m project_org.interfaces.cli sync --revision 3
```

The expected revision must match the current database revision.

For paginated queries, clients can use revision information returned
by the previous page to detect changes between requests.

### Development snapshot

The following statistics were collected by running IntentAtlas on
its own repository during the schema version 3 development milestone.

| Indexed Information | Count |
|---|---:|
| Source files | 57 |
| Knowledge nodes | 496 |
| Stored graph edges | 495 |
| Import declarations | 326 |
| Import resolution records | 326 |
| Resolved local import records | 155 |
| Unresolved import records | 171 |
| Candidate path records | 1,294 |

Import declarations and resolution records are separate concepts.
A declaration containing multiple imports may produce multiple
resolution records.

The stored graph edge count does not include the separately maintained
import resolution records.

---

## Current Limitations

IntentAtlas is under active development.

The following boundaries are important when evaluating its current
capabilities.

### Static analysis

- Source analysis currently supports a limited set of programming
  languages and declaration patterns.
- Dynamic imports and runtime-generated relationships may be missed.
- Complete cross-language semantic analysis is not implemented.
- Static imports do not establish a complete function call graph.
- Complex package exports, module aliases, and custom resolution
  configurations may require additional support.

### Dependency resolution

The current resolver primarily focuses on project-local dependencies.

An `unresolved` import indicates that the resolver could not identify
a matching local target under its current rules.

For example, the following Python imports may appear as unresolved
local dependencies.

```python
import sys
from pathlib import Path
from dataclasses import dataclass
```

These are valid Python standard library imports.

An unresolved record alone is insufficient evidence of a missing
package or broken application.

Dedicated dependency inspection commands and more detailed import
classification are planned.

### Knowledge and design intent

- Automatic business responsibility extraction is not implemented.
- Complete interface and contract authoring workflows are planned.
- Historical declarations may remain in the knowledge graph after
  source removal.
- Renames and moves may require manual review.
- Structural validation does not establish behavioral correctness.

### Performance

Incremental synchronization avoids unnecessary source parsing.

However, directory traversal, file hashing, metadata processing,
and dependency planning still require resources.

The current implementation has not yet been comprehensively evaluated
on very large production repositories.

### Integrations

The primary supported interface is currently the CLI.

Interactive graph visualization, MCP integration, and dedicated
IDE extensions are planned.

---

## Roadmap

The following roadmap describes the intended development direction.
Priorities may change as the project evolves.

### Phase 1 — Foundation

- [x] Hierarchical knowledge model
- [x] Stable node identifiers
- [x] SQLite-backed persistence
- [x] Incremental source indexing
- [x] Hierarchical navigation
- [x] Subtree search
- [x] Transactional updates
- [x] Database backup and graph export
- [x] Multi-language parser registry
- [x] Python, JavaScript, JSX, TypeScript, and TSX parsing

### Phase 2 — Dependency Analysis

- [x] Import declaration extraction
- [x] Persistent import storage
- [x] Static local import resolution
- [x] Reverse dependency indexing
- [x] Incremental dependency invalidation
- [ ] Forward dependency CLI queries
- [ ] Reverse dependency CLI queries
- [ ] Unresolved import inspection
- [ ] Mixed-language integration testing
- [ ] Standard library and external package classification
- [ ] Advanced module resolution
- [ ] Transitive dependency analysis
- [ ] Dependency cycle detection

### Phase 3 — Visualization and Navigation

- [ ] Interactive knowledge tree
- [ ] Expandable component views
- [ ] Dependency graph visualization
- [ ] Source snippet retrieval
- [ ] Source code navigation
- [ ] Change-impact visualization

### Phase 4 — AI and Development Tool Integration

- [ ] Model Context Protocol (MCP) server
- [ ] Agent-oriented knowledge retrieval
- [ ] Context-aware component selection
- [ ] VS Code integration
- [ ] Cross-session project knowledge workflows
- [ ] Model-independent agent interfaces

### Phase 5 — Design Intent and Knowledge Maintenance

- [ ] Responsibility management
- [ ] Interface and behavioral contract management
- [ ] Human-reviewed design knowledge
- [ ] Duplicate functionality detection
- [ ] Architecture drift detection
- [ ] Component-level test associations
- [ ] Design decision tracking
- [ ] Knowledge import and synchronization workflows

### Long-term vision

Imagine an AI coding agent receiving the following request.

> Add support for a new authentication provider without changing
> the existing authentication interface.

With a sufficiently maintained project knowledge graph, the agent
should be able to:

1. Locate the authentication subsystem.
2. Inspect its documented responsibilities and interfaces.
3. Identify existing provider implementations.
4. Examine dependencies and architectural constraints.
5. Determine which components require modification.
6. Retrieve the relevant source code.
7. Identify and execute affected tests.
8. Update project knowledge after the implementation changes.

The long-term ambition of IntentAtlas is to make this workflow
reliable, inspectable, and reusable across development tools.

---

## Contributing and License

### Contributing

IntentAtlas is an early-stage project, and feedback is welcome.

Potential areas for contribution include:

- Additional programming language parsers.
- More accurate dependency resolution.
- Large-repository performance improvements.
- Knowledge graph visualization.
- Documentation and tutorials.
- Automated tests and reproducible bug reports.
- AI agent and development tool integrations.

Before starting a substantial architectural change, consider opening
an issue to discuss its scope and intended behavior.

### Development setup

Clone the repository and install it in editable mode.

```bash
git clone https://github.com/BobSun601742/IntentAtlas.git
cd IntentAtlas

python -m pip install -e .
```

### Running tests

Run the unit test suite:

```bash
python -m unittest discover -s tests/unit -p "test_*.py" -v
```

Run a specific test module during development:

```bash
python -m unittest discover -s tests/unit -p "test_dependencies.py" -v
```

Run the Tree-sitter parser tests:

```bash
python -m unittest discover -s tests/unit -p "test_tree_sitter_parser.py" -v
```

Contributions should include tests covering the behavior they
introduce or modify.

### Benchmarks

A synthetic benchmark is available for evaluating selected storage
and query operations.

```bash
python benchmarks/records.py
```

Recorded benchmark data is available in
[`docs/benchmark.jsonl`](docs/benchmark.jsonl).

Synthetic benchmark results should be interpreted within the scope
of their generated workloads. They do not establish performance
guarantees for arbitrary production repositories.

### Reporting issues

When reporting a bug, please include:

- Operating system.
- Python version.
- Relevant dependency versions.
- Steps to reproduce the problem.
- Expected behavior.
- Actual behavior.
- A minimal source example, when possible.

Please avoid including private source code, credentials, or sensitive
project knowledge in public issue reports.

### License

A license has not yet been selected.

Please contact the repository owner regarding reuse, redistribution,
or contributions requiring explicit licensing terms.

---

## Acknowledgments

IntentAtlas is built with the help of several excellent open-source
projects and technologies.

- [Python](https://www.python.org/)
- [Tree-sitter](https://tree-sitter.github.io/tree-sitter/)
- [Tree-sitter JavaScript](https://github.com/tree-sitter/tree-sitter-javascript)
- [Tree-sitter TypeScript](https://github.com/tree-sitter/tree-sitter-typescript)
- [Pydantic](https://github.com/pydantic/pydantic)
- [SQLite](https://www.sqlite.org/)

---

<div align="center">

**IntentAtlas**

*Understand the structure. Trace the dependencies. Preserve the intent.*

[Back to top](#intentatlas)

</div>