// Shared controls for the simulator workspace.
const studioIcons = {
  new:"M14 3H5v18h14V8z M14 3v6h5 M12 11v6m-3-3h6",
  folder:"M3 19V5h7l2 3h9v3 M3 19l3-8h16l-3 8z",
  layers:"M2 7l10-5 10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5",
  book:"M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
  play:"M6 3l14 9L6 21z", pause:"M6 4h4v16H6zM14 4h4v16h-4z", stop:"M5 5h14v14H5z",
  restart:"M3 4v6h6 M3 10a9 9 0 118 11",
  settings:"M9 5l1-3h4l1 3 3 1 2 0 2 4-2 2 1 4-3 3-3-1-1 4h-4l-1-4-3 1-3-3 1-4-2-2 2-4h2z M16 12a4 4 0 11-8 0 4 4 0 118 0",
  help:"M22 12a10 10 0 11-20 0 10 10 0 1120 0 M9 9a3 3 0 116 0c0 3-3 2-3 5m0 3v.1",
  paste:"M9 5H5v16h14V5h-4 M9 3h6v4H9z M9 12h6m-6 4h4",
  search:"M17 10a7 7 0 11-14 0 7 7 0 1114 0 M15 15l6 6",
  save:"M4 3h13l4 4v14H3V3z M8 3v6h8V3M8 21v-8h8v8",
  up:"M6 15l6-6 6 6", down:"M6 9l6 6 6-6", close:"M5 5l14 14M19 5L5 19",
  alert:"M22 12a10 10 0 11-20 0 10 10 0 1120 0M12 7v6m0 4v.1",
  chip:"M5 5h14v14H5z M9 9h6v6H9z M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3M19 9h3m-3 6h3",
  circuit:"M3 3h6v6H3z M15 15h6v6h-6z M9 6h9v9M6 9v9h5",
  sliders:"M3 7h4m4 0h10M3 17h10m4 0h4M7 5h4v4H7zM13 15h4v4h-4z",
  error:"M22 12a10 10 0 11-20 0 10 10 0 1120 0M9 9l6 6m0-6l-6 6",
  warning:"M12 3L2 21h20z M12 10v4m0 3v.1",
  signals:"M2 13h4V5h6v14h6v-8h4", timers:"M20 14a8 8 0 11-16 0 8 8 0 1116 0 M12 10v4l3 2M10 2h4m-2 0v4m6 2 2-2",
  rtos:"M3 5h18v5H3zM3 14h18v5H3zM7 7.5h1M7 16.5h1",
  console:"M4 6l6 6-6 6m9 0h7", check:"M4 12l5 5L20 6", gen:"M7 7l-5 5 5 5m10-10 5 5-5 5M14 4l-4 16",
  log:"M5 3h14v18H5zM9 8h6m-6 4h6m-6 4h4",
  plus:"M12 4v16M4 12h16", minus:"M4 12h16", fit:"M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6",
  wire:"M14 2L4 14h7l-1 8 10-12h-7z", trash:"M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  mute:"M3 9h4l5-5v16l-5-5H3zM16 10l5 5m0-5l-5 5", sound:"M3 9h4l5-5v16l-5-5H3zM16 9q3 3 0 6m3-9q6 6 0 12",
  export:"M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5", import:"M12 15V3M7 8l5-5 5 5M4 16v5h16v-5"
};
function icon(name) {
  const fill = ["play","stop","pause"].includes(name) ? "currentColor" : "none";
  return '<svg class="ico" aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" fill="'+fill+'" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+studioIcons[name]+'"/></svg>';
}
function setProblemPanel(open) {
  $("problems").classList.toggle("collapsed", !open);
  $("problemToggle").setAttribute("aria-expanded", String(open));
}
function updateControls(st) {
  const pause = $("bpause"), paused = st === "paused";
  if (pause.dataset.icon !== (paused ? "play" : "pause")) {
    pause.dataset.icon = paused ? "play" : "pause";
    pause.innerHTML = icon(pause.dataset.icon);
    pause.title = paused ? "Resume" : "Pause";
    pause.setAttribute("aria-label", pause.title);
  }
  $("brun").disabled = st === "building" || st === "starting";
  const clk = S.ready ? S.clocks?.sysclk : AN?.analysis.clocks.sysclk;
  $("sysclk").textContent = clk ? fmtHz(clk) : "";
}
function notifyEditor(text) {
  flashMsg = {text, until: Date.now()+3000};
  $("msgbar").textContent = text;
}
function updateCursor() {
  const pos = code.selectionDirection === "backward" ? code.selectionStart : code.selectionEnd;
  const before = code.value.slice(0, pos), row = before.split("\n").length;
  $("cursor").textContent = "Ln " + row + ", Col " + (pos-before.lastIndexOf("\n"));
  for (const layer of [hl, gut]) {
    layer.querySelector(".current")?.classList.remove("current");
    layer.children[row-1]?.classList.add("current");
  }
}
// A lightweight outline for CubeMX-style C function definitions.
// Keep newlines in comments so line numbers still map to the source.
function showFunctions() {
  const src = code.value.replace(/\/\*[\s\S]*?\*\/|\/\/[^\n]*|^[ \t]*#.*$/gm,
    text => text.replace(/[^\n]/g," "));
  const items = [];
  const definitions = /^[ \t]*(?:\w+[ \t*]+)+(\w+)\s*\([^;{}]*\)\s*\{/gm;
  for (const match of src.matchAll(definitions)) {
    const line = src.slice(0,match.index).split("\n").length;
    items.push({html:icon("gen")+" "+esc(match[1])+"()<span>Ln "+line+"</span>",
      go:()=>gotoLine(W.active,line)});
  }
  if (!items.length) return notifyEditor("No function definitions found in this file");
  menu($("symbols"),items);
}
function initStudio() {
  document.querySelectorAll("[data-icon]").forEach(b => {
    b.insertAdjacentHTML("afterbegin",icon(b.dataset.icon));
    if (b.title) b.setAttribute("aria-label",b.title);
  });
  $("symbols").onclick = showFunctions;
  $("problemToggle").onclick = () => setProblemPanel($("problems").classList.contains("collapsed"));
  $("saveButton").onclick = async () => { if (await save()) notifyEditor("Workspace saved"); };
  document.addEventListener("selectionchange", () => { if (document.activeElement === code) updateCursor(); });
  const bar = $("findbar"), q = $("query");
  function find(step = 0) {
    const hits = [], term = q.value.toLowerCase(), src = code.value.toLowerCase();
    if (term) for (let p=src.indexOf(term); p>=0; p=src.indexOf(term,p+term.length)) hits.push(p);
    let idx = hits.findIndex(p => p>=code.selectionStart);
    if (idx<0) idx=0;
    if (hits.length && (step<0 || (step>0 && hits[idx]===code.selectionStart))) {
      idx=(idx+step+hits.length)%hits.length;
    }
    $("matches").textContent = hits.length ? (idx+1)+" / "+hits.length : term ? "No results" : "";
    if (!hits.length) return;
    const pos = hits[idx], line = src.slice(0,pos).split("\n").length;
    code.setSelectionRange(pos, pos+term.length);
    code.scrollTop = (line-1)*19-code.clientHeight/2+18;
    code.scrollLeft = (pos-src.lastIndexOf("\n",pos-1)-1)*7.15-code.clientWidth/2;
    syncScroll(); updateCursor();
  }
  $("findButton").onclick = () => {
    const selection = code.value.slice(code.selectionStart,code.selectionEnd);
    if (selection && !selection.includes("\n")) q.value=selection;
    bar.hidden=false; q.focus(); q.select(); find();
  };
  $("closeFind").onclick = () => { bar.hidden=true; code.focus(); };
  $("nextMatch").onclick = () => find(1);
  $("prevMatch").onclick = () => find(-1);
  q.oninput = () => find();
  q.onkeydown = e => { if (e.key==="Enter") find(e.shiftKey?-1:1); };
  document.addEventListener("keydown", e => {
    if (e.ctrlKey && e.shiftKey && e.key.toLowerCase()==="o" && !$("modal").offsetWidth) {
      e.preventDefault(); showFunctions();
    } else if (e.ctrlKey && e.key.toLowerCase()==="f" && !$("modal").offsetWidth) {
      e.preventDefault(); $("findButton").click();
    } else if (e.key==="Escape" && !bar.hidden) $("closeFind").click();
  });
}
