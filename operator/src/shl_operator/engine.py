"""The control loop. One call to `tick(snapshot)` per interval; no sleeping, no I/O of its
own except through the platform, the guard and the notifier, so a test can drive it with a
fake clock and a fake world."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .actions import REGISTRY, Context, Result
from .detect import Thresholds, detect
from .guard import Guard
from .incident import Incident
from .models import Finding, Snapshot
from .notify import Notifier
from .platform import Platform, ReleaseStore
from .runbooks import Library, Runbook
from .state import State


@dataclass
class EngineConfig:
    confirm_ticks: int = 2
    # Generic symptoms wait one tick longer so a specific cause (a lock that is only a second
    # old, a release that was just deployed) gets the chance to show up first.
    confirm_ticks_by_code: dict[str, int] = field(default_factory=lambda: {"api_not_ready": 3})
    good_release_after_s: float = 15.0
    id_prefix: str = "INC"


@dataclass
class Engine:
    library: Library
    platform: Platform
    releases: ReleaseStore
    guard: Guard
    notifier: Notifier
    thresholds: Thresholds = field(default_factory=Thresholds)
    config: EngineConfig = field(default_factory=EngineConfig)
    open: dict[str, Incident] = field(default_factory=dict)
    closed: list[Incident] = field(default_factory=list)
    on_close: list[Callable[[Incident], None]] = field(default_factory=list)
    last_findings: list[Finding] = field(default_factory=list)
    _pending: dict[str, tuple[int, float]] = field(default_factory=dict)
    _ready_since: dict[str, float] = field(default_factory=dict)
    # Keys whose incident was escalated or observed: a human owns them now, so the same
    # finding must not open a fresh incident (and a fresh page) every tick. Released once
    # the finding clears.
    held: dict[str, str] = field(default_factory=dict)
    # Keys that were just fixed and are settling (a draining queue is still deep for a while).
    settling: dict[str, float] = field(default_factory=dict)
    _seq: int = 0

    # ------------------------------------------------------------------ public

    def tick(self, snap: Snapshot) -> list[Finding]:
        now = snap.t
        self.guard.volumes = {s: c.volumes for s, c in snap.containers.items()}
        findings = detect(snap, self.thresholds, self.guard.data_services())
        self.last_findings = findings
        present = {f.key: f for f in findings}
        self._track_release(snap)

        for key in list(self._pending):
            if key not in present:
                del self._pending[key]
        for key in list(self.held):
            if key not in present:
                del self.held[key]
        for f in findings:
            n, first = self._pending.get(f.key, (0, now))
            self._pending[f.key] = (n + 1, first)
            need = self.config.confirm_ticks_by_code.get(f.code, self.config.confirm_ticks)
            if (
                n + 1 >= need
                and f.key not in self.open
                and f.key not in self.held
                and self.settling.get(f.key, 0.0) <= now
            ):
                owner = self._owner_for(f)
                if owner is not None:
                    if f.key not in owner.related:
                        owner.related.append(f.key)
                        owner.note(now, "related", f"also seen: {f.code} on {f.target}")
                    continue
                self._open(f, first, now)

        slo_ok = snap.slo_ok(self.thresholds.slo_ms)
        for inc in list(self.open.values()):
            if not slo_ok:
                inc.slo_bad_s += self._dt(inc, now)
                if snap.ready_ms is not None:
                    inc.worst_ms = max(inc.worst_ms or 0.0, round(snap.ready_ms, 1))
            inc.last_tick = now
            self._advance(inc, snap, present, slo_ok)
            if not inc.open:
                del self.open[inc.key]
                if inc.state is not State.RESOLVED and inc.key in present:
                    self.held[inc.key] = inc.id
                rb = self.library.by_name.get(inc.runbook or "")
                if inc.state is State.RESOLVED and rb is not None and rb.settle_s:
                    self.settling[inc.key] = now + rb.settle_s
                self.closed.append(inc)
                for hook in self.on_close:
                    hook(inc)
        return findings

    # ----------------------------------------------------------------- helpers

    @staticmethod
    def _dt(inc: Incident, now: float) -> float:
        return 0.0 if inc.last_tick is None else max(0.0, now - inc.last_tick)

    def _owner_for(self, f: Finding) -> Incident | None:
        """While an incident is changing a service, new symptoms on that service belong to it
        (a restart looks like a crash for a few seconds)."""
        for inc in self.open.values():
            if inc.finding.target == f.target and inc.state in {
                State.MITIGATING,
                State.VERIFYING,
            }:
                return inc
        return None

    def _track_release(self, snap: Snapshot) -> None:
        tag = snap.release_tag
        if not tag or tag in snap.good_releases:
            return
        if snap.slo_ok(self.thresholds.slo_ms):
            since = self._ready_since.setdefault(tag, snap.t)
            if snap.t - since >= self.config.good_release_after_s and self.releases.mark_good(tag):
                self.notifier.send("release_good", None, f"release {tag} passed readiness")
        else:
            self._ready_since.pop(tag, None)

    def _open(self, f: Finding, first: float, now: float) -> None:
        self._seq += 1
        inc = Incident(f"{self.config.id_prefix}-{self._seq:03d}", f, now, first)
        inc.note(first, "detected", f"{f.code} on {f.target}: {f.evidence}")
        self.open[f.key] = inc
        self.notifier.send("detected", inc, f"{inc.id} {f.code} on {f.target}: {f.evidence}")

    def _advance(
        self, inc: Incident, snap: Snapshot, present: dict[str, Finding], slo_ok: bool
    ) -> None:
        now = snap.t
        if inc.state is State.DETECTED:
            if inc.key not in present:
                inc.move(State.RESOLVED, now, "cleared before any action")
                return
            rb = self.library.find(inc.finding.code, inc.finding.target)
            if rb is None:
                inc.move(State.ESCALATED, now, "no runbook matches this finding")
                self.notifier.send("escalated", inc, f"{inc.id}: no runbook, needs a human")
                return
            self._use(inc, rb, now)
            inc.move(State.DIAGNOSED, now, f"diagnosis {inc.finding.code}, runbook {rb.name}")
            return

        rb = self.library.get(inc.runbook or "")
        if inc.state is State.DIAGNOSED:
            inc.attempt = 1
            inc.next_action_at = now + rb.backoff(1)
            inc.move(State.MITIGATING, now, f"attempt 1/{rb.max_attempts} of {rb.name}")
            # fall through: run now if no wait
        if inc.state is State.MITIGATING:
            if now >= inc.next_action_at:
                self._mitigate(inc, rb, snap, present)
            return
        if inc.state is State.VERIFYING:
            self._verify(inc, rb, snap, present, slo_ok)

    def _use(self, inc: Incident, rb: Runbook, now: float) -> None:
        inc.runbook = rb.name
        inc.tried.append(rb.name)
        inc.attempt = 0
        if rb.explain:
            inc.note(now, "diagnosis", rb.explain)

    def _mitigate(
        self, inc: Incident, rb: Runbook, snap: Snapshot, present: dict[str, Finding]
    ) -> None:
        now = snap.t
        ctx = Context(self.platform, self.releases, snap, present.get(inc.key, inc.finding))
        failed: Result | None = None
        for step in rb.steps:
            action = REGISTRY[step.action]
            intent = action.intent(ctx, step.params)
            decision = self.guard.check(intent, now)
            if decision.dry_run:
                inc.note(now, "plan", f"dry-run: would run {step.action} on {intent.service}")
                continue
            if not decision.allowed:
                inc.actions.append({"t": now, "action": step.action, "refused": decision.reason})
                inc.move(State.ESCALATED, now, f"guard refused {step.action}: {decision.reason}")
                self.notifier.send("escalated", inc, f"{inc.id}: {decision.reason}")
                return
            try:
                result = action.run(ctx, step.params)
            except Exception as exc:  # an action must never take the loop down
                result = Result(False, f"{type(exc).__name__}: {exc}")
            self.guard.record(intent, now, {"ok": result.ok, "detail": result.detail})
            inc.actions.append(
                {
                    "t": round(now, 3),
                    "action": step.action,
                    "service": intent.service,
                    "ok": result.ok,
                    "detail": result.detail,
                }
            )
            inc.note(now, "action", result.detail, action=step.action, ok=result.ok)
            if result.escalate:
                inc.move(State.ESCALATED, now, "runbook hands this to a human")
                self.notifier.send("escalated", inc, f"{inc.id}: {result.detail}")
                return
            if not result.ok:
                failed = result
                break
        if self.guard.config.dry_run:
            inc.move(State.OBSERVED, now, "dry-run: plan recorded, nothing changed")
            self.notifier.send("observed", inc, f"{inc.id}: dry-run plan recorded")
            return
        inc.verify_started = now
        inc.stable_since = None
        inc.queue_baseline = snap.queue_depth
        msg = "verifying" if failed is None else f"step failed ({failed.detail}), verifying anyway"
        inc.move(State.VERIFYING, now, msg)

    def _verify(
        self,
        inc: Incident,
        rb: Runbook,
        snap: Snapshot,
        present: dict[str, Finding],
        slo_ok: bool,
    ) -> None:
        now = snap.t
        if rb.verify.condition == "queue_draining":
            base = inc.queue_baseline or 0
            depth = snap.queue_depth
            cond = depth is not None and (
                depth <= self.thresholds.queue_backlog or depth < base * 0.8
            )
        else:
            cond = inc.key not in present
        good = cond and (slo_ok or not rb.verify.slo)
        if good:
            if inc.stable_since is None:
                inc.stable_since = now
            if now - inc.stable_since >= rb.verify.stable_s:
                inc.move(
                    State.RESOLVED,
                    now,
                    f"verified: {rb.verify.condition} and SLO held for {rb.verify.stable_s:.0f}s",
                )
                ttr = inc.time_to_recover_s or 0.0
                self.notifier.send("resolved", inc, f"{inc.id} resolved in {ttr:.0f}s")
            return
        inc.stable_since = None
        assert inc.verify_started is not None
        if now - inc.verify_started < rb.verify.within_s:
            return
        inc.note(now, "verify_failed", f"not healthy {rb.verify.within_s:.0f}s after attempt")
        if inc.attempt < rb.max_attempts:
            inc.attempt += 1
            inc.next_action_at = now + rb.backoff(inc.attempt)
            inc.move(
                State.MITIGATING,
                now,
                f"attempt {inc.attempt}/{rb.max_attempts} in {rb.backoff(inc.attempt):.0f}s",
            )
            return
        nxt = rb.on_failure
        if nxt != "escalate" and nxt not in inc.tried:
            fallback = self.library.get(nxt)
            self._use(inc, fallback, now)
            inc.attempt = 1
            inc.next_action_at = now + fallback.backoff(1)
            inc.move(State.MITIGATING, now, f"{rb.name} exhausted, falling back to {nxt}")
            return
        inc.move(State.ESCALATED, now, f"{rb.name} exhausted after {inc.attempt} attempt(s)")
        self.notifier.send("escalated", inc, f"{inc.id}: runbooks exhausted, needs a human")
