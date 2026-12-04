#!/usr/bin/env bash
# mifal check: create the GitHub release for the tag the issue asked for.
# Prints a JSON result on stdout: {"status": "pass"|"fail", "summary": "...", "details": {...}, "category"?: "environment"}
# The tag is the first version-like token (v1.4.0) in the issue title/body. The top `## [<tag>] - <date>` entry of
# CHANGELOG.md must be for that same tag; that entry (without its heading) is the release notes.
# An existing release for the tag is left alone (pass). The tag is created on the default branch head.

set -u

emit() {
  # the output can be megabytes: never pass it as an argument (python3 would fail with "Argument list too long").
  # Cap it to its last 20000 bytes and hand it over in a file.
  local tmp; tmp="$(mktemp)"
  printf '%s' "$3" | tail -c 20000 > "$tmp"
  python3 - "$1" "$2" "$tmp" "${4:-}" <<'PY'
import json, sys
status, summary, path, category = sys.argv[1:5]
with open(path, "rb") as f:
    output = f.read().decode("utf-8", "replace")
result = {"status": status, "summary": summary, "details": {"output_tail": output[-4000:]}}
if category:
    result["category"] = category
print(json.dumps(result))
PY
  rm -f "$tmp"
}

[ -n "${MIFAL_WORKTREE:-}" ] && cd "$MIFAL_WORKTREE"

if ! command -v gh >/dev/null 2>&1; then
  emit "fail" "The gh CLI is not installed" "" "environment"
  exit 0
fi

# 1. the tag the issue asked for
issue_text=""
if [ -n "${MIFAL_TICKET:-}" ]; then
  if ! issue_text="$(gh issue view "$MIFAL_TICKET" --json title,body --jq '.title + "\n" + .body' 2>&1)"; then
    emit "fail" "Could not read issue #$MIFAL_TICKET: $(printf '%s' "$issue_text" | head -n 1)" "$issue_text" "environment"
    exit 0
  fi
fi
issue_tag="$(printf '%s\n' "$issue_text" | grep -oE 'v?[0-9]+\.[0-9]+\.[0-9]+[A-Za-z0-9._+-]*' | head -n 1 | sed -E 's/[._+-]+$//')"
if [ -z "$issue_tag" ]; then
  emit "fail" "The issue names no release tag (for example v1.4.0)" "" "environment"
  exit 0
fi
if ! printf '%s' "$issue_tag" | grep -qE '^[A-Za-z0-9][A-Za-z0-9._+-]{0,99}$'; then
  emit "fail" "Invalid release tag: $issue_tag" "" "environment"
  exit 0
fi

# 2. the CHANGELOG entry for it
if [ ! -f CHANGELOG.md ]; then
  emit "fail" "CHANGELOG.md does not exist; the release writer must create it" ""
  exit 0
fi

tag="$(sed -n 's/^## \[\([^]]*\)\].*/\1/p' CHANGELOG.md | head -n 1)"
if [ -z "$tag" ]; then
  emit "fail" "No '## [<tag>] - <date>' entry found at the top of CHANGELOG.md" ""
  exit 0
fi
if [ "$tag" != "$issue_tag" ]; then
  emit "fail" "Top CHANGELOG.md entry is for $tag, but the issue asks for $issue_tag" ""
  exit 0
fi

notes="$(mktemp)"
trap 'rm -f "$notes"' EXIT
# the first entry, without its heading: up to the next `## [` heading
awk '/^## \[/ { n++ } n == 1' CHANGELOG.md | sed '1d' > "$notes"

# 3. the release
if gh release view "$tag" >/dev/null 2>&1; then
  emit "pass" "Release $tag already exists" ""
  exit 0
fi

output="$(gh release create "$tag" --title "$tag" --notes-file "$notes" 2>&1)"
code=$?
if [ "$code" -eq 0 ]; then
  url="$(printf '%s\n' "$output" | tail -n 1)"
  emit "pass" "Created release $tag: $url" "$output"
else
  # gh auth, network and permission errors are not something the release writer can fix
  emit "fail" "gh release create failed: $(printf '%s' "$output" | head -n 1)" "$output" "environment"
fi
exit 0
