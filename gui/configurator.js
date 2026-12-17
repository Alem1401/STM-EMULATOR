/* configurator.js - CubeMX-like project configurator for the STM32F401CCU6 (Blackpill).
   Pinout, clock tree, timers, UART and FreeRTOS -> POST /api/projgen -> main.c, main.h, stm32f4xx_hal_msp.c */
const Configurator = (() => {
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const LEFT = ["VBAT","PC13","PC14","PC15","PH0","PH1","NRST","VSSA","VDDA","PA0","PA1","PA2"];
  const BOTTOM = ["PA3","PA4","PA5","PA6","PA7","PB0","PB1","PB2","PB10","VCAP1","VSS","VDD"];
  const RIGHT = ["PB12","PB13","PB14","PB15","PA8","PA9","PA10","PA11","PA12","PA13","VSS","VDD"];
  const TOP = ["PA14","PA15","PB3","PB4","PB5","PB6","PB7","BOOT0","PB8","PB9","VSS","VDD"];
  const TIM_CH = {TIM1: {1: ["PA8"], 2: ["PA9"], 3: ["PA10"], 4: ["PA11"]}, TIM2: {1: ["PA0", "PA5", "PA15"], 2: ["PA1", "PB3"], 3: ["PA2", "PB10"], 4: ["PA3"]},
    TIM3: {1: ["PA6", "PB4"], 2: ["PA7", "PB5"], 3: ["PB0"], 4: ["PB1"]}, TIM4: {1: ["PB6"], 2: ["PB7"], 3: ["PB8"], 4: ["PB9"]},
    TIM5: {1: ["PA0"], 2: ["PA1"], 3: ["PA2"], 4: ["PA3"]}, TIM9: {1: ["PA2"], 2: ["PA3"]}, TIM10: {1: ["PB8"]}, TIM11: {1: ["PB9"]}};
  const UART_PINS = {USART1: {TX: ["PA9", "PB6"], RX: ["PA10", "PB7"]}, USART2: {TX: ["PA2"], RX: ["PA3"]}, USART6: {TX: ["PA11"], RX: ["PA12"]}};
  const APB2 = new Set(["TIM1", "TIM9", "TIM10", "TIM11"]);
  const TIM32 = new Set(["TIM2", "TIM5"]);
  const PRIOS = ["osPriorityIdle", "osPriorityLow", "osPriorityBelowNormal", "osPriorityNormal", "osPriorityAboveNormal", "osPriorityHigh", "osPriorityRealtime"];
  const DEF = () => ({name: "MyProject", debug_swd: true,
    clock: {sysclk_source: "HSI", pll_source: "HSI", pllm: 16, plln: 336, pllp: 4, pllq: 7, ahb: 1, apb1: 1, apb2: 1},
    pins: {}, timers: {}, uarts: {},
    freertos: {enabled: false, tasks: [{name: "defaultTask", entry: "StartDefaultTask", priority: "osPriorityNormal", stack: 128}], semaphores: [], mutexes: [], queues: []},
    extras: {start_calls: true}});
  let C = null, tab = "pinout", opts = null, root = null, pinMenu = null;

  // ---------------- helpers ----------------
  const afPins = () => { const m = {}; for (const [p, v] of Object.entries(C.pins)) if (v.mode === "af") m[v.af] = p; return m; };
  function afOptions(pin) {
    const out = [];
    for (const [t, chs] of Object.entries(TIM_CH)) for (const [ch, pins] of Object.entries(chs)) if (pins.includes(pin)) out.push(`${t}_CH${ch}`);
    for (const [u, sig] of Object.entries(UART_PINS)) for (const [s, pins] of Object.entries(sig)) if (pins.includes(pin)) out.push(`${u}_${s}`);
    return out;
  }
  function clocks() {
    const c = C.clock, src = c.pll_source === "HSE" ? 25e6 : 16e6;
    const vin = src / c.pllm, vco = vin * c.plln, pll = vco / c.pllp, q48 = vco / c.pllq;
    const sys = c.sysclk_source === "PLL" ? pll : c.sysclk_source === "HSE" ? 25e6 : 16e6;
    const hclk = sys / c.ahb, p1 = hclk / c.apb1, p2 = hclk / c.apb2;
    const errs = [];
    if (c.sysclk_source === "PLL") {
      if (vin < 0.95e6 || vin > 2.1e6) errs.push(`PLL input ${(vin / 1e6).toFixed(2)} MHz must be 1–2 MHz (change /M; 2 MHz recommended)`);
      if (vco < 100e6 || vco > 432e6) errs.push(`VCO ${(vco / 1e6).toFixed(0)} MHz must be 100–432 MHz (change ×N)`);
    }
    if (sys > 84e6) errs.push(`SYSCLK ${(sys / 1e6).toFixed(1)} MHz > 84 MHz (STM32F401 maximum)`);
    if (p1 > 42e6) errs.push(`APB1 ${(p1 / 1e6).toFixed(1)} MHz > 42 MHz — set APB1 prescaler to /2`);
    if (p2 > 84e6) errs.push(`APB2 ${(p2 / 1e6).toFixed(1)} MHz > 84 MHz`);
    return {vin, vco, pll, q48, sys, hclk, p1, p2, t1: c.apb1 === 1 ? p1 : 2 * p1, t2: c.apb2 === 1 ? p2 : 2 * p2, errs};
  }
  const mhz = f => (f >= 1e6 ? +(f / 1e6).toFixed(3) + " MHz" : f >= 1e3 ? +(f / 1e3).toFixed(3) + " kHz" : +f.toFixed(3) + " Hz");
  const timClk = t => APB2.has(t) ? clocks().t2 : clocks().t1;
  const fmtT = s => s >= 1 ? +s.toFixed(4) + " s" : s >= 1e-3 ? +(s * 1e3).toFixed(4) + " ms" : +(s * 1e6).toFixed(3) + " µs";
  function pinUse(pin) {
    const v = C.pins[pin];
    if (pin === "PA13" || pin === "PA14") return C.debug_swd ? {label: pin === "PA13" ? "SYS_JTMS-SWDIO" : "SYS_JTCK-SWCLK", col: "#3b7a3b"} : null;
    if ((pin === "PH0" || pin === "PH1") && (C.clock.sysclk_source === "HSE" || (C.clock.sysclk_source === "PLL" && C.clock.pll_source === "HSE")))
      return {label: pin === "PH0" ? "RCC_OSC_IN" : "RCC_OSC_OUT", col: "#3b7a3b"};
    if (!v) return null;
    const lab = v.label ? ` [${v.label}]` : "";
    if (v.mode === "output") return {label: "GPIO_Output" + lab, col: "#c9a227"};
    if (v.mode === "input") return {label: "GPIO_Input" + lab, col: "#2f9d73"};
    if (v.mode.startsWith("exti")) return {label: `GPIO_EXTI${pin.slice(2)}` + lab, col: "#2f9d73"};
    if (v.mode === "analog") return {label: "GPIO_Analog" + lab, col: "#6a6ab0"};
    if (v.mode === "af") return {label: v.af + lab, col: "#9a5bd6"};
    return null;
  }

  // ---------------- rendering ----------------
  function chipSVG() {
    const C0 = 150, C1 = 410, PITCH = (C1 - C0) / 12, PL = 22, PW = 14;
    let h = `<svg viewBox="0 0 560 560" class="cf-chip"><rect x="${C0}" y="${C0}" width="${C1 - C0}" height="${C1 - C0}" rx="6" fill="#30343c" stroke="#555"/>
      <circle cx="${C0 + 16}" cy="${C0 + 16}" r="5" fill="#222"/>
      <text x="280" y="270" fill="#cfd3da" font-size="24" font-weight="700" text-anchor="middle">STM32F401CCUx</text>
      <text x="280" y="296" fill="#9aa3b2" font-size="15" font-style="italic" text-anchor="middle">UFQFPN48</text>`;
    const place = (name, side, i) => {
      let x, y, w, hh, tx, ty, anchor, rot = 0; const off = C0 + PITCH * i + (PITCH - PW) / 2;
      if (side === "L") { x = C0 - PL; y = off; w = PL; hh = PW; tx = C0 - PL - 6; ty = y + PW / 2; anchor = "end"; }
      if (side === "B") { x = off; y = C1; w = PW; hh = PL; tx = x + PW / 2; ty = C1 + PL + 6; anchor = "end"; rot = -90; }
      if (side === "R") { x = C1; y = C1 - PITCH * (i + 1) + (PITCH - PW) / 2; w = PL; hh = PW; tx = C1 + PL + 6; ty = y + PW / 2; anchor = "start"; }
      if (side === "T") { x = C1 - PITCH * (i + 1) + (PITCH - PW) / 2; y = C0 - PL; w = PW; hh = PL; tx = x + PW / 2; ty = C0 - PL - 6; anchor = "start"; rot = -90; }
      const io = /^P[A-H]\d+$/.test(name), use = io && pinUse(name);
      const lx = side === "L" ? x + 2 : side === "R" ? x + 4 : x + PW / 2, ly = y + hh / 2;
      h += `<g class="${io ? "cf-pin" : ""}" ${io ? `data-pin="${name}"` : ""}><rect x="${x}" y="${y}" width="${w}" height="${hh}" rx="2" fill="${use ? use.col : io ? "#4a4f5a" : /NRST|BOOT0/.test(name) ? "#6b6b2a" : "#3c3a30"}" stroke="#666"/>
        <text x="${lx}" y="${ly}" fill="#e8ebf0" font-size="8.5" text-anchor="${side === "L" || side === "R" ? "start" : "middle"}" dominant-baseline="middle" ${side === "B" || side === "T" ? `transform="rotate(-90 ${lx} ${ly})"` : ""} pointer-events="none">${name}</text>
        ${use ? `<text x="${tx}" y="${ty}" fill="${use.col}" font-size="11" font-weight="600" text-anchor="${anchor}" dominant-baseline="middle" ${rot ? `transform="rotate(${rot} ${tx} ${ty})"` : ""}>${esc(use.label)}</text>` : ""}</g>`;
    };
    LEFT.forEach((n, i) => place(n, "L", i)); BOTTOM.forEach((n, i) => place(n, "B", i)); RIGHT.forEach((n, i) => place(n, "R", i)); TOP.forEach((n, i) => place(n, "T", i));
    return h + `</svg>`;
  }
  const sel = (key, val, options, attrs = "") => `<select data-k="${key}" ${attrs}>${options.map(o => { const [v, t] = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(v)}" ${String(v) === String(val) ? "selected" : ""}>${esc(t)}</option>`; }).join("")}</select>`;
  const num = (key, val, min, max, w = 80) => `<input type="number" data-k="${key}" value="${val}" min="${min}" max="${max}" style="width:${w}px">`;
  const txt = (key, val, w = 120, ph = "") => `<input type="text" data-k="${key}" value="${esc(val ?? "")}" style="width:${w}px" placeholder="${ph}">`;
  const chk = (key, val, label) => `<label class="cf-chk"><input type="checkbox" data-k="${key}" ${val ? "checked" : ""}> ${label}</label>`;

  function pinoutTab() {
    const rows = Object.entries(C.pins).sort(([a], [b]) => a.localeCompare(b, undefined, {numeric: true}));
    let t = `<table class="cf-t"><tr><th>Pin</th><th>Signal</th><th>User label</th><th>Settings</th><th></th></tr>`;
    for (const [p, v] of rows) {
      const k = `pins.${p}`;
      let set = "";
      if (v.mode === "output") set = `level ${sel(k + ".level", v.level || 0, [[0, "Low"], [1, "High"]])} ${sel(k + ".otype", v.otype || "pp", [["pp", "Push-pull"], ["od", "Open-drain"]])} pull ${sel(k + ".pull", v.pull || "none", ["none", "up", "down"])} speed ${sel(k + ".speed", v.speed || "low", ["low", "medium", "high", "very_high"])}`;
      else if (v.mode === "input" || v.mode === "analog") set = v.mode === "input" ? `pull ${sel(k + ".pull", v.pull || "none", ["none", "up", "down"])}` : "";
      else if (v.mode.startsWith("exti")) set = `edge ${sel(k + ".mode", v.mode, [["exti_rising", "Rising"], ["exti_falling", "Falling"], ["exti_both", "Rising + falling"]])} pull ${sel(k + ".pull", v.pull || "none", ["none", "up", "down"])} NVIC priority ${num(k + ".priority", v.priority ?? (C.freertos.enabled ? 5 : 0), 0, 15, 50)}`;
      else if (v.mode === "af") set = `<span class="cf-mut">configured in ${v.af.startsWith("TIM") ? "Timers" : "UART"} tab</span>`;
      t += `<tr><td><b>${p}</b></td><td>${esc(pinUse(p).label.split(" [")[0])}</td><td>${txt(k + ".label", v.label, 110, "e.g. LED")}</td><td>${set}</td><td><button data-del="${p}" title="Reset pin">✕</button></td></tr>`;
    }
    t += `</table>`;
    return `<div class="cf-row"><div>${chipSVG()}<div class="cf-mut" style="text-align:center">Click a pin to choose its function (like CubeMX).</div></div>
      <div class="cf-grow"><h3>System</h3>${chk("debug_swd", C.debug_swd, "SYS → Debug: <b>Serial Wire</b> (PA13 SWDIO, PA14 SWCLK) — keep on, needed to flash a real board")}
      <h3>Configured pins</h3>${rows.length ? t : `<div class="cf-mut">No pins yet. Click a pin on the chip. Tip: the Blackpill LED is <b>PC13</b> (lights when LOW), KEY button is <b>PA0</b> (to GND → GPIO_EXTI0 falling + pull-up).</div>`}
      <div class="cf-mut" style="margin-top:8px">User label = CubeMX "Enter User Label": the code then uses <code>LED_Pin</code> / <code>LED_GPIO_Port</code>.</div></div></div>`;
  }
  function clockTab() {
    const c = C.clock, k = clocks();
    const box = (t, v, bad) => `<div class="cf-box ${bad ? "bad" : ""}"><span>${t}</span><b>${v}</b></div>`;
    return `<div class="cf-presets">Presets: <button data-preset="hsi">HSI 16 MHz (reset)</button><button data-preset="pll84hsi">PLL 84 MHz from HSI</button>
        <button data-preset="pll84hse">PLL 84 MHz from HSE</button><button data-preset="ref10">PLL 80 MHz, AHB /8 → 10 MHz (tutorial project)</button></div>
      <div class="cf-clk">
        <div class="cf-col"><h4>Oscillators</h4>${box("HSI RC", "16 MHz")}${box("HSE crystal", "25 MHz")}<div class="cf-mut">Blackpill has a 25 MHz crystal</div></div>
        <div class="cf-arrow">→</div>
        <div class="cf-col"><h4>Main PLL</h4>source ${sel("clock.pll_source", c.pll_source, ["HSI", "HSE"])}<br>
          /M ${num("clock.pllm", c.pllm, 2, 63, 60)} ${box("PLL input", mhz(k.vin), c.sysclk_source === "PLL" && (k.vin < 0.95e6 || k.vin > 2.1e6))}
          ×N ${num("clock.plln", c.plln, 50, 432, 70)} ${box("VCO", mhz(k.vco), c.sysclk_source === "PLL" && (k.vco < 100e6 || k.vco > 432e6))}
          /P ${sel("clock.pllp", c.pllp, [2, 4, 6, 8])} ${box("PLLCLK", mhz(k.pll))}
          /Q ${num("clock.pllq", c.pllq, 2, 15, 50)} ${box("48 MHz clock (USB)", mhz(k.q48))}</div>
        <div class="cf-arrow">→</div>
        <div class="cf-col"><h4>System clock mux</h4>${["HSI", "HSE", "PLL"].map(o => `<label class="cf-chk"><input type="radio" name="sysmux" data-k="clock.sysclk_source" value="${o}" ${c.sysclk_source === o ? "checked" : ""}> ${o === "PLL" ? "PLLCLK" : o}</label>`).join("<br>")}
          ${box("SYSCLK", mhz(k.sys), k.sys > 84e6)}</div>
        <div class="cf-arrow">→</div>
        <div class="cf-col"><h4>Buses</h4>AHB /${sel("clock.ahb", c.ahb, [1, 2, 4, 8, 16, 64, 128, 256, 512])} ${box("HCLK (CPU, SysTick)", mhz(k.hclk))}
          APB1 /${sel("clock.apb1", c.apb1, [1, 2, 4, 8, 16])} ${box("PCLK1", mhz(k.p1), k.p1 > 42e6)} ${box("APB1 timers (TIM2-5)", mhz(k.t1))}
          APB2 /${sel("clock.apb2", c.apb2, [1, 2, 4, 8, 16])} ${box("PCLK2", mhz(k.p2), k.p2 > 84e6)} ${box("APB2 timers (TIM1,9-11)", mhz(k.t2))}</div>
      </div>
      ${k.errs.length ? `<div class="cf-err">${k.errs.map(e => "⛔ " + esc(e)).join("<br>")}</div>` : `<div class="cf-ok">✓ Clock configuration is valid.</div>`}
      <div class="cf-mut">Formula: PLLCLK = source / M × N / P. Timer clock = PCLK × 2 when its APB prescaler is not 1.</div>`;
  }
  function timersTab() {
    const ap = afPins(); let h = "";
    for (const t of Object.keys(TIM_CH)) {
      const v = C.timers[t], on = !!v, k = `timers.${t}`, blocked = t === "TIM10" && C.freertos.enabled;
      h += `<div class="cf-card ${on ? "on" : ""}"><div class="cf-ch"><label class="cf-chk"><input type="checkbox" data-tim="${t}" ${on ? "checked" : ""} ${blocked ? "disabled" : ""}> <b>${t}</b></label>
        <span class="cf-mut">${APB2.has(t) ? "APB2" : "APB1"} · timer clock ${mhz(timClk(t))} · ${TIM32.has(t) ? "32-bit" : "16-bit"}</span>${blocked ? `<span class="cf-mut"> — used by FreeRTOS as HAL time base</span>` : ""}</div>`;
      if (on) {
        const clk = timClk(t), tick = clk / (+v.prescaler + 1), upd = tick / (+v.period + 1), max = TIM32.has(t) ? 4294967295 : 65535;
        h += `<div class="cf-cb">mode ${sel(k + ".mode", v.mode, [["base", "Time base (interrupt every period)"], ["pwm", "PWM generation"], ["oc", "Output compare"]])}
          Prescaler (PSC) ${num(k + ".prescaler", v.prescaler, 0, 65535, 90)} Counter period (ARR) ${num(k + ".period", v.period, 1, max, 100)}
          <div class="cf-calc">→ counter ticks at <b>${mhz(tick)}</b>, update every <b>${fmtT(1 / upd)}</b> (${mhz(upd)}) &nbsp;
            <span class="cf-mut">want a period of</span> <input type="number" data-want="${t}" placeholder="ms" style="width:70px" step="any"> <span class="cf-mut">ms</span> <button data-wantgo="${t}">set PSC/ARR</button></div>
          ${chk(k + ".interrupt", v.interrupt, "global interrupt (NVIC) → HAL_TIM_PeriodElapsedCallback")} ${v.interrupt ? `priority ${num(k + ".priority", v.priority ?? (C.freertos.enabled ? 5 : 0), 0, 15, 50)}` : ""}`;
        if (v.mode !== "base") {
          h += `<table class="cf-t"><tr><th>Channel</th><th>Mode</th><th>Pulse (CCR)</th><th>Duty</th><th>Pin</th></tr>`;
          for (const ch of Object.keys(TIM_CH[t])) {
            const cv = (v.channels || {})[ch], ck = `${k}.channels.${ch}`;
            const pin = ap[`${t}_CH${ch}`];
            h += `<tr><td>${chk(`${ck}.__on`, !!cv, "CH" + ch)}</td>`;
            if (cv) h += `<td>${sel(ck + ".mode", cv.mode, v.mode === "pwm" ? [["pwm1", "PWM mode 1"], ["pwm2", "PWM mode 2"]] : [["timing", "Frozen (timing only)"], ["toggle", "Toggle on match"], ["active", "Active on match"], ["inactive", "Inactive on match"]])}</td>
                <td>${num(ck + ".pulse", cv.pulse ?? 0, 0, max, 90)}</td><td>${v.mode === "pwm" ? Math.min(100, (cv.pulse ?? 0) / (+v.period + 1) * 100).toFixed(1) + " %" : ""}</td>
                <td>${cv.mode === "timing" ? `<span class="cf-mut">no pin</span>` : sel(`chpin.${t}.${ch}`, pin || "", [["", "— choose —"], ...TIM_CH[t][ch]])}</td>`;
            else h += `<td colspan="4"></td>`;
            h += `</tr>`;
          }
          h += `</table>`;
        }
        h += `</div>`;
      }
      h += `</div>`;
    }
    return h;
  }
  function uartTab() {
    const ap = afPins(); let h = "";
    for (const u of Object.keys(UART_PINS)) {
      const v = C.uarts[u], k = `uarts.${u}`;
      h += `<div class="cf-card ${v ? "on" : ""}"><div class="cf-ch"><label class="cf-chk"><input type="checkbox" data-uart="${u}" ${v ? "checked" : ""}> <b>${u}</b></label> <span class="cf-mut">Asynchronous, 8 bits, no parity, 1 stop</span></div>`;
      if (v) h += `<div class="cf-cb">baud ${sel(k + ".baud", v.baud, [9600, 19200, 38400, 57600, 115200, 230400])}
          TX ${sel(`upin.${u}.TX`, ap[`${u}_TX`] || "", [["", "— default —"], ...UART_PINS[u].TX])} RX ${sel(`upin.${u}.RX`, ap[`${u}_RX`] || "", [["", "— default —"], ...UART_PINS[u].RX])}
          ${chk(k + ".interrupt", v.interrupt, "global interrupt (for HAL_UART_Receive_IT)")} ${v.interrupt ? `priority ${num(k + ".priority", v.priority ?? (C.freertos.enabled ? 5 : 0), 0, 15, 50)}` : ""}
          <div class="cf-mut">In the emulator everything sent appears in the Console tab; printf works through __io_putchar.</div></div>`;
      h += `</div>`;
    }
    return h;
  }
  function rtosTab() {
    const f = C.freertos;
    let h = `${chk("freertos.enabled", f.enabled, "<b>Enable FreeRTOS</b> (CMSIS_V2, like CubeMX Middleware → FREERTOS)")}`;
    if (!f.enabled) return h + `<div class="cf-mut" style="margin-top:8px">When enabled, CubeMX moves the HAL time base from SysTick to <b>TIM10</b> — the generator does the same.</div>`;
    const list = (key, cols, rows, add) => `<table class="cf-t"><tr>${cols.map(c => `<th>${c[0]}</th>`).join("")}<th></th></tr>${rows.map((r, i) => `<tr>${cols.map(c => `<td>${c[1](`freertos.${key}.${i}`, r)}</td>`).join("")}<td><button data-rm="${key}.${i}">✕</button></td></tr>`).join("")}</table><button data-add="${key}">＋ ${add}</button>`;
    h += `<h3>Tasks</h3>` + list("tasks", [["Task name", (k, r) => txt(k + ".name", r.name, 120)], ["Entry function", (k, r) => txt(k + ".entry", r.entry, 150)],
      ["Priority", (k, r) => sel(k + ".priority", r.priority, PRIOS)], ["Stack (words)", (k, r) => num(k + ".stack", r.stack, 64, 2048, 80)]], f.tasks, "Add task");
    h += `<h3>Binary / counting semaphores</h3>` + list("semaphores", [["Name", (k, r) => txt(k + ".name", r.name, 120)], ["Max count", (k, r) => num(k + ".max", r.max, 1, 255, 60)], ["Initial", (k, r) => num(k + ".initial", r.initial, 0, 255, 60)]], f.semaphores, "Add semaphore");
    h += `<h3>Mutexes</h3>` + list("mutexes", [["Name", (k, r) => txt(k + ".name", r.name, 120)]], f.mutexes, "Add mutex");
    h += `<h3>Queues</h3>` + list("queues", [["Name", (k, r) => txt(k + ".name", r.name, 120)], ["Length", (k, r) => num(k + ".length", r.length, 1, 256, 60)], ["Item type", (k, r) => sel(k + ".item_type", r.item_type, ["uint8_t", "uint16_t", "uint32_t", "int", "float"])]], f.queues, "Add queue");
    h += `<div class="cf-mut" style="margin-top:8px">Interrupts that call FreeRTOS functions (osSemaphoreRelease, …FromISR) need NVIC priority 5…15.</div>`;
    return h;
  }
  function render() {
    const tabs = [["pinout", "📌 Pinout"], ["clock", "⏱ Clock"], ["timers", "⏲ Timers"], ["uart", "📡 UART"], ["rtos", "🧵 FreeRTOS"]];
    const errs = clocks().errs.length;
    const body = {pinout: pinoutTab, clock: clockTab, timers: timersTab, uart: uartTab, rtos: rtosTab}[tab]();
    const keepScroll = root.querySelector(".cf-body") ? root.querySelector(".cf-body").scrollTop : 0;
    root.innerHTML = `<div class="cf-win">
      <div class="cf-head"><b>🛠 Project configurator</b><span class="cf-mut">STM32F401CCU6 · Blackpill</span> Project ${txt("name", C.name, 140)}
        <span style="flex:1"></span>${opts.mode === "edit" ? chk("__keep", opts.keep !== false, "keep my USER CODE") : ""}
        <button data-act="cancel">Cancel</button><button class="cf-gen" data-act="gen">⚙ Generate code</button></div>
      <div class="cf-main"><div class="cf-nav">${tabs.map(([k, n]) => `<div class="${k === tab ? "on" : ""}" data-tab="${k}">${n}${k === "clock" && errs ? ' <span class="bad">⛔</span>' : ""}</div>`).join("")}
        <div class="cf-mut" style="padding:10px;font-size:11px">Generates main.c, main.h and stm32f4xx_hal_msp.c like STM32CubeMX. ${opts.mode === "edit" ? "Your code inside USER CODE BEGIN/END is kept." : ""}</div></div>
      <div class="cf-body">${body}</div></div><div class="cf-msg" id="cfmsg"></div></div>`;
    root.querySelector(".cf-body").scrollTop = keepScroll;
    bind();
  }

  // ---------------- editing ----------------
  function setPath(path, value) {
    const ks = path.split("."); let o = C;
    for (let i = 0; i < ks.length - 1; i++) { if (o[ks[i]] == null) o[ks[i]] = /^\d+$/.test(ks[i + 1]) ? [] : {}; o = o[ks[i]]; }
    o[ks[ks.length - 1]] = value;
  }
  function getPath(path) { return path.split(".").reduce((o, k) => o == null ? o : o[k], C); }
  function assignAF(pin, af) {
    for (const [p, v] of Object.entries(C.pins)) if (v.mode === "af" && v.af === af) delete C.pins[p];
    if (pin) C.pins[pin] = {mode: "af", af};
  }
  function bind() {
    root.querySelectorAll("[data-tab]").forEach(d => d.onclick = () => { tab = d.dataset.tab; render(); });
    root.querySelectorAll("[data-act]").forEach(b => b.onclick = () => b.dataset.act === "gen" ? generate() : close());
    root.querySelectorAll("[data-del]").forEach(b => b.onclick = () => { delete C.pins[b.dataset.del]; render(); });
    root.querySelectorAll(".cf-pin").forEach(g => g.onclick = e => showPinMenu(g.dataset.pin, e));
    root.querySelectorAll("[data-tim]").forEach(c => c.onchange = () => { const t = c.dataset.tim;
      if (c.checked) C.timers[t] = {mode: "base", prescaler: Math.round(timClk(t) / 10000) - 1, period: 9999, interrupt: true, priority: C.freertos.enabled ? 5 : 0, channels: {}};
      else { delete C.timers[t]; for (const [p, v] of Object.entries(C.pins)) if (v.mode === "af" && v.af.startsWith(t + "_")) delete C.pins[p]; }
      render(); });
    root.querySelectorAll("[data-uart]").forEach(c => c.onchange = () => { const u = c.dataset.uart;
      if (c.checked) C.uarts[u] = {baud: 115200, interrupt: false, priority: 0}; else { delete C.uarts[u]; for (const [p, v] of Object.entries(C.pins)) if (v.mode === "af" && v.af.startsWith(u + "_")) delete C.pins[p]; }
      render(); });
    root.querySelectorAll("[data-wantgo]").forEach(b => b.onclick = () => {
      const t = b.dataset.wantgo, ms = +root.querySelector(`[data-want="${t}"]`).value; if (!(ms > 0)) return;
      const clk = timClk(t), max = TIM32.has(t) ? 4294967295 : 65535;
      for (const tickHz of [1e6, 1e5, 1e4, 1e3, 2e3, 5e2]) {
        const psc = clk / tickHz - 1, arr = Math.round(ms / 1000 * tickHz) - 1;
        if (Number.isInteger(psc) && psc <= 65535 && psc >= 0 && arr >= 1 && arr <= max) { C.timers[t].prescaler = psc; C.timers[t].period = arr; return render(); }
      }
      const psc = Math.min(65535, Math.ceil(clk * ms / 1000 / (max + 1)) - 1), arr = Math.round(clk * ms / 1000 / (psc + 1)) - 1;
      C.timers[t].prescaler = Math.max(0, psc); C.timers[t].period = Math.max(1, Math.min(max, arr)); render();
    });
    root.querySelectorAll("[data-add]").forEach(b => b.onclick = () => { const k = b.dataset.add, f = C.freertos, n = f[k].length + 1;
      f[k].push(k === "tasks" ? {name: `myTask0${n + 1}`, entry: `StartTask0${n + 1}`, priority: "osPriorityNormal", stack: 128} : k === "semaphores" ? {name: `myBinarySem0${n}`, max: 1, initial: 0} :
                k === "mutexes" ? {name: `myMutex0${n}`} : {name: `myQueue0${n}`, length: 16, item_type: "uint16_t"}); render(); });
    root.querySelectorAll("[data-rm]").forEach(b => b.onclick = () => { const [k, i] = b.dataset.rm.split("."); C.freertos[k].splice(+i, 1); render(); });
    root.querySelectorAll("[data-preset]").forEach(b => b.onclick = () => {
      const P = {hsi: {sysclk_source: "HSI", ahb: 1, apb1: 1, apb2: 1}, pll84hsi: {sysclk_source: "PLL", pll_source: "HSI", pllm: 16, plln: 336, pllp: 4, pllq: 7, ahb: 1, apb1: 2, apb2: 1},
        pll84hse: {sysclk_source: "PLL", pll_source: "HSE", pllm: 25, plln: 336, pllp: 4, pllq: 7, ahb: 1, apb1: 2, apb2: 1}, ref10: {sysclk_source: "PLL", pll_source: "HSI", pllm: 8, plln: 80, pllp: 2, pllq: 4, ahb: 8, apb1: 1, apb2: 1}}[b.dataset.preset];
      Object.assign(C.clock, P); render(); });
    root.querySelectorAll("[data-k]").forEach(inp => {
      const ev = inp.tagName === "SELECT" || inp.type === "checkbox" || inp.type === "radio" ? "change" : "change";
      inp.addEventListener(ev, () => {
        const k = inp.dataset.k;
        let val = inp.type === "checkbox" ? inp.checked : inp.type === "radio" ? inp.value : inp.value;
        if (inp.type === "number" || (inp.tagName === "SELECT" && /^-?\d+(\.\d+)?$/.test(val) && !/\.(level)$/.test(k) && !k.startsWith("chpin") && !k.startsWith("upin"))) val = val === "" ? 0 : +val;
        if (/\.level$/.test(k)) val = +val;
        if (k === "__keep") { opts.keep = val; return; }
        if (k.startsWith("chpin.")) { const [, t, ch] = k.split("."); assignAF(val, `${t}_CH${ch}`); return render(); }
        if (k.startsWith("upin.")) { const [, u, s] = k.split("."); assignAF(val, `${u}_${s}`); return render(); }
        if (k.endsWith(".__on")) { const base = k.slice(0, -5); const t = base.split(".")[1];
          if (val) setPath(base, {mode: C.timers[t].mode === "pwm" ? "pwm1" : "toggle", pulse: Math.round((+C.timers[t].period + 1) / 2)});
          else { const chs = getPath(base.split(".").slice(0, -1).join(".")); delete chs[base.split(".").pop()]; assignAF("", `${t}_CH${base.split(".").pop()}`); }
          return render(); }
        if (k.endsWith(".label")) val = String(val).trim().replace(/\W/g, "_");
        setPath(k, val);
        if (/^timers\.\w+\.mode$/.test(k)) { const t = k.split(".")[1]; C.timers[t].channels = {}; for (const [p, v] of Object.entries(C.pins)) if (v.mode === "af" && v.af.startsWith(t + "_CH")) delete C.pins[p]; }
        if (k === "freertos.enabled" && val) { delete C.timers.TIM10; for (const v of Object.values(C.pins)) if (v.mode && v.mode.startsWith("exti") && (v.priority ?? 0) < 5) v.priority = 5; }
        if (!(inp.type === "text")) render();
      });
    });
  }
  function showPinMenu(pin, e) {
    if (pinMenu) pinMenu.remove();
    const cur = C.pins[pin];
    const items = [["reset", "Reset_State"], ["input", "GPIO_Input"], ["output", "GPIO_Output"], ["exti_falling", `GPIO_EXTI${pin.slice(2)}`], ["analog", "GPIO_Analog"],
                   ...afOptions(pin).map(a => ["af:" + a, a])];
    pinMenu = document.createElement("div"); pinMenu.className = "cf-menu";
    pinMenu.innerHTML = `<div class="cf-mh">${pin}</div>` + items.map(([v, t]) => {
      const on = cur ? (v === cur.mode || v === "af:" + cur.af || (v === "exti_falling" && cur.mode.startsWith("exti"))) : v === "reset";
      return `<div data-v="${v}" class="${on ? "on" : ""}">${on ? "✓ " : ""}${esc(t)}</div>`; }).join("");
    pinMenu.style.left = e.clientX + 6 + "px"; pinMenu.style.top = Math.min(e.clientY, innerHeight - 30 - items.length * 26) + "px";
    document.body.appendChild(pinMenu);
    pinMenu.querySelectorAll("[data-v]").forEach(d => d.onclick = () => {
      const v = d.dataset.v, label = cur && cur.label;
      if (v === "reset") delete C.pins[pin];
      else if (v.startsWith("af:")) {
        const af = v.slice(3); assignAF(pin, af);
        if (af.startsWith("TIM")) { const t = af.split("_")[0], ch = af.split("CH")[1];
          if (!C.timers[t]) C.timers[t] = {mode: "pwm", prescaler: Math.round(timClk(t) / 1e6) - 1, period: 999, interrupt: false, priority: 0, channels: {}};
          if (C.timers[t].mode === "base") C.timers[t].mode = "pwm";
          C.timers[t].channels = C.timers[t].channels || {}; if (!C.timers[t].channels[ch]) C.timers[t].channels[ch] = {mode: C.timers[t].mode === "pwm" ? "pwm1" : "toggle", pulse: 500}; }
        else { const u = af.split("_")[0]; if (!C.uarts[u]) C.uarts[u] = {baud: 115200, interrupt: false, priority: 0}; }
      } else C.pins[pin] = Object.assign({mode: v, pull: v === "exti_falling" && pin === "PA0" ? "up" : "none", label: label || (pin === "PC13" && v === "output" ? "LED" : pin === "PA0" && v.startsWith("exti") ? "KEY" : "")},
                                           v === "output" ? {level: pin === "PC13" ? 1 : 0, otype: "pp", speed: "low"} : {}, v.startsWith("exti") ? {priority: C.freertos.enabled ? 5 : 0} : {});
      pinMenu.remove(); pinMenu = null; render();
    });
    setTimeout(() => addEventListener("mousedown", function off(ev) { if (pinMenu && !pinMenu.contains(ev.target)) { pinMenu.remove(); pinMenu = null; } removeEventListener("mousedown", off); }), 0);
  }
  async function generate(force) {
    const msg = root.querySelector("#cfmsg");
    if (opts.mode === "new" && !force && opts.hasCode && !confirm("Replace the code in the editor with the newly generated project?")) return;
    msg.innerHTML = "Generating …"; msg.className = "cf-msg";
    const r = await opts.post("/api/projgen", {config: C, files: opts.files(), keep_user_code: opts.mode === "edit" && opts.keep !== false, force: !!force});
    if (r.errors && r.errors.length && !force) {
      msg.className = "cf-msg err"; msg.innerHTML = `<b>Please fix:</b><br>${r.errors.map(esc).join("<br>")}<br><button id="cfforce">Generate anyway</button>`;
      msg.querySelector("#cfforce").onclick = () => generate(true); return;
    }
    if (!r.files || !Object.keys(r.files).length) { msg.className = "cf-msg err"; msg.textContent = (r.errors || ["Generator returned no files."]).join("\n"); return; }
    opts.onGenerate(r.files, JSON.parse(JSON.stringify(C)), r.notes || []);
    close();
  }
  function close() { if (pinMenu) { pinMenu.remove(); pinMenu = null; } root.style.display = "none"; }
  async function open(o) {
    opts = o; tab = "pinout";
    C = o.config ? JSON.parse(JSON.stringify(o.config)) : DEF();
    for (const [k, v] of Object.entries(DEF())) if (C[k] === undefined) C[k] = v;
    if (!root) { root = document.createElement("div"); root.className = "cf-overlay"; document.body.appendChild(root); injectCSS(); }
    root.style.display = "flex"; render();
  }
  function injectCSS() {
    const s = document.createElement("style");
    s.textContent = `
    .cf-overlay { position:fixed; inset:0; background:#000b; z-index:50; display:none; align-items:center; justify-content:center; }
    .cf-win { width:min(1500px, 97vw); height:94vh; background:#12151b; border:1px solid #3a4252; border-radius:12px; display:flex; flex-direction:column; overflow:hidden; color:#e4e7ee; font:13px "Segoe UI", sans-serif; }
    .cf-head { display:flex; gap:10px; align-items:center; padding:10px 14px; border-bottom:1px solid #262c37; background:#0f1218; }
    .cf-head b { font-size:15px; }
    .cf-gen { background:#1c6b3c !important; border-color:#2a8a50 !important; font-weight:600; }
    .cf-main { flex:1; display:flex; min-height:0; }
    .cf-nav { width:170px; border-right:1px solid #262c37; background:#0f1218; padding-top:6px; }
    .cf-nav > div[data-tab] { padding:9px 14px; cursor:pointer; color:#8b95a7; border-left:3px solid transparent; }
    .cf-nav > div.on { color:#fff; background:#1a2130; border-left-color:#5aa9ff; }
    .cf-body { flex:1; overflow:auto; padding:14px 18px; }
    .cf-row { display:flex; gap:20px; align-items:flex-start; } .cf-grow { flex:1; min-width:0; }
    .cf-chip { width:min(520px, 42vw); } .cf-pin { cursor:pointer; } .cf-pin:hover rect { stroke:#5aa9ff; stroke-width:2.5; }
    .cf-t { border-collapse:collapse; width:100%; margin:4px 0 8px; } .cf-t td, .cf-t th { padding:4px 6px; border-bottom:1px solid #262c37; text-align:left; white-space:nowrap; }
    .cf-t th { color:#8b95a7; font-weight:500; }
    .cf-body h3 { font-size:12px; text-transform:uppercase; letter-spacing:.05em; color:#8b95a7; margin:14px 0 6px; } .cf-body h3:first-child { margin-top:0; }
    .cf-body input, .cf-body select, .cf-head input { background:#0b0d11; color:#e4e7ee; border:1px solid #2c3340; border-radius:5px; padding:3px 6px; font:inherit; }
    .cf-mut { color:#8b95a7; } .cf-chk { white-space:nowrap; cursor:pointer; } .bad { color:#ff6b6b; }
    .cf-menu { position:fixed; z-index:60; background:#161b24; border:1px solid #3a4252; border-radius:8px; padding:4px; min-width:180px; box-shadow:0 10px 30px #000a; font:13px "Segoe UI", sans-serif; color:#e4e7ee; }
    .cf-menu div[data-v] { padding:5px 10px; border-radius:5px; cursor:pointer; } .cf-menu div[data-v]:hover { background:#22406a; } .cf-menu .on { color:#6be39b; }
    .cf-mh { padding:4px 10px; color:#8b95a7; font-weight:600; border-bottom:1px solid #262c37; margin-bottom:3px; }
    .cf-clk { display:flex; gap:10px; align-items:stretch; margin:10px 0; flex-wrap:wrap; }
    .cf-col { background:#151a22; border:1px solid #262c37; border-radius:8px; padding:10px; min-width:200px; line-height:2; }
    .cf-col h4 { margin:0 0 6px; color:#9cc8ff; }
    .cf-arrow { align-self:center; font-size:22px; color:#5aa9ff; }
    .cf-box { display:flex; justify-content:space-between; gap:10px; background:#0d1016; border:1px solid #2a3140; border-radius:5px; padding:1px 8px; margin:2px 0 6px; line-height:1.7; }
    .cf-box b { color:#5aa9ff; font-family:Consolas, monospace; } .cf-box.bad { border-color:#a33; } .cf-box.bad b { color:#ff6b6b; }
    .cf-err { background:#2a1212; border:1px solid #6b2424; color:#ff8b8b; border-radius:8px; padding:8px 12px; margin:8px 0; }
    .cf-ok { color:#6be39b; margin:8px 0; }
    .cf-presets button { margin:0 4px 4px 0; }
    .cf-card { border:1px solid #262c37; border-radius:8px; margin-bottom:8px; background:#141821; } .cf-card.on { border-color:#2d6bb5; }
    .cf-ch { padding:7px 10px; display:flex; gap:12px; align-items:center; } .cf-cb { padding:4px 12px 10px; line-height:2.2; }
    .cf-calc { background:#0d1016; border-radius:6px; padding:2px 10px; margin:4px 0; }
    .cf-msg { padding:0 14px; } .cf-msg:empty { display:none; } .cf-msg.err { background:#2a1212; color:#ff8b8b; padding:8px 14px; border-top:1px solid #6b2424; }
    .cf-win button { background:#222836; color:#e4e7ee; border:1px solid #2c3340; border-radius:6px; padding:4px 10px; font:inherit; cursor:pointer; }
    .cf-win button:hover { border-color:#5aa9ff; }`;
    document.head.appendChild(s);
  }
  return {open, defaults: DEF};
})();
