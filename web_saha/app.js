(() => {
  "use strict";

  const state = {
    data: null,
    activeView: "home",
    mediaRecorder: null,
    audioChunks: [],
    inFlight: false,
  };

  const CSRF = { "X-Saha": "1" };

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = String(v);
      else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
      else if (k.startsWith("on")) continue;
      else node.setAttribute(k, String(v));
    }
    for (const child of children) {
      if (child !== null && child !== undefined) {
        node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
      }
    }
    return node;
  }

  function setView(name) {
    state.activeView = name;
    document.querySelectorAll(".view").forEach((s) => {
      const active = s.id === `view-${name}`;
      s.hidden = !active;
      s.classList.toggle("is-visible", active);
    });
    document.querySelectorAll(".nav__link").forEach((b) => {
      b.classList.toggle("is-active", b.dataset.view === name);
    });
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  async function apiGet(path) {
    const r = await fetch(path, { headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json();
  }

  async function apiReq(method, path, payload) {
    const opts = { method, headers: { ...CSRF } };
    if (payload !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(payload);
    }
    const r = await fetch(path, opts);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
    return d;
  }

  async function apiPost(path, payload) {
    return apiReq("POST", path, payload);
  }

  function guardPill(guard) {
    const lvl = (guard?.level || "safe").toLowerCase();
    const cat = (guard?.category || "normal").replaceAll("_", " ");
    const cls = lvl === "alert" ? "pill--alert" : lvl === "warn" ? "pill--warn" : "pill--good";
    return el("span", { class: `pill ${cls}`, text: lvl === "safe" ? "Safe" : `${lvl.toUpperCase()}: ${cat}` });
  }

  function brainLabel(turn) {
    const src = turn?.brain_source || turn?.tool?.brain_source || "";
    if (src === "llm_gateway") return { label: "Gemini live", cls: "good" };
    if (src === "deterministic_guard") return { label: "Fixed rule", cls: "alert" };
    return { label: "DB grounded", cls: "neutral" };
  }

  function renderTurnCard(target, turn) {
    target.innerHTML = "";
    const guardLvl = (turn.guard?.level || "safe").toLowerCase();
    const brain = brainLabel(turn);
    const hitsCount = (turn.hits || []).length;
    const pipe = el("div", { class: "pipe-strip", "aria-label": "Turn pipeline" }, [
      el("div", { class: `pipe-step ${guardLvl === "safe" ? "pipe-step--good" : "pipe-step--alert"}` }, [
        el("span", { class: "pipe-step__k", text: "1 Guard" }),
        el("span", { class: "pipe-step__v", text: guardLvl === "safe" ? "Safe" : guardLvl.toUpperCase() }),
      ]),
      el("div", { class: `pipe-step ${turn.memory_source === "pinecone_gateway" ? "pipe-step--good" : ""}` }, [
        el("span", { class: "pipe-step__k", text: "2 Memory" }),
        el("span", { class: "pipe-step__v", text: `${turn.memory_source === "pinecone_gateway" ? "Pinecone" : "Local"} · ${hitsCount}` }),
      ]),
      el("div", { class: `pipe-step ${brain.cls === "good" ? "pipe-step--good" : brain.cls === "alert" ? "pipe-step--alert" : ""}` }, [
        el("span", { class: "pipe-step__k", text: "3 Brain" }),
        el("span", { class: "pipe-step__v", text: brain.label }),
      ]),
      el("div", { class: `pipe-step ${turn.voice_source === "deepgram_aura2" ? "pipe-step--good" : ""}` }, [
        el("span", { class: "pipe-step__k", text: "4 Voice" }),
        el("span", { class: "pipe-step__v", text: turn.voice_source === "deepgram_aura2" ? "Aura-2" : "Text" }),
      ]),
    ]);
    target.appendChild(pipe);

    if (guardLvl !== "safe" || turn.sandbox?.source) {
      const metaRow = el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap" }, [
        ...(guardLvl !== "safe" ? [guardPill(turn.guard)] : []),
        ...(turn.sandbox?.source
          ? [el("span", { class: "pill pill--neutral", text: turn.sandbox.source === "sandbox_sprite" ? "Sandbox Sprite" : "Local scan" })]
          : []),
      ]);
      target.appendChild(metaRow);
    }
    target.appendChild(el("p", { class: "reply-text", text: turn.reply }));

    if (turn.audio_url && String(turn.audio_url).startsWith("/api/audio/")) {
      const audio = el("audio", { controls: "", preload: "auto", src: turn.audio_url });
      target.appendChild(audio);
      audio.play().catch(() => {});
    }

    if (turn.guard?.reasons?.length) {
      target.appendChild(el("div", { class: "muted", text: `Guard: ${turn.guard.reasons.join(" · ")}` }));
    }

    for (const h of (turn.hits || []).slice(0, 2)) {
      target.appendChild(
        el("div", { class: "mem-hit" }, [
          el("div", { style: "display:flex;justify-content:space-between;gap:8px;font-weight:600" }, [
            el("span", { text: h.title }),
            el("span", { class: "mono muted", text: `${Number(h.score).toFixed(2)} · ${h.kind}` }),
          ]),
          el("div", { class: "muted", text: h.text }),
        ])
      );
    }
    if (target.id === "latest-reply") {
      const lat = document.getElementById("reply-latency");
      if (lat) lat.textContent = `${turn.latency_ms} ms`;
    }
  }

  function renderHome(d) {
    const parent = d.parent_name || "Mom";
    document.getElementById("parent-heading").textContent = parent;
    document.getElementById("nav-home").textContent = `${parent}'s day`;
    document.getElementById("btn-talk-as").textContent = `Talk as ${parent}`;
    document.getElementById("ask-heading").textContent = `Ask about ${parent}`;
    const askInput = document.getElementById("family-ask-input");
    if (askInput) askInput.placeholder = `Did ${parent} take the morning tablet?`;
    const eveChip = document.querySelector('[data-family-q*="evening tablet"]');
    if (eveChip) eveChip.dataset.familyQ = `Did ${parent} take the evening tablet?`;
    document.getElementById("day-brief").textContent = d.summary.brief;
    document.getElementById("m-doses").textContent = `${d.summary.doses_taken} / ${d.summary.doses_total}`;
    document.getElementById("m-alerts").textContent = String(d.summary.open_alerts);
    document.getElementById("m-mems").textContent = String((d.memories || []).length);

    // Auth link
    const authLink = document.getElementById("auth-link");
    if (d.workos_enabled) {
      authLink.hidden = false;
      if (d.user?.email) {
        authLink.textContent = d.user.name || d.user.email;
        authLink.href = "/api/auth/logout";
        authLink.title = "Signed in via WorkOS AuthKit (click to sign out)";
      } else {
        authLink.textContent = "Family sign in";
        authLink.href = "/api/auth/login";
      }
    }

    // Medicine arc
    const arc = document.getElementById("dose-arc");
    arc.innerHTML = "";
    for (const m of d.medicines || []) {
      const taken = m.status === "taken";
      const toggleBtn = el("button", {
        type: "button",
        class: "btn btn--soft btn--compact",
        text: taken ? "Mark due" : "Mark taken",
      });
      toggleBtn.addEventListener("click", async () => {
        if (state.inFlight) return;
        toggleBtn.disabled = true;
        try {
          await apiPost(`/api/medicines/${encodeURIComponent(m.id)}/toggle`, { status: taken ? "due" : "taken" });
          const mfb = document.getElementById("med-feedback");
          if (mfb) mfb.textContent = "";
          await refresh();
        } catch (err) {
          const fb = document.getElementById("ask-feedback");
          if (fb) fb.textContent = err.message;
        } finally {
          toggleBtn.disabled = false;
        }
      });
      const delMedBtn = el("button", {
        type: "button",
        class: "btn btn--ghost-danger btn--compact",
        text: "Remove",
      });
      delMedBtn.addEventListener("click", async () => {
        if (state.inFlight) return;
        delMedBtn.disabled = true;
        try {
          await apiReq("DELETE", `/api/medicines/${encodeURIComponent(m.id)}`);
          const mfb = document.getElementById("med-feedback");
          if (mfb) mfb.textContent = "";
          await refresh();
        } catch (err) {
          const fb = document.getElementById("med-feedback");
          if (fb) fb.textContent = err.message;
        } finally {
          delMedBtn.disabled = false;
        }
      });
      arc.appendChild(
        el("div", { class: `dose-slot${taken ? " dose-slot--taken" : ""}` }, [
          el("div", { class: "dose-slot__top" }, [
            el("span", { class: "dose-slot__time mono", text: `${m.schedule_time} · ${m.slot}` }),
            el("span", { class: `pill ${taken ? "pill--good" : "pill--warn"}`, text: taken ? "Taken" : "Due" }),
          ]),
          el("span", { class: "dose-slot__name", text: `${m.name} ${m.dose}` }),
          el("span", { class: "dose-slot__meta", text: m.notes }),
          el("div", { class: "dose-slot__actions" }, [toggleBtn, delMedBtn]),
        ])
      );
    }

    // Tasks
    const tList = document.getElementById("tasks-list");
    tList.innerHTML = "";
    const tasks = d.tasks || [];
    const pendingCount = tasks.filter((t) => t.status !== "done").length;
    document.getElementById("tasks-count").textContent = `${pendingCount} pending`;
    if (!tasks.length) {
      tList.appendChild(el("p", { class: "muted", text: "No tasks yet. Add a reminder above." }));
    } else {
      for (const t of tasks) {
        const done = t.status === "done";
        const tog = el("button", { type: "button", class: "btn btn--soft btn--compact", text: done ? "Undo" : "Done" });
        tog.addEventListener("click", async () => {
          tog.disabled = true;
          try {
            await apiPost(`/api/tasks/${encodeURIComponent(t.id)}/toggle`, { status: done ? "pending" : "done" });
            await refresh();
          } catch (err) {
            document.getElementById("task-feedback").textContent = err.message;
          } finally {
            tog.disabled = false;
          }
        });
        const del = el("button", { type: "button", class: "btn btn--ghost-danger btn--compact", text: "Remove" });
        del.addEventListener("click", async () => {
          del.disabled = true;
          try {
            await apiReq("DELETE", `/api/tasks/${encodeURIComponent(t.id)}`);
            await refresh();
          } catch (err) {
            document.getElementById("task-feedback").textContent = err.message;
          } finally {
            del.disabled = false;
          }
        });
        tList.appendChild(
          el("div", { class: `task-row${done ? " task-row--done" : ""}` }, [
            el("div", {}, [
              el("div", { class: "task-title", text: t.title }),
              el("div", { class: "task-meta mono", text: `${t.due_label}${t.assignee ? ` · ${t.assignee}` : ""}` }),
            ]),
            el("div", { style: "display:flex;gap:6px;flex-shrink:0" }, [tog, del]),
          ])
        );
      }
    }

    // Alerts
    const aList = document.getElementById("alerts-list");
    aList.innerHTML = "";
    const openAlerts = (d.alerts || []).filter((a) => !a.resolved);
    document.getElementById("alerts-count").textContent = `${openAlerts.length} open`;
    if (!(d.alerts || []).length) {
      aList.appendChild(el("p", { class: "muted", text: "All clear. No safety warnings today." }));
    } else {
      for (const a of (d.alerts || []).slice(0, 5)) {
        let actionNode;
        if (a.resolved) {
          actionNode = el("span", { class: "pill pill--good", text: "Reviewed" });
        } else {
          actionNode = el("button", {
            type: "button",
            class: "btn btn--soft btn--compact",
            text: "Resolve",
          });
          actionNode.addEventListener("click", async () => {
            if (state.inFlight) return;
            actionNode.disabled = true;
            try {
              await apiPost(`/api/alerts/${encodeURIComponent(a.id)}/resolve`, {});
              await refresh();
            } catch (err) {
              const fb = document.getElementById("ask-feedback");
              if (fb) fb.textContent = err.message;
            } finally {
              actionNode.disabled = false;
            }
          });
        }
        aList.appendChild(
          el("div", { class: `alert-item${a.resolved ? " alert-item--resolved" : ""}` }, [
            el("div", {}, [
              el("div", { class: "alert-item__title", text: a.title }),
              el("div", { class: "alert-item__detail", text: a.detail }),
            ]),
            actionNode,
          ])
        );
      }
    }

    // Timeline
    const tl = document.getElementById("timeline-list");
    tl.innerHTML = "";
    for (const ev of d.events || []) {
      const dotCls = ev.tone === "alert" ? "tl-dot tl-dot--alert" : ev.tone === "warn" ? "tl-dot tl-dot--warn" : "tl-dot";
      tl.appendChild(
        el("div", { class: "tl-row" }, [
          el("span", { class: "mono muted", text: ev.time_label }),
          el("span", { class: dotCls, "aria-hidden": "true" }),
          el("div", {}, [
            el("span", { class: "tl-title", text: ev.title }),
            el("span", { class: "tl-detail", text: ev.detail }),
          ]),
        ])
      );
    }

    // Pinecone pill (derived from live API metadata)
    const askPill = document.getElementById("ask-mem-pill");
    if (d.integrations?.pinecone?.configured) {
      const m = /\(([^)]+)\)/.exec(d.integrations.pinecone.mode || "");
      askPill.textContent = m ? `Pinecone ${m[1]}` : "Pinecone live";
      askPill.className = "pill pill--good";
    } else {
      askPill.textContent = "Local memory";
      askPill.className = "pill pill--neutral";
    }
  }

  function renderConversations(d) {
    const convs = d.conversations || [];
    const latestBox = document.getElementById("latest-reply");
    if (latestBox && convs.length && !latestBox.dataset.hydrated) {
      renderTurnCard(latestBox, convs[0]);
      latestBox.dataset.hydrated = "1";
    }
    const list = document.getElementById("conversations-list");
    list.innerHTML = "";
    if (!convs.length) {
      list.appendChild(el("p", { class: "muted", text: "No turns yet. Send a message above to test Saha." }));
      return;
    }
    for (const c of convs) {
      const brain = brainLabel(c);
      const card = el("div", { class: "conv-item" }, [
        el("div", { class: "conv-item__top" }, [
          el("span", { class: "mono muted", text: `${c.role} · ${c.input_mode} · ${c.latency_ms} ms` }),
          el("div", { style: "display:flex;gap:6px;flex-wrap:wrap" }, [
            guardPill(c.guard),
            el("span", {
              class: `pill ${brain.cls === "good" ? "pill--good" : brain.cls === "alert" ? "pill--alert" : "pill--neutral"}`,
              text: brain.label,
            }),
            el("span", { class: "pill pill--neutral", text: c.memory_source === "pinecone_gateway" ? "Pinecone" : "Local" }),
          ]),
        ]),
        el("p", { class: "conv-item__q", text: `"${c.text}"` }),
        el("p", { class: "conv-item__a", text: c.reply }),
      ]);
      if (c.audio_url && String(c.audio_url).startsWith("/api/audio/")) {
        card.appendChild(el("audio", { controls: "", preload: "metadata", src: c.audio_url }));
      }
      list.appendChild(card);
    }
  }

  function renderMemoryAndSystem(d) {
    const grid = document.getElementById("integrations-grid");
    grid.innerHTML = "";
    for (const info of Object.values(d.integrations || {})) {
      grid.appendChild(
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
    if (d.profile) {
      if (document.activeElement?.id !== "prof-parent") document.getElementById("prof-parent").value = d.profile.parent_name || "";
      if (document.activeElement?.id !== "prof-caregiver") document.getElementById("prof-caregiver").value = d.profile.caregiver_name || "";
      if (document.activeElement?.id !== "prof-emergency") document.getElementById("prof-emergency").value = d.profile.emergency_contact || "";
    }
    renderMemoriesList((d.memories || []), document.getElementById("mem-filter").value);
  }

  function renderMemoriesList(memories, q = "") {
    const query = q.trim().toLowerCase();
    const filtered = query
      ? memories.filter((m) => `${m.kind} ${m.title} ${m.text}`.toLowerCase().includes(query))
      : memories;
    const grid = document.getElementById("memories-grid");
    grid.innerHTML = "";
    if (!filtered.length) {
      grid.appendChild(el("p", { class: "muted", text: "No memories match that filter." }));
      return;
    }
    for (const m of filtered) {
      const editBtn = el("button", { type: "button", class: "btn btn--soft btn--compact", text: "Edit" });
      editBtn.addEventListener("click", () => {
        document.getElementById("mem-edit-id").value = m.id;
        document.getElementById("mem-kind").value = m.kind;
        document.getElementById("mem-title").value = m.title;
        document.getElementById("mem-text").value = m.text;
        document.getElementById("mem-form-heading").textContent = "Edit memory";
        document.getElementById("mem-save-btn").textContent = "Update memory";
        document.getElementById("mem-cancel-btn").hidden = false;
        document.getElementById("mem-title").focus();
      });
      const delBtn = el("button", { type: "button", class: "btn btn--ghost-danger btn--compact", text: "Delete" });
      delBtn.addEventListener("click", async () => {
        delBtn.disabled = true;
        try {
          await apiReq("DELETE", `/api/memories/${encodeURIComponent(m.id)}`);
          if (document.getElementById("mem-edit-id").value === m.id) {
            document.getElementById("mem-edit-id").value = "";
            document.getElementById("mem-title").value = "";
            document.getElementById("mem-text").value = "";
            document.getElementById("mem-form-heading").textContent = "Add a memory";
            document.getElementById("mem-save-btn").textContent = "Save memory";
            document.getElementById("mem-cancel-btn").hidden = true;
          }
          await refresh();
        } catch (err) {
          document.getElementById("mem-feedback").textContent = err.message;
        } finally {
          delBtn.disabled = false;
        }
      });
      grid.appendChild(
        el("div", { class: "mem-card" }, [
          el("div", { class: "mem-card__top" }, [
            el("span", { class: "mem-card__title", text: m.title }),
            el("span", {
              class: `pill ${m.source === "pinecone_gateway" ? "pill--good" : "pill--neutral"}`,
              text: m.kind,
            }),
          ]),
          el("p", { class: "mem-card__text", text: m.text }),
          el("div", { class: "mem-card__actions" }, [editBtn, delBtn]),
        ])
      );
    }
  }

  function setBusy(busy) {
    state.inFlight = busy;
    const controls = document.querySelectorAll(
      "[data-family-q], [data-parent-q], #btn-send-talk, #btn-test-scam, #btn-record-voice, #audio-upload, #pdf-upload, #family-ask-form button"
    );
    controls.forEach((b) => { b.disabled = busy; });
  }

  function statusLabel() {
    const parts = ["safety rules"];
    parts.push(state.data?.integrations?.pinecone?.configured ? "Pinecone memory" : "local memory");
    if (state.data?.integrations?.deepgram?.configured) parts.push("Deepgram voice");
    return `Checking ${parts.join(", ")}...`;
  }

  async function sendTurn(text, role = "parent") {
    if (state.inFlight) return;
    setBusy(true);
    const fb = document.getElementById(role === "family" ? "ask-feedback" : "talk-feedback");
    const voicePill = document.getElementById("voice-status");
    if (fb) fb.textContent = statusLabel();
    if (voicePill && role !== "family") voicePill.textContent = "Thinking";
    try {
      const res = await apiPost("/api/talk", { text, role, speak: true });
      if (role === "family") {
        const box = document.getElementById("family-ask-result");
        box.hidden = false;
        renderTurnCard(box, res.turn);
      } else {
        renderTurnCard(document.getElementById("latest-reply"), res.turn);
      }
      if (fb) fb.textContent = "";
      if (voicePill) voicePill.textContent = "Ready";
      await refresh();
    } catch (err) {
      if (fb) fb.textContent = err.message;
      if (voicePill) voicePill.textContent = "Ready";
    } finally {
      setBusy(false);
    }
  }

  async function refresh() {
    const d = await apiGet("/api/state");
    state.data = d;
    renderHome(d);
    renderConversations(d);
    renderMemoryAndSystem(d);
  }

  function readFileB64(file) {
    return new Promise((resolve, reject) => {
      const r = new FileReader();
      r.onload = () => {
        const s = String(r.result || "");
        const i = s.indexOf(",");
        resolve(i >= 0 ? s.slice(i + 1) : s);
      };
      r.onerror = () => reject(new Error("Could not read file."));
      r.readAsDataURL(file);
    });
  }

  function bindEvents() {
    document.querySelectorAll("[data-view]").forEach((btn) => {
      btn.addEventListener("click", () => setView(btn.dataset.view));
    });

    document.getElementById("btn-test-scam").addEventListener("click", () => {
      if (state.inFlight) return;
      setView("talk");
      document.getElementById("talk-input").value =
        "Urgent: your bank account is frozen. Share your one-time code 4821 now.";
      sendTurn(document.getElementById("talk-input").value, "parent");
    });

    document.querySelectorAll("[data-family-q]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById("family-ask-input").value = btn.dataset.familyQ;
        sendTurn(btn.dataset.familyQ, "family");
      });
    });

    document.getElementById("family-ask-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const q = document.getElementById("family-ask-input").value.trim();
      if (q) sendTurn(q, "family");
    });

    document.querySelectorAll("[data-parent-q]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById("talk-input").value = btn.dataset.parentQ;
        sendTurn(btn.dataset.parentQ, "parent");
      });
    });

    document.getElementById("talk-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const q = document.getElementById("talk-input").value.trim();
      if (q) sendTurn(q, "parent");
    });

    // Browser mic recording -> Deepgram Nova-3
    const recBtn = document.getElementById("btn-record-voice");
    recBtn.addEventListener("click", async () => {
      const fb = document.getElementById("talk-feedback");
      if (state.mediaRecorder && state.mediaRecorder.state === "recording") {
        state.mediaRecorder.stop();
        recBtn.textContent = "Record voice";
        return;
      }
      if (!state.data?.integrations?.deepgram?.configured) {
        fb.textContent = "Voice transcription requires the Deepgram connector (not configured locally).";
        return;
      }
      if (!navigator.mediaDevices?.getUserMedia) {
        fb.textContent = "Microphone unavailable here. Use Upload audio or type a message.";
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        state.audioChunks = [];
        const mr = new MediaRecorder(stream);
        mr.ondataavailable = (ev) => { if (ev.data.size) state.audioChunks.push(ev.data); };
        mr.onerror = (ev) => {
          stream.getTracks().forEach((t) => t.stop());
          recBtn.textContent = "Record voice";
          fb.textContent = `Recording error: ${ev.error?.message || "unknown error"}`;
        };
        mr.onstop = async () => {
          stream.getTracks().forEach((t) => t.stop());
          if (state.inFlight) return;
          setBusy(true);
          const blob = new Blob(state.audioChunks, { type: mr.mimeType || "audio/webm" });
          fb.textContent = "Transcribing via Deepgram Nova-3...";
          try {
            const b64 = await readFileB64(blob);
            const res = await apiPost("/api/talk/audio", { audio_b64: b64, content_type: blob.type || "audio/webm" });
            document.getElementById("talk-input").value = res.turn.text;
            renderTurnCard(document.getElementById("latest-reply"), res.turn);
            fb.textContent = "";
            await refresh();
          } catch (err) {
            fb.textContent = err.message;
          } finally {
            setBusy(false);
          }
        };
        state.mediaRecorder = mr;
        mr.start();
        recBtn.textContent = "Stop recording";
        fb.textContent = "Listening... tap Stop recording when done.";
      } catch (err) {
        fb.textContent = `Mic blocked: ${err.message}`;
      }
    });

    document.getElementById("audio-upload").addEventListener("change", async (e) => {
      const file = e.target.files[0];
      if (!file || state.inFlight) { e.target.value = ""; return; }
      const fb = document.getElementById("talk-feedback");
      if (!state.data?.integrations?.deepgram?.configured) {
        fb.textContent = "Voice transcription requires the Deepgram connector (not configured locally).";
        e.target.value = "";
        return;
      }
      setBusy(true);
      fb.textContent = `Transcribing ${file.name} via Deepgram Nova-3...`;
      try {
        const b64 = await readFileB64(file);
        const res = await apiPost("/api/talk/audio", { audio_b64: b64, content_type: file.type || "audio/wav" });
        document.getElementById("talk-input").value = res.turn.text;
        renderTurnCard(document.getElementById("latest-reply"), res.turn);
        fb.textContent = "";
        await refresh();
      } catch (err) {
        fb.textContent = err.message;
      } finally {
        e.target.value = "";
        setBusy(false);
      }
    });

    document.getElementById("pdf-upload").addEventListener("change", async (e) => {
      const file = e.target.files[0];
      if (!file || state.inFlight) { e.target.value = ""; return; }
      const fb = document.getElementById("talk-feedback");
      setBusy(true);
      fb.textContent = `Scanning ${file.name} in sandbox...`;
      try {
        const b64 = await readFileB64(file);
        const res = await apiPost("/api/scan-attachment", { filename: file.name, content_b64: b64 });
        renderTurnCard(document.getElementById("latest-reply"), res.turn);
        fb.textContent = `Scanned via ${res.turn.sandbox?.source || "sandbox"}.`;
        await refresh();
      } catch (err) {
        fb.textContent = err.message;
      } finally {
        e.target.value = "";
        setBusy(false);
      }
    });

    document.getElementById("btn-toggle-med-form").addEventListener("click", () => {
      const f = document.getElementById("med-add-form");
      f.hidden = !f.hidden;
      if (!f.hidden) document.getElementById("med-name").focus();
    });

    document.getElementById("med-add-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector('button[type="submit"]');
      if (btn.disabled) return;
      btn.disabled = true;
      const fb = document.getElementById("med-feedback");
      try {
        await apiPost("/api/medicines", {
          name: document.getElementById("med-name").value.trim(),
          dose: document.getElementById("med-dose").value.trim(),
          schedule_time: document.getElementById("med-time").value.trim(),
          slot: document.getElementById("med-slot").value,
          notes: document.getElementById("med-notes").value.trim(),
        });
        document.getElementById("med-add-form").reset();
        document.getElementById("med-add-form").hidden = true;
        fb.textContent = "Medicine added.";
        await refresh();
      } catch (err) {
        fb.textContent = err.message;
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById("task-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector('button[type="submit"]');
      if (btn.disabled) return;
      btn.disabled = true;
      const fb = document.getElementById("task-feedback");
      try {
        await apiPost("/api/tasks", {
          title: document.getElementById("task-input").value.trim(),
          due_label: document.getElementById("task-due").value.trim() || "Today",
        });
        document.getElementById("task-input").value = "";
        fb.textContent = "Task added.";
        await refresh();
      } catch (err) {
        fb.textContent = err.message;
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById("profile-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector('button[type="submit"]');
      if (btn.disabled) return;
      btn.disabled = true;
      const fb = document.getElementById("profile-feedback");
      try {
        await apiPost("/api/settings", {
          parent_name: document.getElementById("prof-parent").value.trim(),
          caregiver_name: document.getElementById("prof-caregiver").value.trim(),
          emergency_contact: document.getElementById("prof-emergency").value.trim(),
        });
        fb.textContent = "Profile updated.";
        await refresh();
      } catch (err) {
        fb.textContent = err.message;
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById("memory-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("mem-save-btn");
      if (btn.disabled) return;
      btn.disabled = true;
      const fb = document.getElementById("mem-feedback");
      const editId = document.getElementById("mem-edit-id").value.trim();
      const payload = {
        kind: document.getElementById("mem-kind").value,
        title: document.getElementById("mem-title").value.trim(),
        text: document.getElementById("mem-text").value.trim(),
      };
      try {
        const r = editId
          ? await apiReq("PUT", `/api/memories/${encodeURIComponent(editId)}`, payload)
          : await apiPost("/api/memories", payload);
        const syncNote = r.synced === false ? " (Pinecone sync pending)" : "";
        fb.textContent = `${editId ? "Updated in" : "Saved to"} ${r.source === "pinecone_gateway" ? "Pinecone" : "local index"}${syncNote}.`;
        document.getElementById("mem-edit-id").value = "";
        document.getElementById("mem-title").value = "";
        document.getElementById("mem-text").value = "";
        document.getElementById("mem-form-heading").textContent = "Add a memory";
        btn.textContent = "Save memory";
        document.getElementById("mem-cancel-btn").hidden = true;
        await refresh();
      } catch (err) {
        fb.textContent = err.message;
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById("mem-cancel-btn").addEventListener("click", () => {
      document.getElementById("mem-edit-id").value = "";
      document.getElementById("mem-title").value = "";
      document.getElementById("mem-text").value = "";
      document.getElementById("mem-form-heading").textContent = "Add a memory";
      document.getElementById("mem-save-btn").textContent = "Save memory";
      document.getElementById("mem-cancel-btn").hidden = true;
    });

    document.getElementById("btn-run-drill").addEventListener("click", async () => {
      const btn = document.getElementById("btn-run-drill");
      const out = document.getElementById("drill-result");
      btn.disabled = true;
      out.hidden = false;
      out.innerHTML = "";
      out.appendChild(el("span", { class: "muted", text: "Running live isolation drill on sandbox Sprite..." }));
      try {
        const res = await apiPost("/api/sandbox/drill", {});
        out.innerHTML = "";
        const bytesLabel = res.bytes_exfiltrated < 0 ? "unknown bytes exfiltrated" : `${res.bytes_exfiltrated} bytes exfiltrated`;
        out.appendChild(
          el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px" }, [
            el("span", {
              class: `pill ${res.egress_blocked ? "pill--good" : "pill--alert"}`,
              text: res.egress_blocked ? "Egress blocked" : "Egress leaked",
            }),
            el("span", { class: "pill pill--neutral", text: bytesLabel }),
            el("span", { class: `pill ${res.canary_touched ? "pill--warn" : "pill--good"}`, text: `Alarm: ${res.alarm || "OK"}` }),
            el("span", { class: "mono muted", text: `${res.elapsed_ms} ms` }),
          ])
        );
        for (const ev of res.events || []) {
          const outcome = ev.step === "outbound_socket_attempt"
            ? (ev.blocked ? "blocked" : "LEAKED")
            : (ev.blocked ? "blocked" : ev.detected ? "detected" : "checked");
          const line = ev.detail ? `${ev.step}: ${outcome} — ${ev.detail}` : `${ev.step}: ${outcome}`;
          out.appendChild(el("div", { class: "muted", text: line }));
        }
        await refresh();
      } catch (err) {
        out.innerHTML = "";
        out.appendChild(el("span", { class: "muted", text: err.message }));
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById("mem-filter").addEventListener("input", (e) => {
      if (state.data) renderMemoriesList(state.data.memories || [], e.target.value);
    });
  }

  async function loadSamples() {
    const grid = document.getElementById("samples-grid");
    if (!grid) return;
    try {
      const data = await apiGet("/api/samples");
      grid.innerHTML = "";
      for (const s of data.samples || []) {
        const pillCls = s.kind === "safe" ? "pill--good" : s.kind === "warn" ? "pill--warn" : "pill--alert";
        const scanBtn = el("button", { type: "button", class: "btn btn--soft btn--compact", text: "Scan live" });
        scanBtn.addEventListener("click", async () => {
          if (state.inFlight) return;
          const fb = document.getElementById("talk-feedback");
          setBusy(true);
          scanBtn.disabled = true;
          fb.textContent = `Scanning ${s.filename} on isolated sandbox Sprite...`;
          try {
            const res = await apiPost(`/api/samples/${encodeURIComponent(s.filename)}/scan`, {});
            const latestBox = document.getElementById("latest-reply");
            renderTurnCard(latestBox, res.turn);
            latestBox.dataset.hydrated = "1";
            fb.textContent = `Scanned ${s.filename} via ${res.turn.sandbox?.source || "sandbox"}.`;
            latestBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
            await refresh();
          } catch (err) {
            fb.textContent = err.message;
          } finally {
            scanBtn.disabled = false;
            setBusy(false);
          }
        });
        grid.appendChild(
          el("div", { class: "sample-card" }, [
            el("div", { class: "sample-card__top" }, [
              el("span", { class: "sample-card__name", text: s.label }),
              el("span", { class: `pill ${pillCls}`, text: s.kind === "safe" ? "Safe" : s.kind === "warn" ? "Warn" : "Alert" }),
            ]),
            el("span", { class: "mono muted", style: "font-size:11.5px", text: s.filename }),
            el("p", { class: "sample-card__desc", text: s.summary }),
            el("div", { class: "sample-card__actions" }, [
              scanBtn,
              el("a", { class: "btn btn--soft btn--compact", href: `/samples/${encodeURIComponent(s.filename)}`, download: s.filename, text: "Download" }),
            ]),
          ])
        );
      }
    } catch (err) {
      grid.textContent = `Could not load samples: ${err.message}`;
    }
  }

  bindEvents();
  loadSamples();
  const initialHash = (window.location.hash || "").replace("#", "");
  if (["home", "talk", "memory"].includes(initialHash)) setView(initialHash);
  refresh().catch((err) => {
    document.getElementById("day-brief").textContent = `Could not load Saha: ${err.message}`;
  });
})();
