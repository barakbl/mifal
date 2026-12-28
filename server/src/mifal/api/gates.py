"""Which writing routes need the owner (docs/security.md).

Every writing route (anything but GET, HEAD, OPTIONS) is on exactly one of the two lists below. `OWNER` routes pass a
gate: they need a session opened with the owner key. `AGENT` routes may be called by a mifal agent (bookkeeping,
previews, ideas, the Lab's drafts). A route on neither list counts as `OWNER` until it is listed, and
`tests/test_gates.py` fails, so a new route can't be forgotten. Keys are `METHOD path-template`.
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit

from fastapi import Request

from ..owner_key import SIGNATURE_HEADER, OwnerKey
from .deps import ApiError

AGENT: frozenset[str] = frozenset({
    "POST /api/features/seen",
    "POST /api/github/parse",
    "PUT /api/last-repo",
    "POST /api/owner/connect",
    "PUT /api/repos/{repo}/brain/map/positions",
    "POST /api/repos/{repo}/fact-checks",
    "POST /api/repos/{repo}/ideas",
    "PUT /api/repos/{repo}/ideas/{idea_id}/brief",
    "POST /api/repos/{repo}/ideas/{idea_id}/brief/restore/{version}",
    "POST /api/repos/{repo}/ideas/{idea_id}/close",
    "POST /api/repos/{repo}/ideas/{idea_id}/links",
    "POST /api/repos/{repo}/ideas/{idea_id}/notes",
    "POST /api/repos/{repo}/ideas/{idea_id}/reopen",
    "POST /api/repos/{repo}/ideas/{idea_id}/triage/preview",
    "POST /api/repos/{repo}/issues/{number}/design-acceptance/recheck",
    "POST /api/repos/{repo}/issues/{n}/shots/zip",
    "POST /api/repos/{repo}/lab/experiments",
    "PATCH /api/repos/{repo}/lab/experiments/{experiment_id}",
    "POST /api/repos/{repo}/lab/experiments/{experiment_id}/new-version",
    "POST /api/repos/{repo}/lab/experiments/{experiment_id}/submit",
    "POST /api/repos/{repo}/publish",
    "POST /api/repos/{repo}/publish/upload",
    "POST /api/repos/{repo}/publish/zip",
    "POST /api/repos/{repo}/risk-rules/preview",
    "POST /api/repos/{repo}/surprise/cards/{card_id}/reject",
    "POST /api/repos/{repo}/surprise/suggest",
    "POST /api/repos/{repo}/sync",
    "POST /api/skills/import/preview",
    "POST /api/skills/{skill_id}/update/preview",
    "DELETE /api/{rest}",
    "PATCH /api/{rest}",
    "POST /api/{rest}",
    "PUT /api/{rest}",
})

OWNER: frozenset[str] = frozenset({
    "POST /api/add/jobs",
    "POST /api/add/jobs/{job_id}/retry",
    "POST /api/add/review",
    "POST /api/add/review/ignore",
    "POST /api/chat/reload",
    "DELETE /api/features/{name}",
    "PUT /api/features/{name}",
    "POST /api/features/{name}/cleanup-ticket",
    "POST /api/fs/mkdir",
    "POST /api/owner/codes",
    "POST /api/repos",
    "DELETE /api/repos/{repo}",
    "PATCH /api/repos/{repo}",
    "POST /api/repos/{repo}/brain/approve",
    "POST /api/repos/{repo}/brain/auto-merged/remove",
    "POST /api/repos/{repo}/brain/candidates/{id}/drop",
    "POST /api/repos/{repo}/brain/candidates/{id}/keep",
    "POST /api/repos/{repo}/brain/dropped/let-in",
    "POST /api/repos/{repo}/brain/notes/{note_id}/ask",
    "POST /api/repos/{repo}/brain/notes/{note_id}/ask/propose",
    "POST /api/repos/{repo}/brain/notes/{note_id}/filler",
    "POST /api/repos/{repo}/brain/notes/{note_id}/recheck",
    "POST /api/repos/{repo}/brain/reject",
    "POST /api/repos/{repo}/brain/remember",
    "POST /api/repos/{repo}/brain/restore",
    "POST /api/repos/{repo}/brain/update",
    "POST /api/repos/{repo}/challenges/actions",
    "POST /api/repos/{repo}/challenges/actions/{event_id}/undo",
    "POST /api/repos/{repo}/challenges/look",
    "POST /api/repos/{repo}/challenges/regressions/{number}/change",
    "POST /api/repos/{repo}/challenges/regressions/{number}/confirm",
    "POST /api/repos/{repo}/challenges/regressions/{number}/not-regression",
    "POST /api/repos/{repo}/challenges/rulings/{ruling_id}/revoke",
    "POST /api/repos/{repo}/challenges/{challenge_id}/accept",
    "POST /api/repos/{repo}/challenges/{challenge_id}/check",
    "POST /api/repos/{repo}/challenges/{challenge_id}/dismiss",
    "POST /api/repos/{repo}/challenges/{challenge_id}/requests/{request_id}/answer",
    "POST /api/repos/{repo}/challenges/{challenge_id}/second-look",
    "POST /api/repos/{repo}/challenges/{challenge_id}/ticket",
    "POST /api/repos/{repo}/challenges/{challenge_id}/undo",
    "POST /api/repos/{repo}/checks/coverage/dismiss",
    "POST /api/repos/{repo}/checks/updates/accept",
    "POST /api/repos/{repo}/checks/updates/dismiss",
    "POST /api/repos/{repo}/dailies",
    "POST /api/repos/{repo}/dailies/{daily_id}/end",
    "POST /api/repos/{repo}/dailies/{daily_id}/items/{item_id}",
    "POST /api/repos/{repo}/dailies/{daily_id}/join",
    "POST /api/repos/{repo}/dailies/{daily_id}/leave",
    "POST /api/repos/{repo}/dailies/{daily_id}/messages",
    "POST /api/repos/{repo}/dailies/{daily_id}/summary",
    "POST /api/repos/{repo}/deploy/agent",
    "POST /api/repos/{repo}/deploy/chat",
    "POST /api/repos/{repo}/deploy/deploy",
    "POST /api/repos/{repo}/deploy/merged",
    "POST /api/repos/{repo}/deploy/merged/decision",
    "POST /api/repos/{repo}/deploy/mark",
    "POST /api/repos/{repo}/deploy/rollback",
    "POST /api/repos/{repo}/deploy/verify",
    "POST /api/repos/{repo}/design/profile/refresh",
    "POST /api/repos/{repo}/design/profile/screenshots",
    "DELETE /api/repos/{repo}/design/profile/screenshots/{shot}",
    "POST /api/repos/{repo}/design/workflows/{workflow_id}/spec-review",
    "POST /api/repos/{repo}/explore",
    "POST /api/repos/{repo}/explore/cancel",
    "POST /api/repos/{repo}/fact-checks/{check_id}/approve",
    "POST /api/repos/{repo}/fact-checks/{check_id}/deny",
    "POST /api/repos/{repo}/fact-checks/{check_id}/run",
    "POST /api/repos/{repo}/follow-ups/chat",
    "POST /api/repos/{repo}/follow-ups/check-fixed",
    "POST /api/repos/{repo}/follow-ups/close",
    "POST /api/repos/{repo}/follow-ups/link",
    "POST /api/repos/{repo}/follow-ups/ticket",
    "POST /api/repos/{repo}/follow-ups/{follow_up_id}/close",
    "POST /api/repos/{repo}/follow-ups/{follow_up_id}/reopen",
    "POST /api/repos/{repo}/follow-ups/{follow_up_id}/ticket",
    "POST /api/repos/{repo}/grill/finish",
    "POST /api/repos/{repo}/grill/questions",
    "POST /api/repos/{repo}/grill/research",
    "POST /api/repos/{repo}/ideas/ask",
    "DELETE /api/repos/{repo}/ideas/{idea_id}",
    "PATCH /api/repos/{repo}/ideas/{idea_id}",
    "DELETE /api/repos/{repo}/ideas/{idea_id}/chat",
    "POST /api/repos/{repo}/ideas/{idea_id}/chat",
    "POST /api/repos/{repo}/ideas/{idea_id}/chat/proposals/{message_id}/accept",
    "POST /api/repos/{repo}/ideas/{idea_id}/chat/proposals/{message_id}/reject",
    "POST /api/repos/{repo}/ideas/{idea_id}/files",
    "DELETE /api/repos/{repo}/ideas/{idea_id}/files/{file_id}",
    "POST /api/repos/{repo}/ideas/{idea_id}/grill/finish",
    "POST /api/repos/{repo}/ideas/{idea_id}/grill/questions",
    "DELETE /api/repos/{repo}/ideas/{idea_id}/links/{link_id}",
    "POST /api/repos/{repo}/ideas/{idea_id}/review",
    "POST /api/repos/{repo}/ideas/{idea_id}/review/apply",
    "PUT /api/repos/{repo}/ideas/{idea_id}/sketch",
    "POST /api/repos/{repo}/ideas/{idea_id}/sketch/ops",
    "POST /api/repos/{repo}/ideas/{idea_id}/triage",
    "POST /api/repos/{repo}/issues",
    "POST /api/repos/{repo}/issues/batch",
    "POST /api/repos/{repo}/issues/draft/chat",
    "POST /api/repos/{repo}/issues/suggest-board",
    "PATCH /api/repos/{repo}/issues/{number}",
    "PUT /api/repos/{repo}/issues/{number}/autonomy",
    "POST /api/repos/{repo}/issues/{number}/cancel",
    "POST /api/repos/{repo}/issues/{number}/claim",
    "POST /api/repos/{repo}/issues/{number}/close-failed",
    "POST /api/repos/{repo}/issues/{number}/design-acceptance/accept",
    "PUT /api/repos/{repo}/issues/{number}/design/answers",
    "PUT /api/repos/{repo}/issues/{number}/design/brief",
    "POST /api/repos/{repo}/issues/{number}/design/brief/approve",
    "POST /api/repos/{repo}/issues/{number}/design/budget",
    "POST /api/repos/{repo}/issues/{number}/design/directions",
    "POST /api/repos/{repo}/issues/{number}/design/finish",
    "POST /api/repos/{repo}/issues/{number}/design/jobs",
    "POST /api/repos/{repo}/issues/{number}/design/options",
    "POST /api/repos/{repo}/issues/{number}/design/options/rebuild",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/apply",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/assumptions/{assumption_id}/answer",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/build",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/pick",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/restore",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/screens/approve",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/screens/reopen",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/screens/undo-drop",
    "PUT /api/repos/{repo}/issues/{number}/design/options/{option}/shot-overrides",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/shot-overrides/clear",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/versions/{version}/chat",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/versions/{version}/pins",
    "PATCH /api/repos/{repo}/issues/{number}/design/options/{option}/versions/{version}/pins/{pin_id}",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/versions/{version}/pins/{pin_id}/decision",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/versions/{version}/review",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/versions/{version}/review/decisions",
    "POST /api/repos/{repo}/issues/{number}/design/options/{option}/versions/{version}/screenshots",
    "POST /api/repos/{repo}/issues/{number}/design/publish",
    "DELETE /api/repos/{repo}/issues/{number}/design/published/{option}/{version}",
    "POST /api/repos/{repo}/issues/{number}/design/reviews/import",
    "POST /api/repos/{repo}/issues/{number}/design/reviews/imports/{import_id}/changes/{pin_id}/refine",
    "PUT /api/repos/{repo}/issues/{number}/design/settings",
    "POST /api/repos/{repo}/issues/{number}/design/split/check",
    "POST /api/repos/{repo}/issues/{number}/design/split/propose",
    "POST /api/repos/{repo}/issues/{number}/design/split/restated",
    "POST /api/repos/{repo}/issues/{number}/hold/resume",
    "POST /api/repos/{repo}/issues/{number}/mark-ready",
    "PUT /api/repos/{repo}/issues/{number}/model",
    "POST /api/repos/{repo}/issues/{number}/move",
    "POST /api/repos/{repo}/issues/{number}/rerun-reviews",
    "POST /api/repos/{repo}/issues/{number}/retry",
    "POST /api/repos/{repo}/issues/{number}/review/answer",
    "POST /api/repos/{repo}/issues/{number}/review/picks/ask-again",
    "POST /api/repos/{repo}/issues/{number}/review/picks/assistant",
    "POST /api/repos/{repo}/issues/{number}/review/picks/final",
    "POST /api/repos/{repo}/issues/{number}/review/picks/first",
    "POST /api/repos/{repo}/issues/{number}/review/picks/not-in-question",
    "POST /api/repos/{repo}/issues/{number}/review/picks/reveal",
    "POST /api/repos/{repo}/issues/{number}/review/close",
    "POST /api/repos/{repo}/issues/{number}/reviewed",
    "POST /api/repos/{repo}/issues/{number}/send-back",
    "POST /api/repos/{repo}/issues/{number}/stack/cancel-stack",
    "POST /api/repos/{repo}/issues/{number}/stack/rebase",
    "POST /api/repos/{repo}/issues/{number}/stack/retry-blocker",
    "POST /api/repos/{repo}/issues/{number}/stack/unstack",
    "POST /api/repos/{repo}/issues/{number}/step-time",
    "POST /api/repos/{repo}/issues/{number}/web-access",
    "POST /api/repos/{repo}/issues/{n}/shots/publish",
    "POST /api/repos/{repo}/knowledge/claude-md/pr",
    "POST /api/repos/{repo}/lab/experiments/{experiment_id}/check",
    "POST /api/repos/{repo}/lab/experiments/{experiment_id}/approve",
    "POST /api/repos/{repo}/lab/experiments/{experiment_id}/decide",
    "POST /api/repos/{repo}/lab/experiments/{experiment_id}/no-wait",
    "POST /api/repos/{repo}/lab/experiments/{experiment_id}/stop",
    "POST /api/repos/{repo}/lab/ask",
    "POST /api/repos/{repo}/lab/ask/{ask_id}/cancel",
    "POST /api/repos/{repo}/manager/events/{event_id}/undo",
    "PUT /api/repos/{repo}/manager/pause",
    "POST /api/repos/{repo}/manager/problems/{key}/act",
    "POST /api/repos/{repo}/manager/problems/{key}/apply",
    "POST /api/repos/{repo}/manager/problems/{key}/chat",
    "POST /api/repos/{repo}/manager/problems/{key}/demote",
    "POST /api/repos/{repo}/manager/problems/{key}/dismiss",
    "POST /api/repos/{repo}/manager/problems/{key}/promote",
    "POST /api/repos/{repo}/models/move",
    "POST /api/repos/{repo}/net",
    "POST /api/repos/{repo}/net/{issue}/approve",
    "POST /api/repos/{repo}/net/{issue}/close",
    "POST /api/repos/{repo}/net/{issue}/loop/add-check",
    "POST /api/repos/{repo}/net/{issue}/loop/bugs/{ident}/ticket",
    "POST /api/repos/{repo}/net/{issue}/loop/dead-code/{ident}/{action}",
    "POST /api/repos/{repo}/net/{issue}/loop/pause",
    "POST /api/repos/{repo}/net/{issue}/loop/resume",
    "POST /api/repos/{repo}/net/{issue}/loop/tick",
    "PUT /api/repos/{repo}/net/{issue}/settings",
    "POST /api/repos/{repo}/net/{issue}/survey/retry",
    "POST /api/repos/{repo}/prod/dry-run",
    "POST /api/repos/{repo}/prod/restore",
    "POST /api/repos/{repo}/prod/setup/apply",
    "POST /api/repos/{repo}/prod/setup/chat",
    "POST /api/repos/{repo}/prod/smoke/run",
    "POST /api/repos/{repo}/prod/smoke/setup",
    "POST /api/repos/{repo}/prod/toggles-setup",
    "POST /api/repos/{repo}/prod/toggles-setup/check",
    "POST /api/repos/{repo}/prod/toggles-setup/reveal",
    "POST /api/repos/{repo}/publish/report",
    "PUT /api/repos/{repo}/risk-rules",
    "POST /api/repos/{repo}/runs/{ticket}/{seq}/approve-decisions",
    "POST /api/repos/{repo}/runs/{ticket}/{seq}/approve-deploy",
    "POST /api/repos/{repo}/runs/{ticket}/{seq}/cancel",
    "POST /api/repos/{repo}/runs/{ticket}/{seq}/chat",
    "POST /api/repos/{repo}/runs/{ticket}/{seq}/decisions/{decision_id}/change",
    "POST /api/repos/{repo}/runs/{ticket}/{seq}/retro/retry",
    "POST /api/repos/{repo}/runs/{ticket}/{seq}/retry-verify",
    "POST /api/repos/{repo}/runs/{ticket}/{seq}/rollback",
    "POST /api/repos/{repo}/runs/{ticket}/{seq}/sandbox-decision",
    "POST /api/repos/{repo}/runs/{ticket}/{seq}/toggle-off",
    "POST /api/repos/{repo}/runtime/pause",
    "POST /api/repos/{repo}/runtime/resume",
    "PUT /api/repos/{repo}/sandboxes/default",
    "POST /api/repos/{repo}/sandboxes/setup/apply",
    "POST /api/repos/{repo}/sandboxes/setup/chat",
    "POST /api/repos/{repo}/sandboxes/setup/proof",
    "POST /api/repos/{repo}/sandboxes/ssh/access",
    "POST /api/repos/{repo}/sandboxes/ssh/config-block",
    "POST /api/repos/{repo}/sandboxes/ssh/config-block/write",
    "POST /api/repos/{repo}/sandboxes/ssh/prerequisites",
    "DELETE /api/repos/{repo}/sandboxes/{name}",
    "POST /api/repos/{repo}/sandboxes/{name}/test",
    "POST /api/repos/{repo}/scorecards/{ticket}/{seq}",
    "PUT /api/repos/{repo}/settings",
    "POST /api/repos/{repo}/stubs/{stub_id}/resolve",
    "POST /api/repos/{repo}/surprise/cards/{card_id}/take",
    "POST /api/repos/{repo}/tip-compare/dismiss",
    "POST /api/repos/{repo}/tip-postmortems",
    "POST /api/repos/{repo}/tip-postmortems/{pm_id}/rules/{index}",
    "DELETE /api/repos/{repo}/tip-rules/{rule_id}",
    "DELETE /api/repos/{repo}/tip-verdicts/{ticket}/{seq}",
    "PUT /api/repos/{repo}/tip-verdicts/{ticket}/{seq}",
    "POST /api/repos/{repo}/triage/apply",
    "POST /api/repos/{repo}/triage/undo-batch",
    "POST /api/repos/{repo}/triage/{number}",
    "POST /api/repos/{repo}/triage/{number}/close",
    "POST /api/repos/{repo}/triage/{number}/undo",
    "POST /api/repos/{repo}/umbrella/autonomous",
    "POST /api/repos/{repo}/umbrella/{number}/approve",
    "POST /api/repos/{repo}/umbrella/{number}/drop",
    "POST /api/repos/{repo}/umbrella/{number}/fix",
    "POST /api/repos/{repo}/umbrella/{number}/inspector/notes/{note_id}/send",
    "POST /api/repos/{repo}/umbrella/{number}/integration/retry",
    "POST /api/repos/{repo}/umbrella/{number}/limit",
    "POST /api/repos/{repo}/workflows",
    "DELETE /api/repos/{repo}/workflows/{workflow_id}",
    "PATCH /api/repos/{repo}/workflows/{workflow_id}",
    "PUT /api/repos/{repo}/workflows/{workflow_id}/active",
    "PUT /api/repos/{repo}/workflows/{workflow_id}/autonomy",
    "POST /api/repos/{repo}/workflows/{workflow_id}/base-health/override",
    "POST /api/repos/{repo}/workflows/{workflow_id}/base-health/rerun",
    "POST /api/repos/{repo}/workflows/{workflow_id}/chat",
    "DELETE /api/repos/{repo}/workflows/{workflow_id}/draft",
    "PUT /api/repos/{repo}/workflows/{workflow_id}/draft",
    "POST /api/repos/{repo}/workflows/{workflow_id}/merge",
    "PUT /api/repos/{repo}/workflows/{workflow_id}/merge-rules",
    "PUT /api/repos/{repo}/workflows/{workflow_id}/prod-verify",
    "POST /api/repos/{repo}/workflows/{workflow_id}/versions",
    "POST /api/repos/{repo}/workflows/{workflow_id}/versions/{n}/restore",
    "PUT /api/settings",
    "POST /api/skills/import",
    "POST /api/skills/updates/check",
    "DELETE /api/skills/{skill_id}",
    "PATCH /api/skills/{skill_id}",
    "POST /api/skills/{skill_id}/approve",
    "POST /api/skills/{skill_id}/rollback",
    "PUT /api/skills/{skill_id}/rules",
    "POST /api/skills/{skill_id}/update",
    "PUT /api/toggles/{repo}/testers",
    "POST /api/toggles/{repo}/testers/machine",
    "PUT /api/toggles/{repo}/{name}",
    "POST /api/toggles/{repo}/{name}/cleanup-ticket",
    "POST /api/update/apply",
    "POST /api/workflow-types",
    "DELETE /api/workflow-types/{type_id}",
    "PATCH /api/workflow-types/{type_id}",
})

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
TS_SCOPE_KEY = "mifal.via_tailscale"  # set by the outermost middleware when the request came in on mifal's own serve path
TS_LOGIN_HEADER = "tailscale-user-login"
TS_LOGINS_ENV = "MIFAL_TAILSCALE_LOGINS"
TS_IPS_ENV = "MIFAL_TAILSCALE_IPS"  # this computer's own tailnet addresses

RELOAD_AND_CONNECT = "reload this page and connect this browser, or run mifal open"
NEEDED = f"error: only the owner can do this. next: {RELOAD_AND_CONNECT}"
WRONG = f"error: this owner session is not valid any more. next: {RELOAD_AND_CONNECT}"
AGENT_REFUSED = "error: a mifal agent may not do this. next: ask the person to do it"


def route_key(request: Request) -> str:
    """`METHOD /path/{template}` of the route that matched this request."""
    route = request.scope.get("route")
    path = getattr(route, "path_format", None) or getattr(route, "path", None) or request.url.path
    return f"{request.method} {path}"


def needs_owner(key: str) -> bool:
    """A route on the AGENT list is open to agents; every other route (also one on no list) needs the owner."""
    return key not in AGENT


def from_agent(request: Request) -> bool:
    return request.headers.get("x-mifal-agent") == "1"


def _csv(name: str) -> set[str]:
    return {x.strip().lower() for x in os.environ.get(name, "").split(",") if x.strip()}


def _tailscale_proof(request: Request) -> bool:
    """A checked Tailscale login that came through mifal's own `tailscale serve` path and not from this computer."""
    if not request.scope.get(TS_SCOPE_KEY):
        return False
    login = request.headers.get(TS_LOGIN_HEADER, "").strip().lower()
    if not login or login not in _csv(TS_LOGINS_ENV):
        return False
    # Tailscale also serves connections made by this computer itself, with its own tailnet address as the source.
    sources = {x.strip() for x in request.headers.get("x-forwarded-for", "").split(",") if x.strip()}
    return not (sources & _csv(TS_IPS_ENV))


