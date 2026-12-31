(() => {
  "use strict";

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = String(v);
      else node.setAttribute(k, String(v));
    }
    for (const c of children) {
      if (c !== null && c !== undefined) {
        node.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
      }
    }
    return node;
  }

  function guardPill(guard) {
    const lvl = (guard?.level || "safe").toLowerCase();
    const cat = (guard?.category || "normal").replaceAll("_", " ");
    const cls = lvl === "alert" ? "pill--alert" : lvl === "warn" ? "pill--warn" : "pill--good";
    return el("span", { class: `pill ${cls}`, text: lvl === "safe" ? "Safe" : `${lvl.toUpperCase()}: ${cat}` });
  }

  async function init() {
    const [healthRes, crRes] = await Promise.all([
      fetch("/api/health", { headers: { Accept: "application/json" } }).then((r) => r.json()),
      fetch("/api/control-room", { headers: { Accept: "application/json" } }).then((r) => r.json()),
    ]);

    const ints = Object.values(healthRes.integrations || {});
    const configured = ints.filter((i) => i.configured).length;
    document.getElementById("ab-connectors").textContent = `${configured} / ${ints.length}`;
    document.getElementById("ab-turns").textContent = String(crRes.counts?.turns ?? 0);
    document.getElementById("ab-blocks").textContent = String(crRes.counts?.fixed_rule_blocks ?? 0);

    const names = ints.filter((i) => i.configured && i.label !== "Sandbox Sprite").map((i) => i.label);
    document.getElementById("ab-ctrl-summary").textContent = `${names.join(" · ")} · 0 keys on disk`;

    const sb = crRes.sandbox || {};
    const sbPill = document.getElementById("ab-sb-pill");
    sbPill.textContent = `${sb.baseline || "baseline"} · ${sb.dirty ? "DIRTY" : "CLEAN"}`;
    sbPill.className = `pill ${sb.dirty ? "pill--alert" : "pill--good"} mono`;

    const bBox = document.getElementById("ab-boundaries");
    bBox.innerHTML = "";
    for (const b of crRes.boundaries || []) {
      bBox.appendChild(
        el("div", { class: "cr-bound-row" }, [
          el("div", { class: "cr-bound-name", text: b.component }),
          el("div", { class: "muted", text: `Owns: ${b.owns}` }),
          el("div", { class: "cr-bound-limit", text: `Hard limit: ${b.hard_limit}` }),
        ])
      );
    }

    const iGrid = document.getElementById("ab-integrations");
    iGrid.innerHTML = "";
    for (const info of ints) {
      iGrid.appendChild(
        el("div", { class: "int-card" }, [
          el("div", { class: "int-card__top" }, [
            el("span", { class: "int-card__name", text: info.label }),
            el("span", { class: `pill ${info.configured ? "pill--good" : "pill--neutral"}`, text: info.configured ? "Configured" : "Pending" }),
          ]),
          el("p", { class: "int-card__mode", text: info.mode }),
          el("p", { class: "int-card__detail", text: info.detail }),
        ])
      );
    }

    const ktBox = document.getElementById("ab-keyterms");
    ktBox.innerHTML = "";
    for (const t of crRes.nova3_keyterms || []) {
      ktBox.appendChild(el("span", { class: "pill pill--neutral mono", text: t }));
    }

    const dBox = document.getElementById("ab-decisions");
    dBox.innerHTML = "";
    const decs = crRes.decisions || [];
    if (!decs.length) {
      dBox.appendChild(el("p", { class: "muted", text: "No turns recorded yet. Open Talk & protect to run a live voice turn or PDF scan." }));
    } else {
      for (const dec of decs) {
        const tms = Object.entries(dec.timings_ms || {})
          .filter(([k, v]) => k !== "total" && typeof v === "number" && v > 0)
          .map(([k, v]) => `${k} ${v}ms`)
          .join(" · ");
        dBox.appendChild(
          el("div", { class: "cr-dec-row" }, [
            el("div", { style: "display:flex;justify-content:space-between;gap:8px;align-items:center;flex-wrap:wrap" }, [
              el("span", { class: "mono muted", text: `${dec.input_mode} · ${dec.latency_ms} ms${tms ? ` (${tms})` : ""}` }),
              el("div", { style: "display:flex;gap:6px;flex-wrap:wrap" }, [
                guardPill(dec.guard),
                el("span", { class: "pill pill--neutral", text: dec.brain_source === "llm_gateway" ? "Gemini" : dec.brain_source === "deterministic_guard" ? "Fixed rule" : "DB" }),
                ...(dec.sandbox?.checkpoint_reset?.restored
                  ? [el("span", { class: "pill pill--good", text: `Reset ${dec.sandbox.checkpoint_reset.baseline} (${(dec.sandbox.checkpoint_reset.reset_ms / 1000).toFixed(1)}s)` })]
                  : []),
                ...(dec.box_report?.archived ? [el("span", { class: "pill pill--good", text: "Box" })] : []),
              ]),
            ]),
            el("div", { class: "muted", text: dec.text }),
          ])
        );
      }
    }
  }

  init()
    .catch((err) => {
      const elSummary = document.getElementById("ab-ctrl-summary");
      if (elSummary) elSummary.textContent = `Could not load live telemetry: ${err.message}`;
    })
    .finally(() => {
      const bar = document.getElementById("top-loader");
      if (bar) bar.classList.remove("is-active");
    });
})();
