#!/usr/bin/env bash
# mifal check: create the GitHub release for the newest CHANGELOG.md entry.
# Prints a JSON result on stdout: {"status": "pass"|"fail", "summary": "...", "details": {...}, "category"?: "environment"}
# Reads the tag from the first `## [<tag>] - <date>` heading and uses that entry as the release notes.
# An existing release for the tag is left alone (pass). The tag is created on the default branch head.

set -u

emit() {
  python3 - "$1" "$2" "$3" "${4:-}" <<'PY'
import json, sys
status, summary, output, category = sys.argv[1:5]
result = {"status": status, "summary": summary, "details": {"output_tail": output[-4000:]}}
if category:
    result["category"] = category
print(json.dumps(result))
PY
}

if [ ! -f CHANGELOG.md ]; then
  emit "fail" "CHANGELOG.md does not exist; the release writer must create it" ""
  exit 0
fi

tag="$(sed -n 's/^## \[\([^]]*\)\].*/\1/p' CHANGELOG.md | head -n 1)"
if [ -z "$tag" ]; then
  emit "fail" "No '## [<tag>] - <date>' entry found at the top of CHANGELOG.md" ""
  exit 0
fi

notes="$(mktemp)"
trap 'rm -f "$notes"' EXIT
# the first entry, without its heading: up to the next `## [` heading
awk '/^## \[/ { n++ } n == 1' CHANGELOG.md | sed '1d' > "$notes"

if ! command -v gh >/dev/null 2>&1; then
  emit "fail" "The gh CLI is not installed" "" "environment"
  exit 0
fi

if gh release view "$tag" >/dev/null 2>&1; then
  emit "pass" "Release $tag already exists" ""
  exit 0
fi

output="$(gh release create "$tag" --title "$tag" --notes-file "$notes" 2>&1)"
code=$?
if [ "$code" -eq 0 ]; then
  emit "pass" "Created release $tag" "$output"
else
  emit "fail" "gh release create failed (exit code $code)" "$output"
fi
exit 0
