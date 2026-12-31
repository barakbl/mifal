"""Smoke models: the `api.yaml` check format and the result model (docs/smoke.md)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Auth = Literal["none", "api_token", "session"]
Status = Literal["pass", "fail", "error", "timeout", "skipped"]
Kind = Literal["api", "flow", "ticket"]
PassName = Literal["base", "feature", "single"]


class SmokeCheck(BaseModel):
    """One entry of `smoke/api.yaml`."""

    name: str = ""
    method: str = "GET"
    path: str
    status: int = 200
    json_keys: list[str] = Field(default_factory=list)
    json_paths: dict[str, Any] = Field(default_factory=dict)
    max_latency_ms: int | None = None
    auth: Auth = "none"
    body: Any = None

    def label(self) -> str:
        return self.name or f"{self.method.upper()} {self.path}"


class Artifacts(BaseModel):
    """Paths relative to the output folder."""

    screenshot: str | None = None
    trace: str | None = None
    har: str | None = None


class CheckResult(BaseModel):
    kind: Kind
    name: str
    status: Status
    duration_ms: int = 0
    error: str | None = None
    artifacts: Artifacts = Field(default_factory=Artifacts)


class Summary(BaseModel):
    total: int = 0
    passed: int = 0
    failed: int = 0
    skipped: int = 0

    @classmethod
    def of(cls, results: list[CheckResult]) -> Summary:
        passed = sum(1 for r in results if r.status == "pass")
        skipped = sum(1 for r in results if r.status == "skipped")
        return cls(total=len(results), passed=passed, failed=len(results) - passed - skipped, skipped=skipped)


class PassResult(BaseModel):
    name: PassName
    toggle: str | None = None
    toggle_state: str | None = None
    results: list[CheckResult] = Field(default_factory=list)
    summary: Summary = Field(default_factory=Summary)


#: starts an error of a report whose smoke tests did not start (the wall is `on` and cannot start)
NOT_RUN_PREFIX = "The smoke tests did not run: "


class SmokeReport(BaseModel):
    repo: str = ""
    base_url: str = ""
    ticket: str | None = None
    toggle: str | None = None
    passes: list[PassResult] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    summary: Summary = Field(default_factory=Summary)

    @property
    def ok(self) -> bool:
        return not self.errors and self.summary.failed == 0 and self.summary.total > 0

    @property
    def not_run(self) -> bool:
        """The specs never started: the wall refused (#1472). Not a failing service or failing code."""
        return any(e.startswith(NOT_RUN_PREFIX) for e in self.errors)

    def finish(self) -> SmokeReport:
        results = [r for p in self.passes for r in p.results]
        self.summary = Summary.of(results)
        return self