def _origin_matches_host(request: Request) -> bool:
    origin = request.headers.get("origin")
    return bool(origin) and urlsplit(origin).netloc.lower() == request.headers.get("host", "").strip().lower()


async def proof_of(request: Request, owner: OwnerKey) -> tuple[str | None, bool]:
    """(how the caller proved it is the owner, whether a proof was sent but is bad): via is browser, cli, tailscale or None."""
    if not owner.enabled:
        return "off", False
    if _tailscale_proof(request):
        return "tailscale", False
    bad = False
    signature = request.headers.get(SIGNATURE_HEADER)
    if signature:
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        body = await request.body()
        if owner.signature_valid(signature, request.method, target, body):
            return "cli", False
        bad = True
    cookie = request.cookies.get(owner.cookie_name)
    if cookie:
        if owner.cookie_valid(cookie) and (request.method in SAFE_METHODS or _origin_matches_host(request)):
            return "browser", False
        bad = True
    return None, bad


async def owner_gate(request: Request) -> None:
    """App-level dependency: a writing route that needs the owner answers 401 without a session opened with the key."""
    if request.method in SAFE_METHODS:
        return
    key = route_key(request)
    if not needs_owner(key):
        return
    owner: OwnerKey = request.app.state.owner
    if owner.enabled and from_agent(request):  # with the key off the handlers' own, more specific refusals still apply
        raise ApiError(403, AGENT_REFUSED, "agent_refused")
    via, bad = await proof_of(request, owner)
    if via is None:
        raise ApiError(401, WRONG if bad else NEEDED, "owner_key_wrong" if bad else "owner_key_needed")
    request.state.owner_via = via
