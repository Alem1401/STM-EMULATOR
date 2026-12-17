// Logic analyzer. Event timestamps and the horizontal scale are in simulated milliseconds.
let scopeWindow = 2000;
function initScope(panel) {
  panel.innerHTML = '<div class="scopebar"><span id="capture"></span><span class="grow"></span>' +
    '<label for="lawin">Window</label><select id="lawin">' +
    [20,100,500,1000,2000,5000,10000].map(ms =>
      '<option value="'+ms+'">'+(ms>=1000 ? ms/1000+" s" : ms+" ms")+'</option>').join("") +
    '</select></div><canvas id="la" aria-label="GPIO levels over simulated time"></canvas>';
  $("lawin").value = scopeWindow;
  $("lawin").onchange = e => { scopeWindow = +e.target.value; drawLA(); };
  const cv = $("la");
  cv.onmousemove = e => { cv.hover = e.offsetX; drawLA(); };
  cv.onmouseleave = () => { cv.hover = null; drawLA(); };
}
function drawLA() {
  const cv = $("la");
  if (!cv || !cv.clientWidth) return;
  const live = S?.ready && S.pins;
  const pins = live || AN?.analysis.pins || {};
  const names = sortPins(Object.keys(pins).filter(k => pins[k].mode !== "analog" &&
    (!live || (!["A13","A14"].includes(k) && (!isDefault(k,pins[k]) || edges[k]?.length)))));
  const state = live ? (S.running ? "Live" : "Paused") : "Run to capture";
  const width = cv.clientWidth, dpr = devicePixelRatio;
  const available = cv.parentNode.clientHeight - $("capture").parentNode.offsetHeight - 15;
  const row = Math.max(42, Math.min(84, Math.floor((available-26)/Math.max(1,names.length))));
  const height = Math.max(80, available, row*names.length+26);
  const signature = [width,height,dpr,state,names.map(k=>[k,pins[k].mode,pins[k].level,labelOf(k)]),scopeWindow,cv.hover,S?.gen,S?.t,S?.seq].join("|");
  if (signature===cv.last) return;
  cv.last=signature;
  const bar = $("capture");
  bar.textContent=state;
  bar.classList.toggle("active",!!live && S.running);
  cv.setAttribute("aria-label",state+" · "+names.map(k=>"P"+k).join(", "));
  if (cv.width!==Math.round(width*dpr)) cv.width=Math.round(width*dpr);
  if (cv.height!==Math.round(height*dpr)) cv.height=Math.round(height*dpr);
  cv.style.height=height+"px";
  const ctx=cv.getContext("2d");
  ctx.setTransform(dpr,0,0,dpr,0,0);
  ctx.clearRect(0,0,width,height);
  const left=width<480?90:122, right=width-18, bottom=height-26;
  const end=live?S.t:0, start=Math.max(0,end-scopeWindow);
  const x=t=>left+(t-start)/scopeWindow*(right-left);
  const hover=live && cv.hover>=left && cv.hover<=x(end);
  const time=hover ? start+(cv.hover-left)/(right-left)*scopeWindow : end;
  function line(x1,y1,x2,y2,color) {
    ctx.strokeStyle=color; ctx.lineWidth=1; ctx.beginPath();
    ctx.moveTo(x1,y1); ctx.lineTo(x2,y2); ctx.stroke();
  }
  ctx.font="11px Consolas, monospace"; ctx.textBaseline="middle";
  const ticks = (right-left) >= (end>=10000 ? 76 : 64)*8 ? 8 : (width<440 ? 2 : 4);
  for (let i=0;i<=ticks*2;i++) {
    const px=left+(right-left)*i/(ticks*2);
    line(px,0,px,bottom,i%2?"#18232f":"#263343");
    if (i%2) continue;
    ctx.textAlign=i===0?"left":i===ticks*2?"right":"center";
    ctx.fillStyle="#92a4ba";
    const t=start+scopeWindow*i/(ticks*2);
    ctx.fillText(scopeWindow>=1000?(t/1000).toFixed(3)+"s":+t.toFixed(2)+"ms",px,bottom+14);
  }
  ctx.textAlign="left";
  if (!names.length) ctx.fillText(live?"Waiting for GPIO activity":"No digital pins configured",left+12,24);
  names.forEach((k,i)=>{
    const mid=(i+.5)*row, high=mid-row*.25, low=mid+row*.25;
    const color=["#4ce8c3","#ab96ff","#ffc35a","#66baff","#ff8989"][i%5];
    line(0,(i+1)*row,right,(i+1)*row,"#253040");
    ctx.fillStyle=color; ctx.fillRect(1,mid-12,3,24);
    ctx.font="bold 13px Consolas, monospace";
    ctx.fillText("P"+k,13,mid-7);
    ctx.font="11px Consolas, monospace";
    ctx.fillStyle="#92a4ba";
    const freq=live && pinFreq(k);
    ctx.fillText(freq?fmtHz(freq):labelOf(k)||pins[k].mode,13,mid+9,left-19);
    if (!live) {
      ctx.setLineDash([5,5]); line(left,mid,right,mid,color+"66"); ctx.setLineDash([]); return;
    }
    const data=edges[k]||[];
    let v=data.length ? 1-data[0][1] : pins[k].level, j=0;
    while (j<data.length && data[j][0]<=start) v=data[j++][1];
    let inspected=v;
    ctx.strokeStyle=color; ctx.lineWidth=1.8;
    ctx.beginPath(); ctx.moveTo(left,v?high:low);
    for (;j<data.length;j++) {
      const [t,next]=data[j];
      if (t>end) break;
      ctx.lineTo(x(t),v?high:low); v=next;
      ctx.lineTo(x(t),v?high:low);
      if (t<=time) inspected=v;
    }
    ctx.lineTo(x(end),v?high:low); ctx.stroke();
    ctx.lineTo(x(end),low); ctx.lineTo(left,low);
    ctx.fillStyle=color+"19"; ctx.fill();
    ctx.fillStyle=color; ctx.fillText(inspected?"HIGH":"LOW",left-34,mid-7);
  });
  if (hover) {
    line(cv.hover,0,cv.hover,bottom,"#dfebff");
    const label=time.toFixed(2)+" ms", w=ctx.measureText(label).width+12;
    const l=Math.min(width-w,cv.hover-w/2);
    ctx.fillStyle="#dfeaff"; ctx.fillRect(l,bottom,w,22);
    ctx.fillStyle="#121923"; ctx.fillText(label,l+6,bottom+11);
  }
}
