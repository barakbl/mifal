"""YAML load/dump on libyaml's C loader and dumper when PyYAML was built with them, the pure-Python ones otherwise.

Same types and the same dump output (key order, style) either way; only the speed differs. Parse errors are
`yaml.YAMLError` subclasses with both loaders (their mark lines are worded a little differently).
"""

from __future__ import annotations

from typing import Any

import yaml

YAMLError = yaml.YAMLError

Loader: Any = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
Dumper: Any = getattr(yaml, "CSafeDumper", yaml.SafeDumper)


def load(stream: Any) -> Any:
    return yaml.load(stream, Loader=Loader)


def dump(data: Any, **kw: Any) -> str:
    """Like `yaml.safe_dump`: keys keep their insertion order unless `sort_keys=True` is passed."""
    kw.setdefault("sort_keys", False)
    return yaml.dump(data, Dumper=Dumper, **kw)


def load_lines(text: str) -> tuple[Any, dict[int, int]]:
    """Like `load`, and the line (1-based) of every mapping and list in the file, by `id(object)` of the loaded value.
    A node that is met twice (an alias) is visited once, so a recursive alias can't loop."""
    node = yaml.compose(text, Loader=yaml.SafeLoader)
    if node is None:
        return None, {}
    data = yaml.load(text, Loader=Loader)
    lines: dict[int, int] = {}

    def walk(n: Any, value: Any, seen: set[int]) -> None:
        if id(n) in seen:
            return
        seen.add(id(n))
        lines[id(value)] = n.start_mark.line + 1
        if isinstance(n, yaml.MappingNode) and isinstance(value, dict):
            for k, v in n.value:
                key = next((kk for kk in value if isinstance(k, yaml.ScalarNode) and str(kk) == str(k.value)), None)
                if key is not None:
                    lines[id(key)] = k.start_mark.line + 1
                    walk(v, value[key], seen)
        elif isinstance(n, yaml.SequenceNode) and isinstance(value, list):
            for item_node, item in zip(n.value, value):
                walk(item_node, item, seen)

    walk(node, data, set())
    return data, lines
