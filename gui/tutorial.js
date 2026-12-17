/* tutorial.js - shows TUTORIAL.md as a slide-in panel: lessons, "Load" buttons, prescaler calculator. */
const Tutorial = (() => {
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  let lessons = [], cur = 0, root = null, opts = null, intro = "";

  // ---------- tiny markdown renderer (headings, lists, tables, code, quotes, details) ----------
  function inline(t) {
    t = esc(t);
    t = t.replace(/`([^`]+)`/g, (m, c) => `<code>${c}</code>`);
    t = t.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, "$1<i>$2</i>");
    t = t.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (m, txt, href) => /^examples\/.*\.c$/.test(href)
      ? `<button class="tu-load" data-file="${href.slice(9)}">${txt}</button>`
      : `<a href="${href}" target="_blank">${txt}</a>`);
    return t;
  }
  function md(src) {
    const L = src.replace(/\r/g, "").split("\n"), out = [];
    let i = 0;
    while (i < L.length) {
      const l = L[i];
      if (/^```/.test(l)) { const buf = []; i++; while (i < L.length && !/^```/.test(L[i])) buf.push(L[i++]); i++;
        out.push(`<pre class="tu-code">${esc(buf.join("\n"))}</pre>`); continue; }
      let wm = l.match(/^<!--\s*widget:([\w:]+)\s*-->/);
      if (wm) { out.push(`<div class="tw" data-w="${wm[1]}"></div>`); i++; continue; }
      wm = l.match(/^<!--\s*check:(.*?)-->\s*$/);
      if (wm) { out.push(`<div class="tw-check" data-check="${esc(wm[1].trim())}"></div>`); i++; continue; }
      if (/^<!--\s*calc:prescaler\s*-->/.test(l)) { out.push(`<div class="tu-calc" data-calc="prescaler"></div>`); i++; continue; }
      if (/^<details>/.test(l)) { const m = l.match(/<summary>(.*?)<\/summary>/); out.push(`<details><summary>${inline(m ? m[1] : "Show")}</summary>`); i++; continue; }
      if (/^<\/details>/.test(l)) { out.push("</details>"); i++; continue; }
      if (/^#{1,4} /.test(l)) { const n = l.match(/^#+/)[0].length; out.push(`<h${n + 1}>${inline(l.slice(n + 1))}</h${n + 1}>`); i++; continue; }
      if (/^---\s*$/.test(l)) { i++; continue; }
      if (/^\|/.test(l)) { const rows = []; while (i < L.length && /^\|/.test(L[i])) rows.push(L[i++]);
        const cells = r => r.replace(/^\||\|\s*$/g, "").split(/(?<!\\)\|/).map(c => inline(c.trim().replace(/\\\|/g, "|")));
        out.push(`<table class="tu-t"><tr>${cells(rows[0]).map(c => `<th>${c}</th>`).join("")}</tr>${rows.slice(2).map(r => `<tr>${cells(r).map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</table>`); continue; }
      if (/^> /.test(l)) { const buf = []; while (i < L.length && /^> ?/.test(L[i])) buf.push(L[i++].replace(/^> ?/, ""));
        out.push(`<blockquote>${inline(buf.join(" "))}</blockquote>`); continue; }
      if (/^\s*[-*] /.test(l)) { const buf = []; while (i < L.length && /^\s*[-*] |^\s{2,}\S/.test(L[i])) {
          if (/^\s*[-*] /.test(L[i])) buf.push(L[i].replace(/^\s*[-*] /, "")); else buf[buf.length - 1] += " " + L[i].trim(); i++; }
        out.push(`<ul>${buf.map(b => `<li>${b.startsWith("[ ] ") ? `<label><input type="checkbox"> ${inline(b.slice(4))}</label>` : inline(b)}</li>`).join("")}</ul>`); continue; }
      if (/^\d+\. /.test(l)) { const buf = []; while (i < L.length && /^\d+\. |^\s{2,}\S/.test(L[i])) {
          if (/^\d+\. /.test(L[i])) buf.push(L[i].replace(/^\d+\. /, "")); else buf[buf.length - 1] += " " + L[i].trim(); i++; }
        out.push(`<ol>${buf.map(b => `<li>${inline(b)}</li>`).join("")}</ol>`); continue; }
      if (!l.trim()) { i++; continue; }
      const buf = []; while (i < L.length && L[i].trim() && !/^(#|```|\||> |\s*[-*] |\d+\. |<details|<\/details|<!--)/.test(L[i])) buf.push(L[i++]);
      out.push(`<p>${inline(buf.join(" "))}</p>`);
    }
    return out.join("\n");
  }

  // ---------- prescaler calculator ----------
  function calcHTML() {
    const clk = opts.timerClock ? opts.timerClock() : 10e6;
    return `<div class="tu-calc-in"><b>🧮 Prescaler calculator</b>
      <div class="tu-cr">Timer clock <input type="number" id="tcClk" value="${+(clk / 1e6).toFixed(3)}" step="any" style="width:80px"> MHz
        <span class="tu-mut">(${opts.timerClock ? "taken from your code" : "edit"})</span></div>
      <div class="tu-cr">PSC <input type="number" id="tcPsc" value="9999" style="width:90px"> ARR <input type="number" id="tcArr" value="299" style="width:90px">
        Pulse (CCR) <input type="number" id="tcCcr" value="" placeholder="PWM" style="width:80px"></div>
      <div class="tu-res" id="tcRes"></div>
      <div class="tu-cr">I want a period of <input type="number" id="tcWant" value="300" step="any" style="width:80px"> ms → <span id="tcSug"></span></div></div>`;
  }
  function calcUpdate(box) {
    const g = id => +box.querySelector(id).value, clk = g("#tcClk") * 1e6, psc = g("#tcPsc"), arr = g("#tcArr"), ccr = box.querySelector("#tcCcr").value;
    const cnt = clk / (psc + 1), upd = cnt / (arr + 1);
    const f = x => x >= 1e6 ? +(x / 1e6).toFixed(4) + " MHz" : x >= 1e3 ? +(x / 1e3).toFixed(4) + " kHz" : +x.toFixed(4) + " Hz";
    const t = s => s >= 1 ? +s.toFixed(4) + " s" : s >= 1e-3 ? +(s * 1e3).toFixed(4) + " ms" : +(s * 1e6).toFixed(3) + " µs";
    let h = `${f(clk)} / (${psc}+1) = <b>${f(cnt)}</b> counter (one count = ${t(1 / cnt)})<br>${f(cnt)} / (${arr}+1) = <b>${f(upd)}</b> → interrupt every <b>${t(1 / upd)}</b>`;
    if (psc > 65535) h += `<br><span class="tu-bad">PSC must be ≤ 65535</span>`;
    if (arr > 65535) h += `<br><span class="tu-bad">ARR > 65535 only allowed on TIM2 / TIM5 (32-bit)</span>`;
    if (ccr !== "") h += `<br>PWM duty = ${ccr} / (${arr}+1) = <b>${Math.min(100, +ccr / (arr + 1) * 100).toFixed(1)} %</b>, PWM frequency ${f(upd)}`;
    box.querySelector("#tcRes").innerHTML = h;
    const want = g("#tcWant") / 1000, sugs = [];
    for (const c of [1e6, 1e5, 1e4, 1e3, 100]) {
      const p = clk / c - 1, a = Math.round(want * c) - 1;
      if (Number.isInteger(Math.round(p * 1e6) / 1e6) && p >= 0 && p <= 65535 && a >= 1 && a <= 65535) sugs.push(`<button class="tu-sug" data-p="${Math.round(p)}" data-a="${a}">PSC ${Math.round(p)}, ARR ${a}</button>`);
    }
    box.querySelector("#tcSug").innerHTML = sugs.join(" ") || `<span class="tu-bad">no exact 16-bit combination — try another period</span>`;
    box.querySelectorAll(".tu-sug").forEach(b => b.onclick = () => { box.querySelector("#tcPsc").value = b.dataset.p; box.querySelector("#tcArr").value = b.dataset.a; calcUpdate(box); });
  }

  // ---------- panel ----------
  function render() {
    const L = lessons[cur];
    root.innerHTML = `<div class="tu-head"><b>📖 Tutorial</b>
        <select id="tuSel">${lessons.map((l, i) => `<option value="${i}" ${i === cur ? "selected" : ""}>${esc(l.title)}</option>`).join("")}</select>
        <span style="flex:1"></span><button id="tuPrev" ${cur ? "" : "disabled"}>◀</button><button id="tuNext" ${cur < lessons.length - 1 ? "" : "disabled"}>▶</button><button id="tuClose" title="Close">✕</button></div>
      <div class="tu-body">${cur === 0 && intro ? md(intro) : ""}${md(L.body)}</div>`;
    root.querySelector("#tuSel").onchange = e => { cur = +e.target.value; render(); };
    root.querySelector("#tuPrev").onclick = () => { cur--; render(); };
    root.querySelector("#tuNext").onclick = () => { cur++; render(); };
    root.querySelector("#tuClose").onclick = close;
    root.querySelectorAll(".tu-load").forEach(b => b.onclick = () => opts.load(b.dataset.file));
    root.querySelectorAll("[data-calc]").forEach(box => { box.innerHTML = calcHTML(); box.querySelectorAll("input").forEach(i => i.oninput = () => calcUpdate(box)); calcUpdate(box); });
    TutorialWidgets.mount(root);
    root.querySelector(".tu-body").scrollTop = 0;
    localStorage.setItem("tuLesson", cur);
  }
  async function open(o) {
    opts = o;
    if (!root) {
      root = document.createElement("div"); root.className = "tu-panel"; document.body.appendChild(root); css();
      const src = await (await fetch("/api/tutorial")).text();
      const parts = src.split(/\n(?=## )/);
      intro = parts[0].replace(/^# .*\n/, "");
      lessons = parts.slice(1).map(p => ({title: p.split("\n")[0].replace(/^## /, ""), body: p.split("\n").slice(1).join("\n")}));
      cur = Math.min(+(localStorage.getItem("tuLesson") || 0), lessons.length - 1);
    }
    root.style.display = "flex"; render();
  }
  function close() { if (root) root.style.display = "none"; TutorialWidgets.stop(); }
  function css() {
    const s = document.createElement("style");
    s.textContent = `
    .tu-panel { position:fixed; top:46px; right:0; bottom:0; width:min(860px, 56vw); background:#12151b; border-left:2px solid #2d6bb5; z-index:40;
      display:none; flex-direction:column; box-shadow:-10px 0 30px #0009; color:#e4e7ee; font:14px/1.55 "Segoe UI", sans-serif; }
    .tu-head { display:flex; gap:8px; align-items:center; padding:8px 12px; border-bottom:1px solid #262c37; background:#0f1218; }
    .tu-head select { max-width:330px; }
    .tu-body { flex:1; overflow:auto; padding:6px 20px 30px; }
    .tu-body h3 { color:#9cc8ff; margin:18px 0 6px; font-size:17px; } .tu-body h4 { color:#cfd6e4; margin:14px 0 4px; }
    .tu-body code { background:#0b0d11; border:1px solid #232a36; padding:0 4px; border-radius:4px; color:#ffd479; font-size:12.5px; }
    .tu-code { background:#0b0d11; border:1px solid #232a36; border-radius:6px; padding:8px 10px; font:12.5px/1.45 Consolas, monospace; color:#d4d8e0; overflow:auto; white-space:pre; }
    .tu-t { border-collapse:collapse; margin:6px 0 10px; font-size:13px; } .tu-t td, .tu-t th { border:1px solid #2a3140; padding:3px 8px; text-align:left; } .tu-t th { background:#181d27; color:#9aa3b2; }
    .tu-body blockquote { margin:8px 0; padding:6px 12px; border-left:3px solid #c9a227; background:#1d1a10; color:#e9dcb0; }
    .tu-body details { background:#151a22; border:1px solid #262c37; border-radius:6px; padding:6px 10px; margin:8px 0; }
    .tu-body summary { cursor:pointer; color:#9cc8ff; font-weight:600; }
    .tu-load { background:#1c6b3c; border:1px solid #2a8a50; color:#fff; border-radius:6px; padding:5px 12px; font:inherit; cursor:pointer; margin:4px 0; }
    .tu-load:hover { background:#21804a; }
    .tu-head button, .tu-sug { background:#222836; color:#e4e7ee; border:1px solid #2c3340; border-radius:6px; padding:3px 9px; cursor:pointer; font:inherit; }
    .tu-head select, .tu-calc input { background:#0b0d11; color:#e4e7ee; border:1px solid #2c3340; border-radius:5px; padding:3px 6px; font:inherit; }
    .tu-calc-in { background:#141a26; border:1px solid #2d6bb5; border-radius:8px; padding:10px 14px; margin:10px 0; }
    .tu-cr { margin:6px 0; } .tu-res { background:#0b0d11; border-radius:6px; padding:6px 10px; font:13px Consolas, monospace; line-height:1.7; }
    .tu-res b { color:#5aa9ff; } .tu-bad { color:#ff6b6b; } .tu-mut { color:#8b95a7; font-size:12px; }
    .tu-sug { font-size:12px; margin:2px; }`;
    s.textContent += TutorialWidgets.CSS;
    document.head.appendChild(s);
  }
  return {open, close};
})();
