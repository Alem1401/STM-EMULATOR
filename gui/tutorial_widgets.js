/* tutorial_widgets.js - interactive, animated demonstrations used inside the tutorial text. */
const TutorialWidgets = (() => {
  let gen = 0;                                  // bumps on every re-render -> old animation loops stop
  const loop = (fn) => { const my = gen; let last = performance.now();
    const step = now => { if (my !== gen) return; fn(now - last, now); last = now; requestAnimationFrame(step); }; requestAnimationFrame(step); };
  const f = x => x >= 1e6 ? +(x / 1e6).toFixed(3) + " MHz" : x >= 1e3 ? +(x / 1e3).toFixed(3) + " kHz" : +x.toFixed(3) + " Hz";
  const sel = (id, vals, cur) => `<select id="${id}">${vals.map(v => `<option ${v == cur ? "selected" : ""}>${v}</option>`).join("")}</select>`;

  // ---------------------------------------------------------------- clock tree
  function clocktree(box) {
    box.innerHTML = `<div class="tw-ctl">source ${sel("ckSrc", ["HSI 16 MHz", "HSE 25 MHz"], "HSI 16 MHz")}
      /M <input id="ckM" type="number" value="8" min="2" max="63"> ×N <input id="ckN" type="number" value="80" min="50" max="432">
      /P ${sel("ckP", [2, 4, 6, 8], 2)} AHB /${sel("ckA", [1, 2, 4, 8, 16, 64], 8)} APB1 /${sel("ck1", [1, 2, 4, 8, 16], 1)}</div>
      <svg viewBox="0 0 760 150" class="tw-svg" id="ckSvg"></svg><div class="tw-note" id="ckNote"></div>`;
    const svg = box.querySelector("#ckSvg"), stages = ["src", "in", "vco", "sys", "hclk", "pclk", "tim"];
    const names = {src: "oscillator", in: "PLL input", vco: "VCO", sys: "SYSCLK", hclk: "HCLK (CPU)", pclk: "PCLK1 (APB1)", tim: "TIM2-5 clock"};
    const ops = ["/M", "×N", "/P", "/AHB", "/APB1", "×1 or ×2"];
    let h = "";
    stages.forEach((s, i) => { const x = 10 + i * 108;
      h += `<rect x="${x}" y="40" width="88" height="52" rx="8" class="tw-box" id="b_${s}"/><text x="${x + 44}" y="60" class="tw-t1">${names[s]}</text><text x="${x + 44}" y="80" class="tw-t2" id="v_${s}"></text>`;
      if (i < stages.length - 1) h += `<line x1="${x + 88}" y1="66" x2="${x + 108}" y2="66" class="tw-flow" id="l_${i}"/><text x="${x + 98}" y="34" class="tw-op">${ops[i]}</text>`; });
    svg.innerHTML = h;
    const calc = () => {
      const src = box.querySelector("#ckSrc").value.startsWith("HSE") ? 25e6 : 16e6, M = +box.querySelector("#ckM").value, N = +box.querySelector("#ckN").value;
      const P = +box.querySelector("#ckP").value, A = +box.querySelector("#ckA").value, A1 = +box.querySelector("#ck1").value;
      const v = {src, in: src / M, vco: src / M * N}; v.sys = v.vco / P; v.hclk = v.sys / A; v.pclk = v.hclk / A1; v.tim = A1 === 1 ? v.pclk : 2 * v.pclk;
      const bad = {in: v.in < 0.95e6 || v.in > 2.1e6, vco: v.vco < 100e6 || v.vco > 432e6, sys: v.sys > 84e6, pclk: v.pclk > 42e6};
      for (const s of stages) { box.querySelector("#v_" + s).textContent = f(v[s]); box.querySelector("#b_" + s).classList.toggle("bad", !!bad[s]); }
      const notes = [];
      if (bad.in) notes.push("PLL input must be 1–2 MHz → change M"); if (bad.vco) notes.push("VCO must be 100–432 MHz → change N");
      if (bad.sys) notes.push("SYSCLK above 84 MHz is not allowed"); if (bad.pclk) notes.push("APB1 above 42 MHz is not allowed → APB1 /2");
      box.querySelector("#ckNote").innerHTML = notes.length ? "⚠ " + notes.join(" · ") :
        `${f(src)} / ${M} × ${N} / ${P} = <b>${f(v.sys)}</b> → /${A} = <b>${f(v.hclk)}</b> CPU → timers <b>${f(v.tim)}</b>${A1 !== 1 ? " (×2 because APB1 /" + A1 + ")" : ""}`;
      box._v = v;
    };
    box.querySelectorAll("input,select").forEach(e => e.oninput = calc); calc();
    let off = 0;
    loop(dt => { off += dt;
      ["src", "in", "vco", "sys", "hclk", "pclk"].forEach((s, i) => { const l = box.querySelector("#l_" + i); if (!l || !box._v) return;
        const speed = 6 + 10 * Math.log10(1 + box._v[s] / 1e6); l.style.strokeDashoffset = -(off * speed / 1000) % 1000; }); });
  }

  // ---------------------------------------------------------------- timer: prescaler + counter
  function timer(box) {
    box.innerHTML = `<div class="tw-ctl">PSC <input id="tmP" type="number" value="3" min="0" max="9"> ARR <input id="tmA" type="number" value="7" min="1" max="19">
      speed ${sel("tmS", ["slow", "normal", "fast"], "normal")} <button id="tmGo">⏸ pause</button></div>
      <svg viewBox="0 0 760 190" class="tw-svg" id="tmSvg"></svg><div class="tw-note" id="tmNote"></div>`;
    const svg = box.querySelector("#tmSvg");
    let clock = 0, pre = 0, cnt = 0, led = 0, acc = 0, run = true, flash = 0, updates = 0;
    const draw = () => {
      const P = Math.max(0, Math.min(9, +box.querySelector("#tmP").value)), A = Math.max(1, Math.min(19, +box.querySelector("#tmA").value));
      let h = `<text x="10" y="22" class="tw-lbl">timer clock</text><circle cx="120" cy="18" r="9" class="${clock % 2 ? "tw-on" : "tw-off"}"/>
        <text x="140" y="22" class="tw-small">pulse #${clock}</text>
        <text x="10" y="62" class="tw-lbl">prescaler ÷${P + 1}</text>`;
      for (let i = 0; i <= P; i++) h += `<rect x="${150 + i * 26}" y="48" width="20" height="20" rx="4" class="${i < pre ? "tw-fill" : "tw-cell"}"/>`;
      h += `<text x="${165 + (P + 1) * 26}" y="62" class="tw-small">counter advances once every ${P + 1} pulses</text>
        <text x="10" y="108" class="tw-lbl">counter 0…ARR</text>`;
      for (let i = 0; i <= A; i++) h += `<rect x="${150 + i * 28}" y="92" width="24" height="24" rx="4" class="${i <= cnt ? "tw-fill2" : "tw-cell"}"/><text x="${162 + i * 28}" y="109" class="tw-num">${i}</text>`;
      h += `<text x="10" y="160" class="tw-lbl">update event</text><rect x="150" y="142" width="250" height="28" rx="6" class="${flash > 0 ? "tw-flash" : "tw-cell"}"/>
        <text x="275" y="161" class="tw-num">${flash > 0 ? "⚡ interrupt → callback" : "waiting for the wrap"}</text>
        <text x="440" y="161" class="tw-lbl">LED</text><circle cx="490" cy="156" r="13" class="${led ? "tw-led" : "tw-off"}"/>
        <text x="515" y="161" class="tw-small">updates: ${updates}</text>`;
      svg.innerHTML = h;
      box.querySelector("#tmNote").innerHTML = `One update every (PSC+1)×(ARR+1) = ${P + 1}×${A + 1} = <b>${(P + 1) * (A + 1)}</b> clock pulses.
        With a real 10 MHz timer clock and PSC = 9999, ARR = 299 that is 3 000 000 pulses = <b>300 ms</b>.`;
      return [P, A];
    };
    box.querySelector("#tmGo").onclick = e => { run = !run; e.target.textContent = run ? "⏸ pause" : "▶ play"; };
    box.querySelectorAll("input").forEach(i => i.oninput = () => { pre = 0; cnt = 0; draw(); });
    draw();
    loop(dt => { if (!run) return; const per = {slow: 420, normal: 170, fast: 45}[box.querySelector("#tmS").value]; acc += dt; if (flash > 0) flash -= dt;
      let P = +box.querySelector("#tmP").value, A = +box.querySelector("#tmA").value;
      while (acc >= per) { acc -= per; clock++; pre++;
        if (pre > P) { pre = 0; cnt++; if (cnt > A) { cnt = 0; led ^= 1; flash = 500; updates++; } } }
      draw(); });
  }

  // ---------------------------------------------------------------- PWM
  function pwm(box) {
    box.innerHTML = `<div class="tw-ctl">duty <input id="pwD" type="range" min="0" max="100" value="25" style="width:220px"> <b id="pwV"></b>
      <span class="tw-small">ARR = 999 · CCR = <b id="pwC"></b></span> <span class="tw-small">LED</span> <span class="tw-ledbig" id="pwL"></span></div>
      <canvas id="pwCv" class="tw-cv" height="170"></canvas><div class="tw-note">Top: the counter ramps 0 → ARR and wraps. While it is <b>below CCR</b> (dashed line) the pin is HIGH, above it LOW.</div>`;
    const cv = box.querySelector("#pwCv"), ctx = cv.getContext("2d"); let t0 = 0;
    loop(dt => { t0 += dt;
      const d = +box.querySelector("#pwD").value / 100, W = cv.clientWidth, H = 170; cv.width = W * devicePixelRatio; cv.height = H * devicePixelRatio;
      ctx.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0); ctx.clearRect(0, 0, W, H);
      box.querySelector("#pwV").textContent = Math.round(d * 100) + " %"; box.querySelector("#pwC").textContent = Math.round(d * 1000);
      const L = box.querySelector("#pwL"); L.style.background = `rgba(255,213,74,${0.12 + 0.88 * d})`; L.style.boxShadow = `0 0 ${4 + 22 * d}px rgba(255,213,74,${d})`;
      const per = 160, shift = (t0 / 18) % per;
      ctx.strokeStyle = "#5aa9ff"; ctx.lineWidth = 2; ctx.beginPath();
      for (let x = 0; x <= W; x++) { const ph = ((x + shift) % per) / per, y = 90 - ph * 75; if (x === 0 || ((x + shift) % per) < 1) ctx.moveTo(x, y); else ctx.lineTo(x, y); }
      ctx.stroke();
      ctx.setLineDash([6, 5]); ctx.strokeStyle = "#ffd54a"; ctx.beginPath(); ctx.moveTo(0, 90 - d * 75); ctx.lineTo(W, 90 - d * 75); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = "#8b95a7"; ctx.font = "11px Segoe UI"; ctx.fillText("counter", 4, 12); ctx.fillText("CCR", W - 30, 86 - d * 75); ctx.fillText("pin", 4, 112);
      ctx.strokeStyle = "#ffd54a"; ctx.beginPath();
      for (let x = 0; x <= W; x++) { const ph = ((x + shift) % per) / per, y = ph < d ? 120 : 160; if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); }
      ctx.stroke(); });
  }

  // ---------------------------------------------------------------- pin bit masks
  function bits(box) {
    box.innerHTML = `<div class="tw-ctl">value <input id="btN" type="number" value="3" min="0" max="65535" style="width:90px"> <span class="tw-small">or click the pins</span></div>
      <div class="tw-bits" id="btRow"></div><div class="tw-note" id="btNote"></div>`;
    const row = box.querySelector("#btRow"), inp = box.querySelector("#btN");
    const show = () => { const v = (+inp.value) & 0xFFFF; let h = "";
      for (let b = 15; b >= 0; b--) h += `<div class="tw-bit ${v >> b & 1 ? "on" : ""}" data-b="${b}"><span>PA${b}</span><b>${v >> b & 1}</b><small>${1 << b}</small></div>`;
      row.innerHTML = h;
      const pins = [...Array(16).keys()].filter(b => v >> b & 1);
      box.querySelector("#btNote").innerHTML = `${v} = 0x${v.toString(16).toUpperCase()} = 0b${v.toString(2)} → selects <b>${pins.map(b => "PA" + b).join(", ") || "no pin"}</b>
        ${pins.length ? `<br>The same written with names: <code>${pins.map(b => "GPIO_PIN_" + b).join(" | ")}</code>` : ""}`;
      row.querySelectorAll("[data-b]").forEach(d => d.onclick = () => { inp.value = v ^ (1 << +d.dataset.b); show(); }); };
    inp.oninput = show; show();
  }

  // ---------------------------------------------------------------- FreeRTOS timeline
  function simulate(kind) {
    const T = 2000, lanes = [], seg = (lane, t0, t1, st, label) => lanes.push({lane, t0, t1, st, label}), marks = [], leds = {};
    const led = (pin, t0, t1) => (leds[pin] = leds[pin] || []).push([t0, t1]);
    if (kind === "delay") {
      for (const [name, pin, per] of [["task1", "PA1", 200], ["task2", "PA2", 500]]) {
        let on = false, start = 0;
        for (let t = 0; t < T; t += per) { seg(name, t, t + 3, "run"); seg(name, t + 3, t + per, "blk", "vTaskDelay(" + per + " ms)");
          if (!on) start = t; else led(pin, start, t); on = !on; }
        if (on) led(pin, start, T);
      }
      return {lanes, marks, leds, rows: ["task1", "task2"], pins: ["PA1", "PA2"], T};
    }
    if (kind === "notify") {
      const st = {task1: {free: 0}, task2: {free: 0}}; seg("task1", 0, 300, "wait", "ulTaskNotifyTake"); seg("task2", 0, 300, "wait", "ulTaskNotifyTake");
      let turn = 1, last = {task1: 0, task2: 0};
      for (let t = 300; t < T; t += 300) { marks.push([t, "TIM3 ISR"]); const name = turn === 1 ? "task1" : "task2", pin = turn === 1 ? "PA3" : "PA4";
        seg(name, last[name], t, "wait", "ulTaskNotifyTake"); seg(name, t, t + 3, "run"); seg(name, t + 3, t + 500, "blk", "vTaskDelay(500 ms)"); seg(name, t + 500, t + 503, "run");
        led(pin, t, Math.min(T, t + 500)); last[name] = t + 503; turn = turn === 1 ? 2 : 1; }
      for (const n of ["task1", "task2"]) if (last[n] < T) seg(n, last[n], T, "wait", "ulTaskNotifyTake");
      return {lanes, marks, leds, rows: ["task1", "task2"], pins: ["PA3", "PA4"], T};
    }
    if (kind === "mutex") {
      const pat = {task1: [500, 100], task2: [100, 400]}, want = {task1: 0, task2: 0}, owner = [];
      let free = 0, who = "task1", t = 0, other = n => n === "task1" ? "task2" : "task1", lastEnd = {task1: 0, task2: 0};
      while (t < T) {
        const n = who, [on, off] = pat[n], start = Math.max(free, want[n]);
        if (start > lastEnd[n]) seg(n, lastEnd[n], start, want[n] < start ? "key" : "blk", "waiting for the mutex");
        seg(n, start, start + 3, "run"); seg(n, start + 3, start + on + off, "blk", "holds the mutex (vTaskDelay)");
        led("PA2", start, Math.min(T, start + on)); owner.push([start, start + on + off, n]);
        const give = start + on + off; seg(n, give, give + 50, "blk", "vTaskDelay(50 ms)"); want[n] = give + 50; lastEnd[n] = give + 50; free = give;
        if (want[other(n)] <= give || true) who = other(n); t = give;
      }
      for (const n of ["task1", "task2"]) if (lastEnd[n] < T) seg(n, lastEnd[n], T, "key", "waiting for the mutex");
      return {lanes, marks, leds, rows: ["task1", "task2"], pins: ["PA2"], owner, T};
    }
    if (kind === "sem") {
      let last = 0, on = false, start = 0;
      for (let t = 300; t < T; t += 300) { marks.push([t, "GiveFromISR"]); seg("task1", last, t, "wait", "xSemaphoreTake"); seg("task1", t, t + 3, "run"); last = t + 3;
        if (!on) start = t; else led("PA3", start, t); on = !on; }
      seg("task1", last, T, "wait", "xSemaphoreTake"); if (on) led("PA3", start, T);
      return {lanes, marks, leds, rows: ["task1"], pins: ["PA3"], T};
    }
  }
  function sched(box, kind) {
    const S = simulate(kind);
    box.innerHTML = `<div class="tw-ctl"><button id="scGo">⏸ pause</button> speed ${sel("scSp", ["0.25×", "0.5×", "1×"], "0.25×")}
      <span class="tw-legend"><i class="run"></i>running <i class="blk"></i>blocked (delay) <i class="wait"></i>waiting for an event${kind === "mutex" ? ' <i class="key"></i>waiting for the mutex' : ""}</span>
      <span id="scLeds"></span></div><svg class="tw-svg" id="scSvg"></svg><div class="tw-note" id="scNote"></div>`;
    const svg = box.querySelector("#scSvg"), rows = [...(S.marks.length ? ["ISR"] : []), ...S.rows, ...(S.owner ? ["mutex"] : []), ...S.pins];
    const W = 760, L = 70, R = W - 10, rowH = 26, H = rows.length * rowH + 24, X = t => L + t / S.T * (R - L);
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    let h = "";
    rows.forEach((r, i) => { const y = 6 + i * rowH; h += `<text x="4" y="${y + 15}" class="tw-lbl">${r}</text><line x1="${L}" y1="${y + rowH - 3}" x2="${R}" y2="${y + rowH - 3}" class="tw-grid"/>`; });
    for (let t = 0; t <= S.T; t += 250) h += `<text x="${X(t)}" y="${H - 4}" class="tw-tick">${t}</text>`;
    const yOf = r => 6 + rows.indexOf(r) * rowH;
    for (const [t, lab] of S.marks) h += `<line x1="${X(t)}" y1="${yOf("ISR") + 2}" x2="${X(t)}" y2="${yOf("ISR") + 20}" class="tw-isr"/><text x="${X(t) + 3}" y="${yOf("ISR") + 14}" class="tw-tiny">⚡</text>`;
    for (const s of S.lanes) h += `<rect x="${X(s.t0)}" y="${yOf(s.lane) + 4}" width="${Math.max(3, X(s.t1) - X(s.t0))}" height="16" class="tw-st ${s.st}"><title>${s.lane}: ${s.label || "running"} (${s.t0}–${s.t1} ms)</title></rect>`;
    if (S.owner) for (const [a, b, n] of S.owner) h += `<rect x="${X(a)}" y="${yOf("mutex") + 4}" width="${X(Math.min(b, S.T)) - X(a)}" height="16" class="tw-st own"/><text x="${X(a) + 4}" y="${yOf("mutex") + 16}" class="tw-tiny">🔑 ${n}</text>`;
    for (const p of S.pins) for (const [a, b] of S.leds[p] || []) h += `<rect x="${X(a)}" y="${yOf(p) + 4}" width="${X(b) - X(a)}" height="16" class="tw-st led"/>`;
    h += `<line id="scHead" x1="${L}" y1="0" x2="${L}" y2="${H - 16}" class="tw-head"/>`;
    svg.innerHTML = h;
    let t = 0, run = true;
    box.querySelector("#scGo").onclick = e => { run = !run; e.target.textContent = run ? "⏸ pause" : "▶ play"; };
    svg.onclick = e => { const r = svg.getBoundingClientRect(), x = (e.clientX - r.left) / r.width * W; t = Math.max(0, Math.min(S.T, (x - L) / (R - L) * S.T)); };
    loop(dt => { if (run) t = (t + dt * parseFloat(box.querySelector("#scSp").value)) % S.T;
      const hd = box.querySelector("#scHead"); hd.setAttribute("x1", X(t)); hd.setAttribute("x2", X(t));
      box.querySelector("#scLeds").innerHTML = S.pins.map(p => { const on = (S.leds[p] || []).some(([a, b]) => t >= a && t < b);
        return `<span class="tw-pinled ${on ? "on" : ""}">${p}</span>`; }).join("");
      const now = S.rows.map(r => { const s = S.lanes.find(s => s.lane === r && t >= s.t0 && t < s.t1); return `<b>${r}</b>: ${s ? (s.st === "run" ? "running" : s.label) : "—"}`; });
      box.querySelector("#scNote").innerHTML = `t = ${Math.round(t)} ms · ` + now.join(" · ") + ` <span class="tw-small">(click the timeline to jump)</span>`; });
  }

  // ---------------------------------------------------------------- check-yourself questions
  const esc = t => String(t).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  function check(box, spec) {
    const [qpart, expl] = spec.split(/\s->\s/); const parts = qpart.split(/\s\|\s/), q = parts.shift();
    const opts = parts.map(p => ({t: p.replace(/^\*/, "").trim(), ok: p.trim().startsWith("*")}));
    box.innerHTML = `<div class="tw-q">🤔 ${esc(q)}</div>${opts.map((o, i) => `<button class="tw-opt" data-i="${i}">${esc(o.t)}</button>`).join("")}<div class="tw-ans"></div>`;
    box.querySelectorAll(".tw-opt").forEach(b => b.onclick = () => {
      const o = opts[+b.dataset.i]; box.querySelectorAll(".tw-opt").forEach((x, i) => x.classList.toggle("right", opts[i].ok && o.ok));
      b.classList.add(o.ok ? "right" : "wrong");
      box.querySelector(".tw-ans").innerHTML = (o.ok ? "✓ Exactly. " : "Not quite — have another look. ") + (o.ok ? esc(expl || "") : "");
      if (!o.ok) setTimeout(() => b.classList.remove("wrong"), 900); });
  }

  function mount(root) {
    gen++;
    root.querySelectorAll("[data-w]").forEach(box => {
      const [w, arg] = box.dataset.w.split(":");
      ({clocktree, timer, pwm, bits, sched}[w] || (() => {}))(box, arg);
    });
    root.querySelectorAll("[data-check]").forEach(box => check(box, box.dataset.check));
  }
  function stop() { gen++; }
  const CSS = `
  .tw { background:#141a26; border:1px solid #2a3550; border-radius:10px; padding:10px 12px; margin:12px 0; }
  .tw-ctl { display:flex; gap:8px; align-items:center; flex-wrap:wrap; font-size:13px; margin-bottom:6px; }
  .tw-ctl input[type=number] { width:56px; } .tw-ctl input, .tw-ctl select { background:#0b0d11; color:#e4e7ee; border:1px solid #2c3340; border-radius:5px; padding:2px 5px; font:inherit; }
  .tw-ctl button { background:#222836; color:#e4e7ee; border:1px solid #2c3340; border-radius:6px; padding:2px 9px; cursor:pointer; font:inherit; }
  .tw-svg { width:100%; display:block; } .tw-cv { width:100%; display:block; background:#0b0d11; border-radius:6px; }
  .tw-note { font-size:13px; color:#b9c2d0; margin-top:6px; } .tw-note b { color:#5aa9ff; } .tw-small { color:#8b95a7; font-size:12px; }
  .tw-box { fill:#10151f; stroke:#2d6bb5; stroke-width:1.5; } .tw-box.bad { stroke:#ff5c5c; fill:#2a1212; }
  .tw-t1 { fill:#9aa3b2; font-size:11px; text-anchor:middle; } .tw-t2 { fill:#5aa9ff; font:600 13px Consolas, monospace; text-anchor:middle; }
  .tw-op { fill:#ffd479; font-size:11px; text-anchor:middle; }
  .tw-flow { stroke:#5aa9ff; stroke-width:3; stroke-dasharray:4 7; }
  .tw-lbl { fill:#cfd6e4; font-size:12px; } .tw-small, .tw-tick { fill:#8b95a7; font-size:11px; } .tw-tiny { fill:#e4e7ee; font-size:10px; }
  .tw-num { fill:#e4e7ee; font:11px Consolas, monospace; text-anchor:middle; }
  .tw-cell { fill:#1c2230; stroke:#2c3340; } .tw-fill { fill:#c58bff; } .tw-fill2 { fill:#2d6bb5; } .tw-flash { fill:#ffd54a; }
  .tw-on { fill:#5aa9ff; } .tw-off { fill:#262c37; } .tw-led { fill:#ffd54a; filter:drop-shadow(0 0 6px #ffd54a); }
  .tw-ledbig { display:inline-block; width:22px; height:22px; border-radius:50%; border:1px solid #444; vertical-align:middle; }
  .tw-bits { display:flex; gap:3px; flex-wrap:wrap; }
  .tw-bit { width:40px; text-align:center; border:1px solid #2c3340; border-radius:6px; padding:3px 0; cursor:pointer; background:#10151f; font-size:11px; color:#8b95a7; display:flex; flex-direction:column; }
  .tw-bit b { color:#e4e7ee; font-size:15px; } .tw-bit.on { background:#3a3010; border-color:#ffd54a; } .tw-bit.on b { color:#ffd54a; }
  .tw-grid { stroke:#1c2230; } .tw-isr { stroke:#ffd54a; stroke-width:2; } .tw-head { stroke:#ff5c8a; stroke-width:2; }
  .tw-st.run { fill:#33e06b; } .tw-st.blk { fill:#3a4150; } .tw-st.wait { fill:#2d4f80; } .tw-st.key { fill:#a8662a; } .tw-st.own { fill:#5b4a14; } .tw-st.led { fill:#ffd54a; }
  .tw-legend { font-size:12px; color:#8b95a7; } .tw-legend i { display:inline-block; width:12px; height:10px; margin:0 3px 0 8px; border-radius:2px; vertical-align:-1px; }
  .tw-legend i.run { background:#33e06b; } .tw-legend i.blk { background:#3a4150; } .tw-legend i.wait { background:#2d4f80; } .tw-legend i.key { background:#a8662a; }
  .tw-pinled { display:inline-block; padding:1px 7px; margin-left:4px; border-radius:10px; background:#262c37; color:#8b95a7; font-size:12px; }
  .tw-pinled.on { background:#ffd54a; color:#000; box-shadow:0 0 10px #ffd54a; }
  .tw-check { background:#151b26; border-left:3px solid #5aa9ff; border-radius:6px; padding:8px 12px; margin:12px 0; }
  .tw-q { font-weight:600; margin-bottom:6px; }
  .tw-opt { display:block; width:100%; text-align:left; background:#1b2130; color:#e4e7ee; border:1px solid #2c3340; border-radius:6px; padding:6px 10px; margin:4px 0; cursor:pointer; font:inherit; }
  .tw-opt:hover { border-color:#5aa9ff; } .tw-opt.right { background:#173d2a; border-color:#33e06b; } .tw-opt.wrong { background:#3d1717; border-color:#ff5c5c; }
  .tw-ans { margin-top:4px; font-size:13px; color:#b9c2d0; }`;
  return {mount, stop, CSS};
})();
