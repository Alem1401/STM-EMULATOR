/* circuit.js - Wokwi-style breadboard for the STM32 Simulator.
   Place LEDs, buttons, switches, resistors, 7-segment displays and buzzers, wire them to the Blackpill
   header pins, and they react live to the emulated MCU. Inputs (buttons/switches) drive the MCU pins. */
const Circuit = (() => {
  const NS = "http://www.w3.org/2000/svg";
  // ---------------- board (WeAct Blackpill STM32F401CCU6, USB on the left) ----------------
  const TOP = ["B12","B13","B14","B15","A8","A9","A10","A11","A12","A15","B3","B4","B5","B6","B7","B8","B9","5V","GND","3V3"];
  const BOT = ["VB","C13","C14","C15","R","A0","A1","A2","A3","A4","A5","A6","A7","B0","B1","B2","B10","3V3","GND","5V"];
  const BX = 300, BY = 260, BW = 440, BH = 150, PITCH = 19.5, PX0 = BX + 44;
  const boardPins = [];   // {id, name, x, y, row}
  TOP.forEach((n, i) => boardPins.push({id: `B:t${i}:${n}`, name: n, x: PX0 + i * PITCH, y: BY + 14, row: "t"}));
  BOT.forEach((n, i) => boardPins.push({id: `B:b${i}:${n}`, name: n, x: PX0 + i * PITCH, y: BY + BH - 14, row: "b"}));
  const pinById = Object.fromEntries(boardPins.map(p => [p.id, p]));
  const gpioOf = name => /^[ABCH]\d+$/.test(name) ? name : null;

  // ---------------- part library (local coordinates, terminals) ----------------
  const LIB = {
    led:      {name: "LED", terms: {A: [-6, 26], K: [6, 26]}, props: {color: "red"}},
    rgb:      {name: "RGB LED", terms: {R: [-15, 28], COM: [-5, 28], G: [5, 28], B: [15, 28]}, props: {common: "cathode"}},
    button:   {name: "Push button", terms: {"1": [-24, 0], "2": [24, 0]}, props: {}},
    switch:   {name: "Switch", terms: {"1": [-24, 0], "2": [24, 0]}, props: {}},
    resistor: {name: "Resistor", terms: {"1": [-30, 0], "2": [30, 0]}, props: {value: "220 Ω"}},
    seg7:     {name: "7-segment", terms: Object.fromEntries(["a","b","c","d","e","f","g","dp","COM"].map((t, i) => [t, [-40 + i * 10, 52]])), props: {common: "cathode"}},
    buzzer:   {name: "Buzzer", terms: {"+": [-7, 28], "-": [7, 28]}, props: {}},
  };
  const LED_COLORS = {red: "#ff3b3b", green: "#33e06b", yellow: "#ffd23f", blue: "#3d8bff", white: "#f4f6ff", orange: "#ff8a2b"};
  const WIRE_COLORS = ["#e53935", "#43a047", "#1e88e5", "#fdd835", "#8e24aa", "#fb8c00", "#00acc1", "#ec407a"];

  let M = {parts: [], wires: []};         // model (saved)
  let api, svg, root, gWires, gParts, gBoard, tmpWire, tip, toolbar;
  let view = {x: 120, y: 60, k: 1};
  let sel = null, wiring = null, drag = null, pan = null, pressed = {}, lastSent = {}, S = null, AN = null, nextId = 1;
  let audio = null, soundOn = false, oscs = {};
  const el = (tag, attrs = {}, parent) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; };

  // ---------------- geometry ----------------
  function rot(p, r) { const [x, y] = p; return r === 90 ? [-y, x] : r === 180 ? [-x, -y] : r === 270 ? [y, -x] : [x, y]; }
  function termPos(id) {
    if (pinById[id]) return [pinById[id].x, pinById[id].y];
    const [pid, t] = id.split(":"); const p = M.parts.find(q => q.id === pid); if (!p) return null;
    const [dx, dy] = rot(LIB[p.type].terms[t], p.rot || 0); return [p.x + dx, p.y + dy];
  }
  function toWorld(ev) { const r = svg.getBoundingClientRect(); return [(ev.clientX - r.left) / view.k + view.x, (ev.clientY - r.top) / view.k + view.y]; }
  function applyView() { const r = svg.getBoundingClientRect(); if (!r.width || !r.height) return; document.getElementById("zoomValue").textContent = Math.round(view.k*100)+"%"; svg.setAttribute("viewBox", `${view.x} ${view.y} ${r.width / view.k} ${r.height / view.k}`); }

  // ---------------- drawing ----------------
  function drawBoard() {
    gBoard.innerHTML = "";
    // Keep the electrical terminals in world coordinates. Artwork uses PCB-local coordinates.
    const board = el("g",{transform:"translate("+BX+" "+BY+")"},gBoard);
    const rect = (x,y,width,height,fill,rx=1,parent=board) =>
      el("rect",{x,y,width,height,fill,rx},parent);
    const print = (x,y,text,size=7,fill="#d9dfe2") =>
      el("text",{x,y,fill,"font-size":size,"font-family":"Arial, sans-serif","font-weight":600,"text-anchor":"middle"},board).textContent=text;
    const defs=el("defs",{},board);
    for (const [id,colors] of Object.entries({
      laminate:["#2e3740","#1a2028","#10141c","#222833"],
      gold:["#ffe4a0","#cd853c","#f8c66d","#ffe7a1"],
      tin:["#9497a2","#f9fcff","#a0a4ae","#dce0e8","#717886"],
      package:["#464c55","#282d34","#191c23"]
    })) {
      const gradient=el("linearGradient",{id,x2:id==="tin"?0:1,y2:1},defs);
      colors.forEach((color,i)=>el("stop",{offset:i/(colors.length-1),"stop-color":color},gradient));
    }
    const tin="url(#tin)", gold="url(#gold)";
    rect(0,4,BW,BH,"#050911",8);
    rect(0,0,BW,BH,"url(#laminate)",8).setAttribute("stroke","#616875");
    // Copper routes beneath the solder mask
    for (let i=0;i<17;i++) {
      for (const sign of [1,-1]) {
        const x=44+i*PITCH, y=75-61*sign;
        const target=200+(i-8)*4, dy=sign*(21+Math.abs(i-8)*2);
        el("path",{d:"M"+x+" "+y+"v"+dy+"l"+(i<8?12:-12)+" "+12*sign+"H"+target+"V75",
          fill:"none",stroke:"#46515c",opacity:.6,"stroke-width":.7},board);
      }
    }
    for (const y of [15,135]) {
      el("circle",{cx:15,cy:y,r:8,fill:gold},board);
      el("circle",{cx:15,cy:y,r:5.4,fill:"#0b111b"},board);
    }
    // USB socket, regulator and passives
    rect(-14,51,42,52,"#080c11",4);
    rect(-13,49,42,52,tin,3);
    for (const y of [55,89]) {
      rect(0,y,15,6,"#676b71"); rect(1,y+1,12,4,"#292d34");
    }
    rect(-15,49,5,52,tin);
    rect(-10,49,1,52,"#535860");
    rect(25,57,7,36,tin);
    function passive(x,y,brown=false) {
      rect(x,y,11,5,tin,.6);
      rect(x+2,y,7,5,brown?"#aa8156":"#343740",.3);
    }
    for (let i=0;i<5;i++) {
      passive(37,49+i*12,i%2);
      passive(126,47+i*12,i%3);
      passive(248,47+i*12,i%2);
    }
    for (const y of [55,66,77]) rect(52,y,25,5,tin);
    rect(60,49,12,39,"url(#package)");
    passive(58,96,true);
    for (const [x,name] of [[87,"PWR"],[108,"PC13"]]) {
      rect(x-7,52,14,8,tin);
      const led=rect(x-5,52,10,8,name==="PWR"?"#ff493e":"#24314a");
      if (name==="PWR") led.setAttribute("filter","url(#glow)");
      else led.id="cb-pc13";
      print(x,70,name,6);
      passive(x-5,80); passive(x-5,93,true);
    }
    // STM32F401, 48 contacts
    const pkg=el("g",{transform:"translate(192 75)"},board);
    for (let a=0;a<360;a+=90) {
      const side=el("g",{transform:"rotate("+a+")"},pkg);
      for (let i=0;i<12;i++) rect(i*4-23.2,-37,2.4,10,tin,.4,side);
    }
    rect(-30,-30,61,62,"#06090e",3,pkg);
    rect(-30,-30,60,60,"url(#package)",3,pkg).setAttribute("stroke","#555a63");
    el("circle",{cx:-24,cy:-24,r:2,fill:"#14171c"},pkg);
    print(192,69,"STM32",11,"#c0c8ce");
    print(192,80,"F401CCU6",7.6,"#a5aab4"); print(192,92,"ARM",6,"#89919d");
    rect(270,49,32,16,tin,6); rect(273,51,26,12,"#c7cbd6",5);
    print(286,59,"25.000",6,"#4d5662");
    for (let i=0;i<3;i++) passive(313,43+i*10,i%2);
    print(303,86,"BlackPill",14); print(303,99,"STM32F401",8,"#abb7c2");
    function button(x,name,id) {
      const group=el("g",{style:"cursor:pointer",id},board);
      rect(x-15,51,30,31,"#0a0d13",3,group);
      rect(x-14,50,28,29,tin,3,group);
      for (const dx of [-10,10]) for (const y of [54,75])
        el("circle",{cx:x+dx,cy:y,r:1.55,fill:"#333943"},group);
      el("circle",{cx:x,cy:65,r:9,fill:"#25272d",stroke:"#060910","stroke-width":1.5,class:"cap"},group);
      print(x,94,name,7.5);
      return group;
    }
    const key=button(364,"KEY (PA0)","cb-key");
    const reset=button(409,"NRST","cb-reset");
    reset.addEventListener("mousedown",e=>e.stopPropagation());
    reset.addEventListener("click",()=>document.getElementById("brestart").click());
    key.addEventListener("mousedown", e => { e.stopPropagation(); key.querySelector(".cap").setAttribute("fill", "#ff9d2e"); api.post("/api/input", {pin: "A0", level: 0});
      const up = () => { key.querySelector(".cap").setAttribute("fill", "#25272d"); api.post("/api/input", {pin: "A0", level: null}); removeEventListener("mouseup", up); }; addEventListener("mouseup", up); });
    // header pins
    for (const p of boardPins) {
      const g = el("g", {class: "term", "data-t": p.id}, gBoard);
      el("rect", {x: p.x - 6, y: p.y - 6, width: 12, height: 12, rx: 2, fill: gold, stroke: "#111", class: "pad"}, g);
      el("circle", {cx: p.x, cy: p.y, r: 3.4, fill: "#0b1017", stroke:"#94703d"}, g);
      el("text", {x: p.x, y: p.row === "t" ? p.y + 17 : p.y - 11, fill: /GND/.test(p.name) ? "#9aa0ab" : /3V3|5V|VB/.test(p.name) ? "#ff8b8b" : "#d6dae2",
                   "font-size": 8, "font-weight":600, "text-anchor": "middle", "pointer-events": "none"}, gBoard).textContent = p.name;
    }
  }
  function partSVG(p) {
    const g = el("g", {class: "part", "data-id": p.id, transform: `translate(${p.x},${p.y}) rotate(${p.rot || 0})`});
    const body = el("g", {class: "body"}, g);
    const t = p.type;
    if (t === "led") {
      el("line", {x1: -6, y1: 8, x2: -6, y2: 24, stroke: "#bbb", "stroke-width": 2}, body); el("line", {x1: 6, y1: 8, x2: 6, y2: 24, stroke: "#bbb", "stroke-width": 2}, body);
      el("path", {d: "M-11 8 L-11 -4 A11 11 0 0 1 11 -4 L11 8 Z", fill: LED_COLORS[p.props.color] + "55", stroke: LED_COLORS[p.props.color], "stroke-width": 1.5, class: "lens"}, body);
      el("rect",{x:-13,y:6,width:26,height:4,rx:1.5,fill:LED_COLORS[p.props.color],opacity:.85},body);
      el("path",{d:"M-7 -3 Q-7 -9 -2 -10",stroke:"#ffffff9a","stroke-width":2.5,fill:"none","stroke-linecap":"round"},body);
      el("text", {x: -6, y: 40, "font-size": 7, fill: "#8a8f99", "text-anchor": "middle"}, body).textContent = "A";
      el("text", {x: 6, y: 40, "font-size": 7, fill: "#8a8f99", "text-anchor": "middle"}, body).textContent = "K";
    } else if (t === "rgb") {
      for (const x of [-15, -5, 5, 15]) el("line", {x1: x, y1: 8, x2: x, y2: 26, stroke: "#bbb", "stroke-width": 2}, body);
      el("path", {d: "M-18 8 L-18 -6 A18 16 0 0 1 18 -6 L18 8 Z", fill: "#ffffff22", stroke: "#ddd", "stroke-width": 1.5, class: "lens"}, body);
      ["R", "C", "G", "B"].forEach((s, i) => el("text", {x: -15 + i * 10, y: 42, "font-size": 7, fill: "#8a8f99", "text-anchor": "middle"}, body).textContent = s);
    } else if (t === "button" || t === "switch") {
      el("line", {x1: -24, y1: 0, x2: -14, y2: 0, stroke: "#bbb", "stroke-width": 2}, body); el("line", {x1: 14, y1: 0, x2: 24, y2: 0, stroke: "#bbb", "stroke-width": 2}, body);
      el("rect", {x: -15, y: -15, width: 30, height: 30, rx: 3, fill: "#2c2f36", stroke: "#555"}, body);
      if (t === "button") el("circle", {cx: 0, cy: 0, r: 9, fill: "#d23b3b", class: "cap", style: "cursor:pointer"}, body);
      else { el("rect", {x: -10, y: -5, width: 20, height: 10, rx: 5, fill: "#111"}, body); el("rect", {x: -10, y: -5, width: 10, height: 10, rx: 5, fill: "#ddd", class: "cap", style: "cursor:pointer"}, body); }
    } else if (t === "resistor") {
      el("line", {x1: -30, y1: 0, x2: 30, y2: 0, stroke: "#bbb", "stroke-width": 2}, body);
      el("rect", {x: -16, y: -6, width: 32, height: 12, rx: 5, fill: "#d8b98a", stroke: "#9a7b4f"}, body);
      for (const [x, c] of [[-9, "#c62828"], [-3, "#c62828"], [3, "#6d4c41"], [10, "#d4af37"]]) el("rect", {x, y: -6, width: 3, height: 12, fill: c}, body);
      el("text", {x: 0, y: -10, "font-size": 8, fill: "#8a8f99", "text-anchor": "middle"}, body).textContent = p.props.value;
    } else if (t === "seg7") {
      el("rect", {x: -46, y: -50, width: 92, height: 92, rx: 4, fill: "#151515", stroke: "#444"}, body);
      const S7 = {a: "M-14 -36 h28", b: "M16 -34 v26", c: "M16 -4 v26", d: "M-14 24 h28", e: "M-16 -4 v26", f: "M-16 -34 v26", g: "M-14 -6 h28"};
      for (const [k, d] of Object.entries(S7)) el("path", {d, stroke: "#3a1010", "stroke-width": 6, "stroke-linecap": "round", class: "seg", "data-s": k}, body);
      el("circle", {cx: 24, cy: 26, r: 3, fill: "#3a1010", class: "seg", "data-s": "dp"}, body);
      for (const [k, [x]] of Object.entries(LIB.seg7.terms)) { el("line", {x1: x, y1: 42, x2: x, y2: 50, stroke: "#bbb", "stroke-width": 2}, body);
        el("text", {x, y: 64, "font-size": 6.5, fill: "#8a8f99", "text-anchor": "middle"}, body).textContent = k === "COM" ? "C" : k; }
    } else if (t === "buzzer") {
      el("line", {x1: -7, y1: 14, x2: -7, y2: 26, stroke: "#bbb", "stroke-width": 2}, body); el("line", {x1: 7, y1: 14, x2: 7, y2: 26, stroke: "#bbb", "stroke-width": 2}, body);
      el("circle", {cx: 0, cy: 0, r: 17, fill: "#1b1b1b", stroke: "#555", class: "lens"}, body); el("circle", {cx: 0, cy: 0, r: 3, fill: "#444"}, body);
      el("text", {x: -7, y: 40, "font-size": 7, fill: "#8a8f99", "text-anchor": "middle"}, body).textContent = "+";
      el("text", {x: 0, y: -22, "font-size": 9, fill: "#ffd23f", "text-anchor": "middle", class: "waves", opacity: 0}, body).textContent = "♪ ♫";
    }
    for (const [tn, [x, y]] of Object.entries(LIB[t].terms)) {
      const tg = el("g", {class: "term", "data-t": `${p.id}:${tn}`}, g);
      el("circle", {cx: x, cy: y, r: 4.5, fill: "#9aa0ab", stroke: "#222", class: "pad"}, tg);
    }
    if (sel && sel.part === p.id) el("rect", {x: -50, y: -55, width: 100, height: 100, fill: "none", stroke: "#5aa9ff", "stroke-dasharray": "4 3", "pointer-events": "none"}, g);
    return g;
  }
  function wirePath(a, b) {
    const dy = Math.max(20, Math.abs(b[0] - a[0]) * 0.25);
    const sa = a[1] < BY + BH / 2 && a[1] > BY - 1 ? -1 : 1, sb = b[1] < BY + BH / 2 && b[1] > BY - 1 ? -1 : 1;
    const ca = pinAt(a) ? (a[1] < BY + 40 ? -dy : dy) : dy, cb = pinAt(b) ? (b[1] < BY + 40 ? -dy : dy) : dy;
    return `M${a[0]},${a[1]} C${a[0]},${a[1] + ca} ${b[0]},${b[1] + cb} ${b[0]},${b[1]}`;
  }
  function pinAt(p) { return boardPins.some(q => Math.abs(q.x - p[0]) < 1 && Math.abs(q.y - p[1]) < 1); }
  function redraw() {
    gParts.innerHTML = ""; gWires.innerHTML = "";
    for (const p of M.parts) gParts.appendChild(partSVG(p));
    M.wires.forEach((w, i) => {
      const a = termPos(w.a), b = termPos(w.b); if (!a || !b) return;
      const isSel = sel && sel.wire === i;
      el("path", {d: wirePath(a, b), stroke: "#000", "stroke-width": isSel ? 7 : 5, fill: "none", opacity: .35, "pointer-events": "none"}, gWires);
      el("path", {d: wirePath(a, b), stroke: w.color === "#3c3c3c" ? "#8091a8" : w.color, "stroke-width": isSel ? 5 : 3, fill: "none", class: "wire", "data-w": i, "stroke-linecap": "round", style: "cursor:pointer"}, gWires);
    });
    renderToolbar();
    update();
  }

  // ---------------- electrical model ----------------
  function evaluate() {
    const par = {};
    const find = x => { while (par[x] && par[x] !== x) x = par[x] = par[par[x]] || par[x]; return x; };
    const uni = (a, b) => { a = find(a); b = find(b); if (a !== b) par[a] = b; };
    const all = [...boardPins.map(p => p.id)];
    for (const p of M.parts) for (const t in LIB[p.type].terms) all.push(`${p.id}:${t}`);
    for (const id of all) par[id] = id;
    const gnd = boardPins.filter(p => p.name === "GND").map(p => p.id), vcc = boardPins.filter(p => /3V3|5V/.test(p.name)).map(p => p.id);
    gnd.forEach(g => uni(g, gnd[0])); vcc.forEach(v => uni(v, vcc[0]));
    for (const w of M.wires) if (par[w.a] && par[w.b]) uni(w.a, w.b);
    for (const p of M.parts) if ((p.type === "button" && pressed[p.id]) || (p.type === "switch" && p.props.on)) uni(`${p.id}:1`, `${p.id}:2`);
    // drivers per net
    const nets = {};
    const net = id => { const r = find(id); return nets[r] = nets[r] || {drv: [], pins: [], weak: null}; };
    for (const id of all) net(id);
    for (const g of gnd) net(g).drv.push({v: 0, src: "GND"});
    for (const v of vcc) net(v).drv.push({v: 1, src: "3V3"});
    const live = S && S.ready && S.pins;
    for (const p of boardPins) {
      const gp = gpioOf(p.name); if (!gp) continue;
      const n = net(p.id); n.pins.push(gp);
      const st = live && S.pins[gp];
      if (st && (st.mode === "output" || st.mode === "alternate") && !(gp === "A13" || gp === "A14")) {
        const pwm = st.toggles >= 3 && st.duty > 0.01 && st.duty < 0.99;
        n.drv.push({v: pwm ? st.duty : st.level, src: "P" + gp});
      }
    }
    for (const r in nets) { const n = nets[r]; n.val = null; n.short = false;
      if (n.drv.length) { const hi = n.drv.some(d => d.v > 0.99 || (d.v > 0 && d.v < 1)), lo = n.drv.some(d => d.v < 0.01 || (d.v > 0 && d.v < 1));
        const vals = new Set(n.drv.map(d => d.v.toFixed(2)));
        if (vals.size > 1 && n.drv.length > 1) { n.short = true; n.val = 0.5; } else n.val = n.drv[0].v; } }
    // resistors pass a value to an undriven side (weak)
    for (let it = 0; it < 4; it++) for (const p of M.parts) if (p.type === "resistor") {
      const a = nets[find(`${p.id}:1`)], b = nets[find(`${p.id}:2`)];
      const va = a.val ?? a.weak, vb = b.val ?? b.weak;
      if (va != null && b.val == null && b.weak == null) b.weak = va; else if (vb != null && a.val == null && a.weak == null) a.weak = vb;
    }
    const V = id => { const n = nets[find(id)]; return n ? (n.val ?? n.weak) : null; };
    return {V, nets, find, netOf: id => nets[find(id)]};
  }
  function bright(va, vk) { if (va == null || vk == null) return 0; return Math.max(0, va * (1 - vk)); }

  function update() {
    if (!gParts) return;
    const E = evaluate();
    const shorts = [];
    // parts
    for (const p of M.parts) {
      const g = gParts.querySelector(`[data-id="${p.id}"]`); if (!g) continue;
      const T = t => `${p.id}:${t}`;
      if (p.type === "led") {
        const b = bright(E.V(T("A")), E.V(T("K"))), c = LED_COLORS[p.props.color];
        const lens = g.querySelector(".lens"); lens.setAttribute("fill", b > 0.02 ? c : c + "40"); lens.setAttribute("fill-opacity", b > 0.02 ? 0.35 + 0.65 * b : 1);
        lens.setAttribute("filter", b > 0.05 ? "url(#glow)" : "");
      } else if (p.type === "rgb") {
        const cc = p.props.common === "cathode", vc = E.V(T("COM"));
        const ch = k => cc ? bright(E.V(T(k)), vc) : bright(vc, E.V(T(k)));
        const r = ch("R"), gg = ch("G"), bb = ch("B"), lens = g.querySelector(".lens");
        lens.setAttribute("fill", `rgb(${40 + 215 * r | 0},${40 + 215 * gg | 0},${40 + 215 * bb | 0})`); lens.setAttribute("filter", r + gg + bb > 0.05 ? "url(#glow)" : "");
      } else if (p.type === "seg7") {
        const cc = p.props.common === "cathode", vc = E.V(T("COM"));
        g.querySelectorAll(".seg").forEach(s => { const k = s.dataset.s, b = cc ? bright(E.V(T(k)), vc) : bright(vc, E.V(T(k)));
          const col = b > 0.05 ? `rgba(255,${60 + 40 * b | 0},40,${0.4 + 0.6 * b})` : "#3a1010";
          s.setAttribute(s.tagName === "circle" ? "fill" : "stroke", col); });
      } else if (p.type === "buzzer") {
        const b = bright(E.V(T("+")), E.V(T("-")));
        g.querySelector(".waves").setAttribute("opacity", b > 0.05 ? 1 : 0);
        g.querySelector(".lens").setAttribute("stroke", b > 0.05 ? "#ffd23f" : "#555");
        sound(p.id, b > 0.05, buzzerFreq(p, E));
      } else if (p.type === "button") {
        g.querySelector(".cap").setAttribute("fill", pressed[p.id] ? "#7a1c1c" : "#d23b3b");
      } else if (p.type === "switch") {
        g.querySelector(".cap").setAttribute("x", p.props.on ? 0 : -10);
      }
    }
    for (const id of Object.keys(oscs)) if (!M.parts.some(p => p.id === id)) sound(id, false);
    // pins on the board: colour = live state; shorts
    const live = S && S.ready && S.pins;
    for (const p of boardPins) {
      const pad = gBoard.querySelector(`[data-t="${p.id}"] .pad`); if (!pad) continue;
      const gp = gpioOf(p.name), st = live && gp && S.pins[gp];
      let fill = "url(#gold)";
      if (st) fill = st.mode === "output" ? (st.level ? "#ffd54a" : "#4a5060") : st.mode === "alternate" && !/A13|A14|A15|B3|B4/.test(gp) ? "#c58bff" : st.mode === "input" && (st.pull !== "none" || st.override != null) ? (st.level ? "#52d0a0" : "#1f5a45") : fill;
      pad.setAttribute("fill", fill);
      const n = E.netOf(p.id); pad.setAttribute("stroke", n && n.short ? "#ff3030" : "#111"); pad.setAttribute("stroke-width", n && n.short ? 3 : 1);
      if (n && n.short && !shorts.includes(n)) shorts.push(n);
    }
    const pc = live && S.pins.C13, on = pc && pc.mode === "output" && pc.level === 0;
    const led = gBoard.querySelector("#cb-pc13"); if (led) { led.setAttribute("fill", on ? "#3d9bff" : "#24314a"); led.setAttribute("filter", on ? "url(#glow)" : ""); }
    // drive MCU input pins from the circuit
    if (live) {
      for (const bp of boardPins) {
        const gp = gpioOf(bp.name); if (!gp) continue;
        const st = S.pins[gp]; if (!st) continue;
        const n = E.netOf(bp.id); let want = null;
        if (st.mode === "input" && n) {
          const others = n.drv.filter(d => d.src !== "P" + gp);
          if (others.length && !n.short) want = others[0].v >= 0.5 ? 1 : 0;
          else if (n.weak != null) want = n.weak >= 0.5 ? 1 : 0;
        }
        if (want !== (lastSent[gp] ?? null)) {
          if (want != null || lastSent[gp] != null) api.post("/api/input", {pin: gp, level: want});
          lastSent[gp] = want;
        }
      }
    }
    const warn = document.getElementById("cwarn");
    if (warn) warn.innerHTML = shorts.length ? `⚡ Short circuit: ${shorts.map(n => n.drv.map(d => d.src).join(" ↔ ")).join(", ")} — on a real board this can damage the pin!` : "";
  }
  function buzzerFreq(p, E) {
    const n = E.netOf(`${p.id}:+`); const gp = n && n.pins.find(x => S && S.pins && S.pins[x] && S.pins[x].toggles);
    const f = gp && window.pinFreq ? window.pinFreq(gp) : 0;
    return f > 30 && f < 15000 ? f : 2400;
  }
  function sound(id, on, f) {
    if (!soundOn || !on) { if (oscs[id]) { oscs[id].stop(); delete oscs[id]; } return; }
    audio = audio || new (window.AudioContext || window.webkitAudioContext)();
    if (!oscs[id]) { const o = audio.createOscillator(), gn = audio.createGain(); o.type = "square"; gn.gain.value = 0.04; o.connect(gn).connect(audio.destination); o.start(); oscs[id] = o; }
    oscs[id].frequency.value = f;
  }

  // ---------------- editing ----------------
  function save() { api.save(JSON.parse(JSON.stringify(M))); }
  function addPart(type, x, y, props) {
    const id = "p" + (nextId++); const pos = x == null ? freeSpot() : [x, y];
    M.parts.push({id, type, x: pos[0], y: pos[1], rot: 0, props: Object.assign({}, LIB[type].props, props || {})});
    // Auto-wire supplies coordinates and saves the completed circuit once.
    if (x == null) { sel = {part:id}; redraw(); save(); fit(); }
    return id;
  }
  function freeSpot() { const n = M.parts.length; return [BX + 30 + (n % 8) * 55, BY - 120 - Math.floor(n / 8) * 90]; }
  function addWire(a, b, batch=false) {
    if (a === b || M.wires.some(w => (w.a === a && w.b === b) || (w.a === b && w.b === a))) return;
    const an = pinById[a] && pinById[a].name, bn = pinById[b] && pinById[b].name;
    const color = /GND/.test(an + bn) ? "#222" : /3V3|5V/.test(an + bn) ? "#e53935" : WIRE_COLORS[M.wires.length % WIRE_COLORS.length];
    M.wires.push({a, b, color: color === "#222" ? "#8091a8" : color});
    if (!batch) { redraw(); save(); }
  }
  function del() {
    if (!sel) return;
    if (sel.part) { M.wires = M.wires.filter(w => !w.a.startsWith(sel.part + ":") && !w.b.startsWith(sel.part + ":")); M.parts = M.parts.filter(p => p.id !== sel.part); }
    else if (sel.wire != null) M.wires.splice(sel.wire, 1);
    sel = null; redraw(); save();
  }
  function renderToolbar() {
    if (!toolbar) return;
    const p = sel && sel.part && M.parts.find(q => q.id === sel.part);
    if (!p) { toolbar.innerHTML = sel && sel.wire != null ? `Wire selected <button data-a="del">🗑 Delete</button> <span class="mut">(or press Delete)</span>` :
      ""; bindTb(); return; }
    let h = `<b>${LIB[p.type].name}</b> `;
    if (p.type === "led") h += `<select data-p="color">${Object.keys(LED_COLORS).map(c => `<option ${c === p.props.color ? "selected" : ""}>${c}</option>`).join("")}</select>`;
    if (p.type === "rgb" || p.type === "seg7") h += `<select data-p="common">${["cathode", "anode"].map(c => `<option value="${c}" ${c === p.props.common ? "selected" : ""}>common ${c}</option>`).join("")}</select>`;
    if (p.type === "resistor") h += `<select data-p="value">${["100 Ω", "220 Ω", "330 Ω", "1 kΩ", "4.7 kΩ", "10 kΩ"].map(c => `<option ${c === p.props.value ? "selected" : ""}>${c}</option>`).join("")}</select>`;
    h += ` <button data-a="rot">⟳ Rotate</button> <button data-a="del">🗑 Delete</button>`;
    if (p.type === "led") h += ` <span class="mut">A (anode, long leg) → pin, K → GND = lights on HIGH</span>`;
    if (p.type === "button") h += ` <span class="mut">pin ↔ button ↔ GND, and use GPIO_PULLUP in code</span>`;
    toolbar.innerHTML = h; bindTb();
  }
  function bindTb() {
    toolbar.querySelectorAll("[data-a]").forEach(b => b.onclick = () => { if (b.dataset.a === "del") del(); if (b.dataset.a === "rot") rotateSel(); });
    toolbar.querySelectorAll("[data-p]").forEach(s => s.onchange = () => { const p = M.parts.find(q => q.id === sel.part); p.props[s.dataset.p] = s.value; redraw(); save(); });
  }
  function rotateSel() { const p = sel && sel.part && M.parts.find(q => q.id === sel.part); if (p) { p.rot = ((p.rot || 0) + 90) % 360; redraw(); save(); } }

  function onDown(ev) {
    if (ev.button === 2) return;
    const w = toWorld(ev), tg = ev.target.closest(".term"), cap = ev.target.closest(".cap"), part = ev.target.closest(".part"), wire = ev.target.closest(".wire");
    if (tg) {
      ev.stopPropagation();
      if (wiring) { addWire(wiring, tg.dataset.t); wiring = null; tmpWire.setAttribute("d", ""); return; }
      wiring = tg.dataset.t; return;
    }
    if (wiring) { wiring = null; tmpWire.setAttribute("d", ""); }
    if (cap && part) {
      const p = M.parts.find(q => q.id === part.dataset.id);
      if (p.type === "button") { pressed[p.id] = true; update(); const up = () => { pressed[p.id] = false; update(); removeEventListener("mouseup", up); }; addEventListener("mouseup", up); return; }
      if (p.type === "switch") { p.props.on = !p.props.on; update(); save(); return; }
    }
    if (part) { const p = M.parts.find(q => q.id === part.dataset.id); sel = {part: p.id}; drag = {p, dx: w[0] - p.x, dy: w[1] - p.y, moved: false}; redraw(); return; }
    if (wire) { sel = {wire: +wire.dataset.w}; redraw(); return; }
    sel = null; renderToolbar(); redraw();
    pan = {x: ev.clientX, y: ev.clientY, vx: view.x, vy: view.y};
  }
  function onMove(ev) {
    // The hidden circuit shares its tooltip with the Pinout view.
    if (!svg.getClientRects().length) return;
    const w = toWorld(ev);
    if (drag) { drag.p.x = Math.round((w[0] - drag.dx) / 5) * 5; drag.p.y = Math.round((w[1] - drag.dy) / 5) * 5; drag.moved = true;
      const g = gParts.querySelector(`[data-id="${drag.p.id}"]`); if (g) g.setAttribute("transform", `translate(${drag.p.x},${drag.p.y}) rotate(${drag.p.rot || 0})`);
      redrawWiresOnly(); return; }
    if (pan) { view.x = pan.vx - (ev.clientX - pan.x) / view.k; view.y = pan.vy - (ev.clientY - pan.y) / view.k; applyView(); return; }
    if (wiring) { const a = termPos(wiring); tmpWire.setAttribute("d", `M${a[0]},${a[1]} L${w[0]},${w[1]}`); }
    const tg = ev.target.closest && ev.target.closest(".term");
    if (tg) { tip.style.display = "block"; tip.style.left = ev.clientX + 12 + "px"; tip.style.top = ev.clientY + 10 + "px"; tip.innerHTML = termInfo(tg.dataset.t); }
    else tip.style.display = "none";
  }
  function onUp() { if (drag && drag.moved) save(); drag = null; pan = null; }
  function redrawWiresOnly() {
    const paths = gWires.querySelectorAll("path");
    M.wires.forEach((w, i) => { const a = termPos(w.a), b = termPos(w.b); if (!a || !b) return; const d = wirePath(a, b);
      if (paths[2 * i]) paths[2 * i].setAttribute("d", d); if (paths[2 * i + 1]) paths[2 * i + 1].setAttribute("d", d); });
  }
  function termInfo(id) {
    if (pinById[id]) { const n = pinById[id].name, gp = gpioOf(n), st = gp && S && S.pins && S.pins[gp];
      return `<b>${gp ? "P" + n : n}</b>${st ? ` — ${st.mode}${st.mode === "input" ? ", pull " + st.pull : ""}, ${st.level ? "HIGH" : "LOW"}` : ""}${gp ? "" : n === "GND" ? " (0 V)" : n === "R" ? " (reset)" : " (power)"}`; }
    const [pid, t] = id.split(":"), p = M.parts.find(q => q.id === pid);
    return `${LIB[p.type].name} — leg <b>${t}</b>${p.type === "led" ? (t === "A" ? " (anode +)" : " (cathode −)") : ""}`;
  }

  // ---------------- auto-wire from the code ----------------
  function autoWire() {
    if (!AN) return alert("Paste code first.");
    const pins = AN.analysis.pins; let n = 0;
    const used = new Set(M.wires.flatMap(w => [w.a, w.b]));
    const gndPins = boardPins.filter(p => p.name === "GND");
    const slots = {t:[], b:[]};
    const candidates = Object.entries(pins).map(([k,info]) => ({
      bp:boardPins.find(p=>p.name===k), info
    })).filter(({bp,info})=>bp && !used.has(bp.id) && /^(output|input|interrupt)/.test(info.mode)
      && !(bp.name==="C13" && info.mode.startsWith("output")));
    for (const {bp} of candidates) slots[bp.row].push(bp.x);
    for (const row of Object.values(slots)) row.sort((a,b)=>a-b);
    for (const {bp,info} of candidates) {
      const above = bp.row === "t", row = slots[bp.row];
      const idx = row.indexOf(bp.x), stagger = row.length>7;
      const pitch = stagger ? 36 : 60;
      const center = Math.max(BX+pitch*(row.length-1)/2,
        Math.min(BX+BW-pitch*(row.length-1)/2,(row[0]+row[row.length-1])/2));
      const x = center + (idx-(row.length-1)/2)*pitch;
      const gap = 68 + (stagger && idx%2 ? 82 : 0);
      const y = above ? BY-gap : BY+BH+gap;
      const gnd = gndPins.find(g => g.row === bp.row) || gndPins[0];
      if (info.mode.startsWith("output")) {
        const id = addPart("led", x, y + (above ? -10 : 0), {color: ["red", "green", "yellow", "blue", "orange", "white"][n % 6]});
        if (above) M.parts.find(p => p.id === id).rot = 180;
        addWire(`${id}:A`, bp.id, true); addWire(`${id}:K`, gnd.id, true); n++;
      } else if (info.mode.startsWith("input") || info.mode.startsWith("interrupt")) {
        const id = addPart("button", x, y);
        addWire(`${id}:1`, bp.id, true); addWire(`${id}:2`, info.pull === "pulldown" ? boardPins.find(p => /3V3/.test(p.name) && p.row === bp.row).id : gnd.id, true); n++;
      }
    }
    sel = null; redraw(); save(); fit();
    if (!n) alert("Nothing to add: no free GPIO output/input pins found in MX_GPIO_Init (the on-board PC13 LED and KEY are already on the board).");
  }

  // ---------------- public ----------------
  function init(container, opts) {
    api = opts;
    container.innerHTML = `<div class="cbar">
        <details id="addMenu"><summary>${icon("plus")} Add part ${icon("down")}</summary>
          <div class="parts">${Object.entries(LIB).map(([k,v]) => `<button data-add="${k}">${icon("plus")} ${v.name}</button>`).join("")}</div>
        </details>
        <button id="cauto" title="Connect LEDs and buttons from your code">${icon("wire")}Auto-wire</button>
        <span class="grow"></span>
        <button id="csound" title="Play buzzer sound">${icon("mute")}</button>
        <button id="cimp" title="Import circuit">${icon("import")}</button>
        <button id="cexp" title="Export circuit">${icon("export")}</button>
        <button id="cclear" title="Remove all parts">${icon("trash")}</button>
      </div>
      <div class="zoom">
        <button data-zoom="fit" title="Fit circuit">${icon("fit")}</button>
        <button data-zoom="out" title="Zoom out">${icon("minus")}</button>
        <span id="zoomValue"></span>
        <button data-zoom="in" title="Zoom in">${icon("plus")}</button>
      </div>
      <div class="ctool" id="ctool"></div><span class="boardname">BLACKPILL  /  STM32F401</span><div class="cwarn" id="cwarn"></div>
      <svg class="csvg" id="csvg"><defs><filter id="glow" x="-80%" y="-80%" width="260%" height="260%"><feGaussianBlur stdDeviation="4" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
        <pattern id="grid" width="20" height="20" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r=".9" fill="#34455b"/></pattern></defs>
        <rect x="-5000" y="-5000" width="10000" height="10000" fill="url(#grid)"/><g id="cg"></g></svg>
      <input type="file" id="cfile" accept=".json" style="display:none">`;
    svg = container.querySelector("#csvg"); root = svg.querySelector("#cg"); toolbar = container.querySelector("#ctool");
    gBoard = el("g", {}, root); gWires = el("g", {}, root); gParts = el("g", {}, root);
    tmpWire = el("path", {stroke: "#5aa9ff", "stroke-width": 2, "stroke-dasharray": "5 4", fill: "none", "pointer-events": "none"}, root);
    tip = document.getElementById("tip");
    drawBoard();
    const menu = container.querySelector("#addMenu");
    document.addEventListener("pointerdown", e => { if (!menu.contains(e.target)) menu.open = false; });
    container.querySelectorAll("[data-add]").forEach(b => b.onclick = () => {
      menu.open = false;
      addPart(b.dataset.add);
    });
    container.querySelectorAll("[data-zoom]").forEach(b => b.onclick = () => {
      if (b.dataset.zoom === "fit") return fit();
      const {width,height} = svg.getBoundingClientRect();
      const old = view.k;
      view.k = Math.max(.25, Math.min(4, old * (b.dataset.zoom === "in" ? 1.2 : 1/1.2)));
      view.x += width/2 * (1/old - 1/view.k);
      view.y += height/2 * (1/old - 1/view.k);
      applyView();
    });
    container.querySelector("#cauto").onclick = autoWire;
    container.querySelector("#cclear").onclick = () => { if (confirm("Remove all parts and wires?")) { M = {parts: [], wires: []}; sel = null; redraw(); save(); } };
    container.querySelector("#csound").onclick = e => { soundOn = !soundOn; e.currentTarget.innerHTML = icon(soundOn ? "sound" : "mute"); e.currentTarget.setAttribute("aria-pressed",soundOn); if (!soundOn) for (const k in oscs) sound(k, false); };
    container.querySelector("#cexp").onclick = () => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(M, null, 1)], {type: "application/json"})); a.download = "circuit.json"; a.click(); };
    container.querySelector("#cimp").onclick = () => container.querySelector("#cfile").click();
    container.querySelector("#cfile").onchange = async e => { const f = e.target.files[0]; if (!f) return; try { load(JSON.parse(await f.text())); save(); } catch (x) { alert("Not a circuit file."); } e.target.value = ""; };
    svg.addEventListener("mousedown", onDown); addEventListener("mousemove", onMove); addEventListener("mouseup", onUp);
    svg.addEventListener("contextmenu", e => { e.preventDefault(); if (wiring) { wiring = null; tmpWire.setAttribute("d", ""); } });
    svg.addEventListener("wheel", e => { e.preventDefault(); const w = toWorld(e), f = e.deltaY < 0 ? 1.12 : 1 / 1.12; view.k = Math.min(4, Math.max(0.35, view.k * f));
      const r = svg.getBoundingClientRect(); view.x = w[0] - (e.clientX - r.left) / view.k; view.y = w[1] - (e.clientY - r.top) / view.k; applyView(); }, {passive: false});
    addEventListener("keydown", e => {
      if (!container.offsetParent || /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
      if (e.key === "Delete" || e.key === "Backspace") { del(); e.preventDefault(); }
      if (e.key === "r" || e.key === "R") rotateSel();
      if (e.key === "Escape") menu.open = false;
      if (e.key === "Escape" && wiring) { wiring = null; tmpWire.setAttribute("d", ""); }
    });
    new ResizeObserver(fit).observe(svg);
    fit();
  }
  function fit() { const r = svg.getBoundingClientRect(); if (!r.width) return;
    const xs = [BX - 30, BX + BW + 30, ...M.parts.map(p => p.x - 60), ...M.parts.map(p => p.x + 60)], ys = [BY - 40, BY + BH + 40, ...M.parts.map(p => p.y - 70), ...M.parts.map(p => p.y + 70)];
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    view.k = Math.min(r.width / (x1 - x0), Math.max(65,r.height - 88) / (y1 - y0 - 58), 2.2); view.x = (x0 + x1) / 2 - r.width / view.k / 2; view.y = (y0 + y1) / 2 - r.height / view.k / 2; applyView(); }
  function load(c) {
    M = c && c.parts ? c : {parts: [], wires: []};
    nextId = 1 + Math.max(0, ...M.parts.map(p => +p.id.slice(1) || 0)); sel = null; redraw(); setTimeout(fit, 30);
  }
  return {init, load, fit, setState: (s, an) => { S = s; AN = an; update(); }, model: () => M};
})();
