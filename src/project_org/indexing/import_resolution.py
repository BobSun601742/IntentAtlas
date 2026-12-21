"""Resolve static imports against an in-memory project snapshot."""

from dataclasses import dataclass
from pathlib import PurePosixPath as Path, PureWindowsPath
from typing import Iterable, Literal

from .parser import ImportDeclaration

WEB = (".js", ".jsx", ".ts", ".tsx")
Status = Literal["resolved", "ambiguous", "unresolved", "unsupported"]


@dataclass(frozen=True)
class Resolution:
    source: str
    declaration: ImportDeclaration
    specifier: str
    status: Status
    candidates: tuple[str, ...]
    reason: str
    probes: tuple[str, ...] = ()

    @property
    def target(self) -> str | None:
        return self.candidates[0] if self.status == "resolved" else None


def _path(value: str) -> Path:
    p = Path(value)
    if not value or "\\" in value or PureWindowsPath(value).anchor or ".." in p.parts:
        raise ValueError(f"Expected a project-relative POSIX path: {value!r}")
    return p


class ImportResolver:
    def __init__(self, files: Iterable[str], *, python_roots: Iterable[str] = (".",)):
        self.files = frozenset(_path(f).as_posix() for f in files)
        self.roots = frozenset(_path(r) for r in python_roots)

    def resolve(self, source_path: str, declaration: ImportDeclaration) -> tuple[Resolution, ...]:
        src = _path(source_path)
        source = src.as_posix()
        if source not in self.files:
            raise ValueError(f"Source outside snapshot: {source}")
        d = declaration
        module = d.module or ""

        def reject(spec, reason):
            return Resolution(source, d, spec, "unsupported", (), reason)

        def match(spec, paths, rule):
            probes = tuple(
                sorted(set(paths))
            )

            hits = tuple(
                path
                for path in probes
                if path in self.files
            )

            status = (
                "unresolved"
                if not hits
                else "resolved"
                if len(hits) == 1
                else "ambiguous"
            )

            return Resolution(
                source,
                d,
                spec,
                status,
                hits,
                rule,
                probes,
            )

        if src.suffix.lower() in WEB:
            if not module.startswith(("./", "../")) or any(c in module for c in "?#%\\"):
                return (reject(module, "unsupported_web_specifier"),)
            parts = list(src.parent.parts)
            for part in module.split("/"):
                if part == "..":
                    if not parts:
                        return (reject(module, "outside_project"),)
                    parts.pop()
                elif part not in ("", "."):
                    parts.append(part)
            base = "/".join(parts)
            index = ["/".join(parts + ["index" + ext]) for ext in WEB]
            if module.split("/")[-1] in ("", ".", ".."):
                return (match(module, index, "directory_index"),)
            if Path(base).suffix:
                if Path(base).suffix.lower() not in WEB:
                    return (reject(module, "unsupported_extension"),)
                return (match(module, [base], "explicit_extension"),)
            paths = [base + ext for ext in WEB] + index
            return (match(module, paths, "extension_or_index"),)

        if src.suffix.lower() != ".py" or d.relative_level < 0:
            return (reject(module, "unsupported_source"),)

        level = d.relative_level
        bases = self.roots
        rule = "python_absolute"
        if level:
            owners = [r for r in self.roots if src.is_relative_to(r)]
            if not owners:
                return (reject("." * level + module, "outside_python_roots"),)
            root = max(owners, key=lambda r: len(r.parts))
            if level > len(src.parent.relative_to(root).parts):
                return (reject("." * level + module, "above_package"),)
            bases = (src.parents[level - 1],)
            rule = "python_relative"

        # Resolve the module in "from m import x", not the exported symbol x.
        names = [module] if module else [item.name for item in d.names]
        results = []
        for name in names:
            spec = "." * level + name
            if not all(part.isidentifier() for part in name.split(".")):
                results.append(reject(spec, "unsupported_python_name"))
                continue
            paths = []
            for base in bases:
                stem = base.joinpath(*name.split("."))
                paths.extend([str(stem) + ".py", str(stem / "__init__.py")])
            results.append(match(spec, paths, rule))
        return tuple(results)
