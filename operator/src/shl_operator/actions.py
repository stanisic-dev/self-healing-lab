"""The actions runbooks can call. Each one has two halves:

* `intent()` says what it would touch (service, kind, paths) so the guard can judge it
  before anything happens;
* `run()` does it and reports what happened.

Adding an action means adding one class here and listing it in REGISTRY.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass, field
from typing import Any

from .guard import Intent
from .models import Finding, Snapshot
from .platform import Platform, ReleaseStore


@dataclass
class Context:
    platform: Platform
    releases: ReleaseStore
    snapshot: Snapshot
    finding: Finding


@dataclass(frozen=True)
class Result:
    ok: bool
    detail: str
    escalate: bool = False
    data: dict[str, Any] = field(default_factory=dict)


class Action:
    name = ""
    kind = "container"

    def intent(self, ctx: Context, params: dict[str, Any]) -> Intent:
        return Intent(self.name, self.kind, self.service(ctx, params), ctx.finding.key)

    def service(self, ctx: Context, params: dict[str, Any]) -> str:
        return str(params.get("service") or ctx.finding.target)

    def run(self, ctx: Context, params: dict[str, Any]) -> Result:  # pragma: no cover
        raise NotImplementedError


class RestartContainer(Action):
    name = "restart_container"

    def run(self, ctx: Context, params: dict[str, Any]) -> Result:
        svc = self.service(ctx, params)
        c = ctx.snapshot.containers.get(svc)
        if c is not None and c.status in {"exited", "created"}:
            ctx.platform.start(svc)
            return Result(True, f"started {svc} (was {c.status})")
        ctx.platform.restart(svc)
        return Result(True, f"restarted {svc}")


class StartContainer(Action):
    name = "start_container"

    def run(self, ctx: Context, params: dict[str, Any]) -> Result:
        svc = self.service(ctx, params)
        ctx.platform.start(svc)
        return Result(True, f"started {svc}")


class RollbackRelease(Action):
    name = "rollback_release"
    kind = "config"

    def service(self, ctx: Context, params: dict[str, Any]) -> str:
        return str(params.get("service", "api"))

    def run(self, ctx: Context, params: dict[str, Any]) -> Result:
        bad = ctx.releases.current_tag()
        tag = ctx.releases.rollback()
        ctx.platform.restart(self.service(ctx, params))
        return Result(
            True, f"rolled back {bad} -> {tag} and restarted", data={"from": bad, "to": tag}
        )


class ClearTemp(Action):
    name = "clear_temp"
    kind = "scratch"

    def _path(self, params: dict[str, Any]) -> str:
        return str(params.get("path", "/scratch/tmp"))

    def intent(self, ctx: Context, params: dict[str, Any]) -> Intent:
        base = super().intent(ctx, params)
        return Intent(base.action, base.kind, base.service, base.key, (self._path(params),))

    def run(self, ctx: Context, params: dict[str, Any]) -> Result:
        path = self._path(params)
        minutes = int(params.get("older_than_min", 0))
        cmd = ["find", path, "-type", "f", "-mmin", f"+{minutes}", "-delete"]
        if minutes == 0:
            cmd = ["find", path, "-type", "f", "-delete"]
        code, out = ctx.platform.exec(self.service(ctx, params), cmd)
        return Result(code == 0, f"cleared files under {path}" if code == 0 else out.strip()[:200])


class RotateLog(Action):
    name = "rotate_log"
    kind = "scratch"

    def _path(self, params: dict[str, Any]) -> str:
        return str(params.get("path", "/scratch/worker.log"))

    def intent(self, ctx: Context, params: dict[str, Any]) -> Intent:
        base = super().intent(ctx, params)
        return Intent(base.action, base.kind, base.service, base.key, (self._path(params),))

    def run(self, ctx: Context, params: dict[str, Any]) -> Result:
        path = shlex.quote(self._path(params))
        keep = int(params.get("keep_kb", 64)) * 1024
        script = (
            f"tail -c {keep} {path} > {path}.1 2>/dev/null; mv -f {path}.1 {path} || : > {path}"
        )
        code, _out = ctx.platform.exec(self.service(ctx, params), ["sh", "-c", script])
        return Result(code == 0, f"rotated {self._path(params)}, kept last {keep // 1024} KB")


class ScaleWorker(Action):
    name = "scale_worker"
    kind = "scale"

    def run(self, ctx: Context, params: dict[str, Any]) -> Result:
        svc = self.service(ctx, params)
        now = ctx.platform.replicas(svc)
        cap = int(params.get("max", 3))
        if now >= cap:
            return Result(False, f"{svc} already at the cap of {cap} replicas")
        new = ctx.platform.scale(svc, min(cap, now + int(params.get("by", 1))))
        return Result(True, f"scaled {svc} {now} -> {new}", data={"from": now, "to": new})


class TerminateDbBlockers(Action):
    name = "terminate_db_blockers"
    kind = "db_session"

    def run(self, ctx: Context, params: dict[str, Any]) -> Result:
        min_age = float(params.get("min_age_s", 5))
        never = set(params.get("never_apps", ["pg_dump", "migration"]))
        pids = [
            int(b["pid"])
            for b in ctx.snapshot.db_blockers
            if float(b.get("age_s", 0)) >= min_age and b.get("app", "") not in never
        ]
        if not pids:
            return Result(False, "no blocking session old enough to end safely")
        n = ctx.platform.terminate_sessions(pids)
        return Result(n > 0, f"ended {n} blocking session(s): {pids}", data={"pids": pids})


class Flag(Action):
    name = "flag"
    kind = "notify"

    def run(self, ctx: Context, params: dict[str, Any]) -> Result:
        msg = str(params.get("message", "needs a human"))
        hint = params.get("suggest")
        detail = msg + (f" Suggested: `{hint}`" if hint else "")
        return Result(True, detail, escalate=True)


REGISTRY: dict[str, Action] = {
    a.name: a
    for a in (
        RestartContainer(),
        StartContainer(),
        RollbackRelease(),
        ClearTemp(),
        RotateLog(),
        ScaleWorker(),
        TerminateDbBlockers(),
        Flag(),
    )
}
