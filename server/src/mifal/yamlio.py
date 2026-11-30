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
