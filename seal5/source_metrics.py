# SPDX-License-Identifier: Apache-2.0
"""Reproducible source snapshots and descriptive size metrics (not effort estimates)."""

import hashlib
import json
import re
from pathlib import Path

import yaml


def snapshot_input(inputs_dir, source, kind, role="direct", lookup_paths=(), seen=None):
    """Retain original bytes, including distinct files sharing a basename."""
    source = Path(source).resolve()
    seen = set() if seen is None else seen
    if source in seen:
        return
    seen.add(source)
    inputs_dir = Path(inputs_dir)
    data = source.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    identity = hashlib.sha256(str(source).encode()).hexdigest()[:16]
    relative = Path("sources") / identity / digest / source.name
    target = inputs_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    manifest_path = inputs_dir / "source_manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"schema_version": 1, "sources": []}
    entry = dict(source=str(source), snapshot=str(relative), sha256=digest, kind=kind, role=role)
    existing = next((x for x in manifest["sources"] if x["source"] == str(source) and x["sha256"] == digest), None)
    if existing is None:
        manifest["sources"].append(entry)
    elif role == "direct":
        existing["role"] = role
    temporary = manifest_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(manifest, indent=2) + "\n")
    temporary.replace(manifest_path)
    if kind == "coredsl":
        text = strip_c_comments(data.decode())
        for name in re.findall(r'\bimport\s+"([^"\n]+)"', text):
            candidates = [source.parent / name] + [Path(path) / name for path in lookup_paths]
            imported = next((path for path in candidates if path.is_file()), None)
            if imported is not None:
                snapshot_input(inputs_dir, imported, kind, "imported", lookup_paths, seen)
            else:
                raise FileNotFoundError(f"Cannot snapshot CoreDSL import {name!r} from {source}")


def strip_c_comments(text):
    """Preserve strings and newlines while removing C/TableGen/CoreDSL comments."""
    pattern = r'R"([^\s()\\]{0,16})\(.*?\)\1"|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\\n])\'|//[^\n]*|/\*.*?\*/'
    return re.sub(
        pattern,
        lambda m: re.sub(r"[^\n\r\v\f\x1c-\x1e\x85\u2028\u2029]", " ", m[0]) if m[0].startswith(("//", "/*")) else m[0],
        text,
        flags=re.S,
    )


def code_lines(text, kind):
    """Return one boolean per physical line; YAML block scalars are data."""
    if kind == "yaml":
        active = set()
        for token in yaml.scan(text):
            if isinstance(token, yaml.tokens.ScalarToken):
                end = token.end_mark.line + bool(token.end_mark.column)
                active.update(range(token.start_mark.line, max(token.start_mark.line + 1, end)))
        return [
            bool(line.strip()) and (i in active or not line.lstrip().startswith("#"))
            for i, line in enumerate(text.splitlines())
        ]
    if kind in ("coredsl", ".td", ".cpp", ".h", ".c", ".cc", ".inc"):
        text = strip_c_comments(text)
    else:
        marker = ";" if kind == ".ll" else "#"
        return [bool(line.strip()) and not line.lstrip().startswith(marker) for line in text.splitlines()]
    return [bool(line.strip()) for line in text.splitlines()]


def yaml_values(text):
    """Count scalar value occurrences, excluding keys; expand aliases logically."""
    root = yaml.compose(text)
    active, memo = set(), {}

    def count(node):
        if node is None:
            return 0
        key = id(node)
        if key in active:
            raise ValueError("Recursive YAML aliases have no finite expanded value count")
        if key in memo:
            return memo[key]
        active.add(key)
        if isinstance(node, yaml.ScalarNode):
            result = 1
        elif isinstance(node, yaml.MappingNode):
            result = sum(count(value) for _, value in node.value)
        else:
            result = sum(count(value) for value in node.value)
        active.remove(key)
        memo[key] = result
        return result

    return count(root)


def source_size(text, kind):
    result = dict(
        physical_lines=len(text.splitlines()),
        nonblank_lines=sum(bool(x.strip()) for x in text.splitlines()),
        loc=sum(code_lines(text, kind)),
    )
    if kind == "yaml":
        result["scalar_values"] = yaml_values(text)
    return result
