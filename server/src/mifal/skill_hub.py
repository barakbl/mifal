"""skills-hub.ai as a skill source (docs/skills.md, "skills-hub.ai source").

The hub has a public JSON API (no auth). Only the server calls it. A hub skill has no GitHub path or sha, so it is
pinned by `<version>:<contentDigest>` of its install bundle.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from . import skills as sk
from .schemas import SkillHubResult, SkillHubSearchResponse

HUB_BASE = "https://api.skills-hub.ai/api/v1"
TIMEOUT_S = 10
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MIN_QUERY = 2
SEARCH_LIMIT = 20
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
_UNREACHABLE = "skills-hub.ai could not be reached. Nothing was changed."
_UNEXPECTED = "skills-hub.ai returned an unexpected response. Nothing was changed."


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # a redirect is a failure, not a new host
        return None


def _default_get(url: str) -> bytes:
    """GET `url` (https, fixed host) and return the body, or SkillSourceError."""
    if not url.startswith(HUB_BASE + "/"):
        raise sk.SkillSourceError(_UNEXPECTED)
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "mifal"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=TIMEOUT_S) as resp:
            data = resp.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise sk.SkillSourceError("skills-hub.ai is rate limiting requests. Try again in a minute.") from exc
        if exc.code == 404:
            raise sk.SkillSourceError("skills-hub.ai does not have that skill.") from exc
        raise sk.SkillSourceError(f"skills-hub.ai answered HTTP {exc.code}. Nothing was changed.") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise sk.SkillSourceError(_UNREACHABLE) from exc
    if len(data) > MAX_RESPONSE_BYTES:
        raise sk.SkillLimitError("The skills-hub.ai response is too large")
    return data


#: swapped by tests: `url -> response bytes`
http_get: Callable[[str], bytes] = _default_get


def _fake() -> bool:
    from .runtime.build import FAKE_ENV

    return os.environ.get(FAKE_ENV) == "1"


def _json(url: str) -> dict[str, Any]:
    try:
        data = json.loads(http_get(url))
    except (ValueError, UnicodeDecodeError) as exc:
        raise sk.SkillSourceError(_UNEXPECTED) from exc
    if not isinstance(data, dict):
        raise sk.SkillSourceError(_UNEXPECTED)
    return data


def _s(value: Any, limit: int = 500) -> str:
    return sk._one_line(value, limit) if isinstance(value, (str, int, float)) else ""


_FAKE_SKILLS = {
    "hub-pdf-helper": ("PDF helper", "Fills in and merges PDF files"),
    "hub-code-review": ("Code review", "Reviews code like a careful senior engineer"),
}


def _fake_md(slug: str) -> str:
    name, desc = _FAKE_SKILLS[slug]
    return f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n\n{desc}.\n"


def search(query: str) -> SkillHubSearchResponse:
    """Skills matching `query` (at least 2 characters; a shorter one makes no request). Blocking: call from a thread."""
    q = query.strip()
    if len(q) < MIN_QUERY:
        return SkillHubSearchResponse(results=[], has_more=False)
    if _fake():
        hits = [SkillHubResult(slug=s, name=n, description=d, version="1.0.0", author="fake-hub")
                for s, (n, d) in _FAKE_SKILLS.items() if q.lower() in f"{s} {n} {d}".lower()]
        return SkillHubSearchResponse(results=hits, has_more=False)
    body = _json(f"{HUB_BASE}/skills?{urllib.parse.urlencode({'q': q, 'limit': SEARCH_LIMIT})}")
    items = body.get("data")
    if not isinstance(items, list):
        raise sk.SkillSourceError(_UNEXPECTED)
    results: list[SkillHubResult] = []
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("slug"), str) or not _SLUG_RE.match(it["slug"]):
            continue
        author = it.get("author") if isinstance(it.get("author"), dict) else {}
        ext = it.get("externalSource") if isinstance(it.get("externalSource"), dict) else {}
        installs = it.get("installCount")
        results.append(SkillHubResult(
            slug=it["slug"], name=_s(it.get("name"), 100) or it["slug"], description=_s(it.get("description")),
            version=_s(it.get("latestVersion"), 40), author=_s(author.get("username"), 100),
            source_name=_s(ext.get("name"), 100), installs=installs if isinstance(installs, int) and installs >= 0 else 0))
    return SkillHubSearchResponse(results=results, has_more=body.get("hasMore") is True)


def fetch(slug: str) -> sk.FetchedSkill:
    """The latest install bundle of one hub skill as a FetchedSkill. Blocking: call from a thread."""
    if not isinstance(slug, str) or not _SLUG_RE.match(slug):
        raise sk.SkillSourceError(f"{slug!r} is not a skills-hub.ai skill name")
    if _fake():
        if slug not in _FAKE_SKILLS:
            raise sk.SkillSourceError("skills-hub.ai does not have that skill.")
        text = _fake_md(slug)
        name, desc = sk.skill_meta(text, slug)
        files = {"SKILL.md": text.encode()}
        return sk.FetchedSkill(key=slug, name=name, description=desc, source_kind="hub", source={"slug": slug},
                               pin=f"1.0.0:{sk.content_hash(files)}", files=files)
    body = _json(f"{HUB_BASE}/skills/{urllib.parse.quote(slug, safe='')}/install-bundle")
    version, digest, entries = body.get("version"), body.get("contentDigest"), body.get("files")
    if not isinstance(version, str) or not version or not isinstance(entries, list) or not entries:
        raise sk.SkillSourceError(_UNEXPECTED)
    files: dict[str, bytes] = {}
    total = 0
    for e in entries:
        if not isinstance(e, dict) or not isinstance(e.get("path"), str) or not isinstance(e.get("contents"), str):
            raise sk.SkillSourceError(_UNEXPECTED)
        rel = sk.safe_relpath(e["path"])
        data = e["contents"].encode("utf-8")
        want = e.get("sha256")
        if isinstance(want, str) and want and hashlib.sha256(data).hexdigest() != want.lower():
            raise sk.SkillSourceError(f"{rel!r} does not match its checksum from skills-hub.ai")
        if rel in files:
            raise sk.SkillSourceError(_UNEXPECTED)
        files[rel] = data
        total += len(data)
        sk.check_limits(len(files), total)
    if "SKILL.md" not in files:
        raise sk.SkillSourceError(f"{slug!r} has no SKILL.md")
    name, desc = sk.skill_meta(files["SKILL.md"].decode("utf-8", errors="replace"), slug)
    pin = f"{version}:{digest}" if isinstance(digest, str) and digest else f"{version}:{sk.content_hash(files)}"
    return sk.FetchedSkill(key=slug, name=name, description=desc, source_kind="hub", source={"slug": slug}, pin=pin, files=files)
