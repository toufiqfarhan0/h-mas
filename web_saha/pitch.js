(() => {
  "use strict";

  const slides = Array.from(document.querySelectorAll(".slide"));
  const counter = document.getElementById("slide-counter");
  const dotsWrap = document.getElementById("deck-dots");
  const prevBtn = document.getElementById("btn-prev");
  const nextBtn = document.getElementById("btn-next");
  let idx = 0;

  function pad(n) {
    return String(n).padStart(2, "0");
  }

  function renderDots() {
    dotsWrap.innerHTML = "";
    slides.forEach((_, n) => {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = n === idx ? "on" : "";
      btn.setAttribute("aria-label", `Slide ${n + 1}`);
      btn.addEventListener("click", () => go(n));
      li.appendChild(btn);
      dotsWrap.appendChild(li);
    });
  }

  function go(next) {
    idx = Math.max(0, Math.min(slides.length - 1, next));
    slides.forEach((s, n) => s.classList.toggle("active", n === idx));
    counter.textContent = `${pad(idx + 1)} / ${pad(slides.length)}`;
    prevBtn.disabled = idx === 0;
    nextBtn.disabled = idx === slides.length - 1;
    Array.from(dotsWrap.querySelectorAll("button")).forEach((b, n) => {
      b.classList.toggle("on", n === idx);
    });
    const hash = `#slide-${idx + 1}`;
    if (window.location.hash !== hash) history.replaceState(null, "", hash);
  }

  prevBtn.addEventListener("click", () => go(idx - 1));
  nextBtn.addEventListener("click", () => go(idx + 1));

  window.addEventListener("keydown", (e) => {
    if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA")) return;
    if (e.key === "ArrowRight" || e.key === " " || e.key === "Enter") {
      e.preventDefault();
      go(idx + 1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      go(idx - 1);
    }
  });

  window.addEventListener("hashchange", () => {
    const hm = /^#slide-(\d+)$/.exec(window.location.hash || "");
    if (hm) go(Number(hm[1]) - 1);
  });

  const m = /^#slide-(\d+)$/.exec(window.location.hash || "");
  if (m) {
    const start = Number(m[1]) - 1;
    if (start >= 0 && start < slides.length) idx = start;
  }
  renderDots();
  go(idx);
})();
