// Replay of a recorded chaos session. No framework: one JSON file, a clock, and DOM updates.
(() => {
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const icon = (id) => `<svg aria-hidden="true"><use href="#i-${id}"/></svg>`;
  const SERVICES = ["api", "worker", "web", "redis", "postgres"];
  const SIGNALS = [
    { key: "ms", label: "Probe latency", unit: (v) => (v == null ? "—" : `${v.toFixed(0)} ms`), thr: 1000, max: 1200 },
    { key: "rss", label: "API memory", unit: (v) => (v == null ? "—" : `${v.toFixed(0)} MB`), thr: 160, max: 260 },
    { key: "disk", label: "Scratch used", unit: (v) => (v == null ? "—" : `${Math.round(v * 100)} %`), thr: 0.85, max: 1 },
    { key: "q", label: "Queue depth", unit: (v) => (v == null ? "—" : `${v}`), thr: 400, max: null },
  ];
  let D, t = 0, playing = false, speed = 8, last = 0, shownPm = null, picked = false;

  const toast = (m) => { const el = $("#toast"); el.textContent = m; el.classList.add("show"); setTimeout(() => el.classList.remove("show"), 2200); };

  // theme
  const setTheme = (th) => {
    document.documentElement.dataset.theme = th;
    $("#theme-icon").innerHTML = `<use href="#i-${th === "dark" ? "sun" : "moon"}"/>`;
    try { localStorage.setItem("shl-theme", th); } catch {}
  };
  $("#theme").addEventListener("click", () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
  try { const saved = localStorage.getItem("shl-theme"); if (saved) setTheme(saved); else if (matchMedia("(prefers-color-scheme: light)").matches) setTheme("light"); } catch {}

  function tickAt(time) {
    let lo = 0, hi = D.ticks.length - 1;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (D.ticks[mid].t <= time) lo = mid; else hi = mid - 1; }
    return D.ticks[lo];
  }

  function kpis() {
    const res = D.incidents.filter((i) => i.state === "resolved");
    const esc_ = D.incidents.filter((i) => i.state === "escalated");
    const ttr = res.map((i) => i.ttr).sort((a, b) => a - b);
    const med = ttr.length ? ttr[Math.floor(ttr.length / 2)] : 0;
    const actions = D.incidents.reduce((n, i) => n + i.actions.length, 0);
    const items = [
      ["bolt", D.faults.filter((f) => f.kind === "fault").length, "faults injected"],
      ["check", res.length, "verified recoveries"],
      ["user", esc_.length, "handed to a human"],
      ["clock", `${med.toFixed(0)} s`, "median time to recover"],
      ["wrench", actions, "operator actions"],
    ];
    $("#kpis").innerHTML = items.map(([ic, v, l]) => `<div class="kpi"><div class="ic">${icon(ic)}</div><div><b>${v}</b><span>${l}</span></div></div>`).join("");
  }

  function lane() {
    const W = D.duration;
    const pct = (x) => `${(100 * x) / W}%`;
    let h = "";
    for (const i of D.incidents) {
      const end = i.end ?? W;
      h += `<div class="seg ${i.state}" style="left:${pct(i.start)};width:max(4px,${pct(end - i.start)})" title="${esc(i.id)} ${esc(i.code)} · ${esc(i.state)}"></div>`;
    }
    for (const f of D.faults) {
      h += `<div class="fmark ${f.kind === "human" ? "human" : ""}" style="left:${pct(f.t)}" title="${esc(f.story)}"><i>${esc(f.kind === "human" ? "human" : f.fault)}</i></div>`;
    }
    $("#lane-track").innerHTML = h;
  }

  function sparksInit() {
    $("#sparks").innerHTML = SIGNALS.map((s) => {
      const vals = D.ticks.map((k) => k[s.key]).filter((v) => v != null);
      const max = s.max ?? Math.max(s.thr * 1.3, ...vals);
      s._max = max;
      const pts = D.ticks.filter((k) => k[s.key] != null).map((k) => `${((1000 * k.t) / D.duration).toFixed(1)},${(40 - (38 * Math.min(k[s.key], max)) / max).toFixed(1)}`);
      const thrY = (40 - (38 * s.thr) / max).toFixed(1);
      return `<div class="spark"><span class="lbl">${s.label}</span>
        <svg viewBox="0 0 1000 42" preserveAspectRatio="none" role="img" aria-label="${s.label} over the session">
          <defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#21d4fd" stop-opacity=".35"/><stop offset="1" stop-color="#21d4fd" stop-opacity="0"/></linearGradient></defs>
          <polygon class="area" points="0,40 ${pts.join(" ")} 1000,40"/>
          <polyline class="line" points="${pts.join(" ")}"/>
          <line class="thr" x1="0" x2="1000" y1="${thrY}" y2="${thrY}"/>
          <line class="cur" data-cur x1="0" x2="0" y1="0" y2="42"/>
        </svg><span class="val" data-val="${s.key}">—</span></div>`;
    }).join("");
  }

  function pmTabs() {
    $("#pm-tabs").innerHTML = D.incidents.map((i) => `<button type="button" role="tab" data-id="${esc(i.id)}" class="${i.state === "resolved" ? "ok" : "esc"}">${icon(i.state === "resolved" ? "check" : "alert")}${esc(i.code.replace(/_/g, " "))}</button>`).join("");
    $("#pm-tabs").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { picked = true; showPm(b.dataset.id); } });
  }

  function md(src) {
    const lines = esc(src).split("\n");
    let out = "", inTable = false, inList = false;
    const inline = (s) => s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`(.+?)`/g, "<code>$1</code>");
    for (const l of lines) {
      if (l.startsWith("|")) {
        if (/^\|[-| ]+\|$/.test(l)) continue;
        if (!inTable) { out += "<table>"; inTable = true; }
        out += "<tr>" + l.slice(1, -1).split(" | ").map((c) => `<td>${inline(c.trim())}</td>`).join("") + "</tr>";
        continue;
      }
      if (inTable) { out += "</table>"; inTable = false; }
      if (l.startsWith("- ")) { if (!inList) { out += "<ul>"; inList = true; } out += `<li>${inline(l.slice(2).replace(/^\[ \] /, "☐ "))}</li>`; continue; }
      if (inList) { out += "</ul>"; inList = false; }
      if (l.startsWith("## ")) out += `<h2>${inline(l.slice(3))}</h2>`;
      else if (l.startsWith("# ")) out += `<h1>${inline(l.slice(2))}</h1>`;
      else if (l.trim()) out += `<p>${inline(l)}</p>`;
    }
    if (inTable) out += "</table>";
    if (inList) out += "</ul>";
    return out;
  }

  function showPm(id) {
    const i = D.incidents.find((x) => x.id === id);
    if (!i) return;
    shownPm = id;
    document.querySelectorAll("#pm-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.id === id));
    $("#pm").innerHTML = md(i.md);
  }

  const EVENT_ICON = (e) => {
    if (e.kind === "action") return ["act", "wrench"];
    if (e.kind === "detected") return ["bad", "alert"];
    if (e.state === "resolved") return ["ok", "check"];
    if (e.state === "escalated") return ["esc", "user"];
    return ["", "list"];
  };

  function render() {
    const k = tickAt(t);
    const x = (1000 * t) / D.duration;
    $("#cursor").style.left = `${(100 * t) / D.duration}%`;
    $("#scrub").value = Math.round((1000 * t) / D.duration);
    $("#clock").textContent = fmt(t);
    // lights
    const open = D.incidents.filter((i) => i.start <= t && (i.end == null || i.end > t));
    $("#lights").innerHTML = SERVICES.map((s) => {
      const st = k.s[s] || "missing";
      const inc = open.find((i) => i.target === s);
      const cls = st !== "running" ? "bad" : inc ? "warn" : "";
      const note = st !== "running" ? st : inc ? inc.code.replace(/_/g, " ") : "healthy";
      return `<div class="light ${cls}"><span class="dot"></span><div><b>${s}</b><small>${esc(note)}</small></div></div>`;
    }).join("") + `<div class="light ${k.code === 200 && (k.ms ?? 9e9) <= 1000 ? "" : "bad"}"><span class="dot"></span><div><b>SLO probe</b><small>${k.code === 200 ? `ready · ${Math.round(k.ms)} ms` : k.code ? `HTTP ${k.code}` : "no answer"}</small></div></div>`
      + `<div class="light"><span class="dot"></span><div><b>workers</b><small>${k.w} up · v${esc(k.rel)}</small></div></div>`;
    // sparks
    document.querySelectorAll("[data-cur]").forEach((l) => { l.setAttribute("x1", x); l.setAttribute("x2", x); });
    for (const s of SIGNALS) { const el = document.querySelector(`[data-val="${s.key}"]`); if (el) el.textContent = s.unit(k[s.key]); }
    // fault caption
    const f = [...D.faults].reverse().find((f) => f.t <= t && t - f.t < 25);
    $("#now-fault").innerHTML = f ? `${icon(f.kind === "human" ? "user" : "bolt")}<span><b>${f.kind === "human" ? "Human" : "Fault"}:</b> ${esc(f.story)}</span>` : "";
    // feed
    const evs = D.events.filter((e) => e.t <= t && e.kind !== "related").slice(-40).reverse();
    $("#feed").innerHTML = evs.map((e) => { const [c, ic] = EVENT_ICON(e); return `<li class="${c}">${icon(ic)}<span class="t">${fmt(e.t)}</span><span class="m"><span class="tag">${esc(e.inc.split("-").pop())}</span>${esc(e.msg)}</span></li>`; }).join("") || `<li>${icon("clock")}<span class="t">${fmt(t)}</span><span class="m">Waiting for the first fault…</span></li>`;
    // the postmortem follows the latest closed incident until a tab is picked by hand
    const closed = D.incidents.filter((i) => i.end != null && i.end <= t);
    if (!picked && closed.length && shownPm !== closed[closed.length - 1].id) showPm(closed[closed.length - 1].id);
  }

  function frame(now) {
    if (!playing) return;
    const dt = last ? (now - last) / 1000 : 0;
    last = now;
    t = Math.min(D.duration, t + dt * speed);
    render();
    if (t >= D.duration) { setPlaying(false); toast("Replay finished"); return; }
    requestAnimationFrame(frame);
  }

  function setPlaying(p) {
    playing = p;
    $("#play-icon").innerHTML = `<use href="#i-${p ? "pause" : "play"}"/>`;
    $("#play-label").textContent = p ? "Pause" : "Play";
    $("#play").setAttribute("aria-label", p ? "Pause" : "Play");
    if (p) { if (t >= D.duration) t = 0; last = 0; requestAnimationFrame(frame); }
  }

  function seek(frac) { t = Math.max(0, Math.min(1, frac)) * D.duration; render(); }

  $("#play").addEventListener("click", () => setPlaying(!playing));
  $("#restart").addEventListener("click", () => { t = 0; render(); setPlaying(true); });
  $("#scrub").addEventListener("input", (e) => seek(e.target.value / 1000));
  $("#lane").addEventListener("click", (e) => { const r = e.currentTarget.getBoundingClientRect(); seek((e.clientX - r.left) / r.width); });
  document.querySelectorAll(".speeds button").forEach((b) => b.addEventListener("click", () => {
    speed = Number(b.dataset.speed);
    document.querySelectorAll(".speeds button").forEach((x) => x.classList.toggle("on", x === b));
  }));
  document.addEventListener("keydown", (e) => { if (e.code === "Space" && e.target === document.body) { e.preventDefault(); setPlaying(!playing); } });

  fetch("session.json").then((r) => r.json()).then((data) => {
    D = data;
    $("#dur").textContent = `/ ${fmt(D.duration)}`;
    kpis(); lane(); sparksInit(); pmTabs();
    if (D.incidents.length) showPm(D.incidents[0].id);
    const params = new URLSearchParams(location.search);
    if (params.has("t")) t = Number(params.get("t"));
    if (params.has("speed")) speed = Number(params.get("speed"));
    render();
    if (params.has("autoplay")) setPlaying(true);
    document.body.dataset.ready = "1";
  }).catch(() => toast("Could not load the recording"));
})();
