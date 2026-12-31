"use strict";
const $ = s => document.querySelector(s);
// Solid white XMB-style glyphs (one per stage: preflight..sideload).
const _svg = p => `<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">${p}</svg>`;
const ICONS = [
  // 0 preflight - shield
  _svg(`<path d="M12 2.2 4.5 5v6c0 4.8 3.2 8.6 7.5 10.6C16.3 19.6 19.5 15.8 19.5 11V5L12 2.2z"/>`),
  // 1 prepare exploit - package/box
  _svg(`<path fill-rule="evenodd" d="M12 2.4 4 6.7v10.6L12 21.6l8-4.3V6.7L12 2.4zm0 2.5 5.3 2.9L12 10.7 6.7 7.8 12 4.9z"/>`),
  // 2 connect proxy - wi-fi
  _svg(`<g fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round"><path d="M4.5 9.6a11 11 0 0 1 15 0"/><path d="M7.6 13a6.8 6.8 0 0 1 8.8 0"/></g><circle cx="12" cy="17.4" r="1.7"/>`),
  // 3 update - up arrow
  _svg(`<path d="M12 3 5 11h4v8h6v-8h4L12 3z"/>`),
  // 4 root - open padlock
  _svg(`<path d="M6 10h8V7a3 3 0 0 0-5.8-1.1L6.4 5.2A5 5 0 0 1 16 7v3h1a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2z"/>`),
  // 5 decrypt - key
  _svg(`<path fill-rule="evenodd" d="M13.5 3a5.5 5.5 0 0 0-5.2 7.3L2.5 16.1V21h4.9l.6-.6V18.5h2V16.6l1.2-1.2A5.5 5.5 0 1 0 13.5 3zm2 2.6a1.6 1.6 0 1 1 0 3.2 1.6 1.6 0 0 1 0-3.2z"/>`),
  // 6 unlock bootloader - wrench
  _svg(`<path d="M20.8 6.7a5 5 0 0 1-6.5 4.8l-7.4 7.4a2.1 2.1 0 0 1-3-3l7.4-7.4a5 5 0 0 1 6.8-6.1l-3 3 1.9 1.9 3-3c.5.8.8 1.6.8 2.4z"/>`),
  // 7 build GSI - gear
  _svg(`<path fill-rule="evenodd" d="M19.4 13a7.5 7.5 0 0 0 0-2l2-1.6-2-3.4-2.4 1a7.3 7.3 0 0 0-1.7-1l-.4-2.6h-4l-.4 2.6a7.3 7.3 0 0 0-1.7 1l-2.4-1-2 3.4L4 11a7.5 7.5 0 0 0 0 2l-2 1.6 2 3.4 2.4-1c.5.4 1.1.7 1.7 1l.4 2.6h4l.4-2.6c.6-.3 1.2-.6 1.7-1l2.4 1 2-3.4L19.4 13zM12 15.5a3.5 3.5 0 1 1 0-7 3.5 3.5 0 0 1 0 7z"/>`),
  // 8 install/sideload - download into tray
  _svg(`<path d="M11 3h2v9h3.5L12 16.5 7.5 12H11V3zM5 18.5h14V21H5z"/>`),
];
let STAGES = [];
let pendingInstr = "";   // instruction cards emitted since the last prompt

/* ---- ambience: clock + rising particles ---- */
function tick(){
  const d = new Date();
  $("#clock").textContent =
    d.toLocaleTimeString([], {hour:"2-digit", minute:"2-digit"});
}
setInterval(tick, 1000); tick();

(function stars(){
  const host = $("#stars");
  for(let i=0;i<40;i++){
    const s = document.createElement("i");
    s.style.left = Math.random()*100 + "vw";
    s.style.animationDuration = (9 + Math.random()*16) + "s";
    s.style.animationDelay = (-Math.random()*20) + "s";
    s.style.transform = `scale(${0.5+Math.random()*1.6})`;
    host.appendChild(s);
  }
})();

/* ---- build ribbon + resume dropdown ---- */
async function init(){
  const meta = await (await fetch("/meta")).json();
  STAGES = meta.stages;
  const rib = $("#ribbon");
  const sel = $("#startAt");
  STAGES.forEach((name, i) => {
    const n = document.createElement("div");
    n.className = "node"; n.dataset.i = i;
    n.innerHTML = `<div class="ic">${ICONS[i]||"\u25CF"}</div><div class="nm">${name}</div>`;
    rib.appendChild(n);
    if(i >= 1){ // resume list only offers real stages (not preflight)
      const o = document.createElement("option");
      o.value = i - 1; o.textContent = `${i}. ${name}`;
      sel.appendChild(o);
    }
  });
  connect();
}

/* ---- console + cards ---- */
function logLine(text, level){
  const c = $("#console");
  const el = document.createElement("span");
  el.className = "l " + (level || "c");
  el.textContent = text;
  c.appendChild(el);
  // Cap the console DOM so a flood of progress lines can't freeze the page.
  while (c.childElementCount > 500) c.removeChild(c.firstChild);
  c.scrollTop = c.scrollHeight;
}
function addCard(html, cls){
  const d = document.createElement("div");
  d.className = "card " + (cls||"");
  d.innerHTML = html;
  $("#cards").appendChild(d);
  return d;
}
function clearCards(){ $("#cards").innerHTML = ""; }
// Show an instruction card AND remember it so the next prompt dialog repeats it
// on top of its buttons (otherwise the modal hides the instructions behind it).
function instr(html, cls){
  addCard(html, cls);
  pendingInstr += `<div class="card ${cls||""}">${html}</div>`;
}

function showStageView(){
  $("#welcome").hidden = true;
  $("#stageview").hidden = false;
}

function setStage(index, name){
  showStageView();
  clearCards();
  pendingInstr = "";
  $("#stageIcon").innerHTML = ICONS[index] || "";
  $("#stageName").textContent = `${index? index+". ":""}${name}`;
  const total = Math.max(1, STAGES.length - 1);        // 8 real stages
  $("#stageCount").textContent = index === 0 ? "Safety check" : `Step ${index} of ${total}`;
  $("#progressFill").style.width = Math.round((index/total)*100) + "%";
  document.querySelectorAll(".node").forEach(n => {
    const i = +n.dataset.i;
    n.classList.toggle("active", i === index);
    n.classList.toggle("done", i < index);
  });
  const node = document.querySelector(`.node[data-i="${index}"]`);
  if(node) node.scrollIntoView({inline:"center", behavior:"smooth", block:"nearest"});
}

function setBusy(on){ $("#busy").hidden = !on; }

/* ---- prompts / overlay ---- */
function send(obj){
  fetch("/cmd", {method:"POST", headers:{"Content-Type":"application/json"},
                 body:JSON.stringify(obj)});
}
function closeOverlay(){ $("#overlay").hidden = true; }

function showPrompt(ev){
  const ov = $("#overlay");
  // Repeat any instructions emitted since the last prompt, inside the dialog,
  // so the modal does not hide them. Then reset for the next prompt.
  const di = $("#dlgInstr");
  if(pendingInstr){ di.innerHTML = pendingInstr; di.hidden = false; }
  else { di.innerHTML = ""; di.hidden = true; }
  pendingInstr = "";
  $("#dlgText").textContent = ev.text || "";
  const sig = $("#dlgSignal");
  const inp = $("#dlgInput");
  const btns = $("#dlgButtons");
  sig.hidden = true; inp.hidden = true; btns.innerHTML = "";

  const button = (label, cls, val) => {
    const b = document.createElement("button");
    b.className = "xbtn " + (cls||""); b.textContent = label;
    b.onclick = () => { closeOverlay();
      send({type:"answer", value: typeof val === "function" ? val() : val}); };
    btns.appendChild(b); return b;
  };

  if(ev.ptype === "bool"){
    button("No", "", false);
    button("Yes", "primary", true);
  } else if(ev.ptype === "text"){
    inp.hidden = false; inp.value = ev.default || "";
    button("OK", "primary", () => inp.value);
    setTimeout(()=>inp.focus(), 30);
    inp.onkeydown = e => { if(e.key==="Enter"){ closeOverlay();
      send({type:"answer", value: inp.value}); } };
  } else if(ev.ptype === "signal"){
    sig.hidden = false; sig.textContent = ev.signal || "";
    button("Abort", "danger", false);
    button("I saw it \u2014 Confirm", "primary", true);
  } else { // continue
    button("Continue", "primary", true);
  }
  ov.hidden = false;
  if(ev.ptype !== "text") setTimeout(focusPrimary, 30);
}

/* ---- SSE ---- */
function connect(){
  const es = new EventSource("/events");
  es.onmessage = e => {
    const ev = JSON.parse(e.data);
    switch(ev.kind){
      case "log":   logLine(ev.text, ev.level); setBusy(true); break;
      case "stage": setStage(ev.index, ev.name); setBusy(true); break;
      case "manual":
        instr(`<h3>${esc(ev.title)}</h3><ol>${ev.lines.map(l=>`<li>${esc(l)}</li>`).join("")}</ol>`, "manual");
        break;
      case "danger":
        instr(`<h3>\u26A0 Important</h3>${ev.lines.map(l=>`<div>${esc(l)}</div>`).join("")}`, "danger");
        break;
      case "proxy":
        instr(`<small>On the Portal, set the HTTP proxy to</small>
                 <div class="addr">${esc(ev.ip)}:${ev.port}</div>
                 <small>Port ${ev.port}</small>`, "proxy");
        break;
      case "prompt":   setBusy(false); showPrompt(ev); break;
      case "resolved": closeOverlay(); break;
      case "wait_begin": setBusy(false); waitCard(ev.what); break;
      case "wait_end":
        if(window._waitCard){ window._waitCard.remove(); window._waitCard=null; }
        break;
      case "done":
        setBusy(false);
        if(ev.ok){ $("#progressFill").style.width="100%"; setTimeout(showFinish, 400); }
        else setTimeout(()=>doneScreen(false), 300);
        break;
    }
  };
  es.onerror = () => {}; // auto-reconnects
}

function waitCard(what){
  if(window._waitCard) window._waitCard.remove();
  const c = addCard(`<h3>Waiting\u2026</h3>
    <div>Watching the proxy for the expected signal (${esc(what||"")}).</div>
    <button class="xbtn" id="skipWait" style="margin-top:10px">Skip waiting</button>`, "");
  window._waitCard = c;
  c.querySelector("#skipWait").onclick = () => send({type:"skip"});
}

function doneScreen(ok){
  clearCards();
  addCard(ok
    ? `<h3 style="color:var(--ok)">\u2714 All steps complete</h3>
       <div>Reboot the Portal and enjoy Android 15.</div>`
    : `<h3 style="color:var(--bad)">Stopped</h3>
       <div>A step did not finish. Review the log above, fix the issue, then use
       <b>Advanced \u2192 resume at a step</b> to continue.</div>
       <button class="xbtn primary" style="margin-top:12px" onclick="location.reload()">Back to start</button>`,
    ok ? "proxy" : "danger");
}

function showFinish(){ closeOverlay(); $("#finish").hidden = false; }

function esc(s){ return String(s).replace(/[&<>]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;"}[c])); }

/* ---- keyboard / d-pad navigation (XMB feel) ---- */
const dlgButtons = () => [...document.querySelectorAll("#dlgButtons .xbtn")];
function setFocus(btn){
  dlgButtons().forEach(b => b.classList.remove("focus"));
  if(btn){ btn.classList.add("focus"); try{ btn.focus(); }catch(e){} }
}
function focusPrimary(){
  const b = document.querySelector("#dlgButtons .primary") || dlgButtons().slice(-1)[0];
  setFocus(b);
}
document.addEventListener("keydown", e => {
  // Welcome screen: Enter starts.
  if(!$("#welcome").hidden && e.key === "Enter"){ $("#startBtn").click(); return; }
  if($("#overlay").hidden) return;
  const typing = document.activeElement === $("#dlgInput");
  const btns = dlgButtons();
  if(!btns.length) return;
  let idx = btns.findIndex(b => b.classList.contains("focus"));
  if((e.key === "ArrowRight" || e.key === "ArrowLeft") && !typing){
    e.preventDefault();
    if(idx < 0) idx = 0;
    idx = (idx + (e.key === "ArrowRight" ? 1 : -1) + btns.length) % btns.length;
    setFocus(btns[idx]);
  } else if(e.key === "Enter" && !typing){
    e.preventDefault(); btns[idx >= 0 ? idx : btns.length - 1].click();
  } else if(e.key === "Escape"){
    e.preventDefault();
    (btns.find(b => b.classList.contains("danger")) || btns[0]).click();
  }
});

/* ---- start buttons ---- */
$("#startBtn").onclick    = () => send({type:"start", index:0});
$("#startAtBtn").onclick  = () => send({type:"start", index:+$("#startAt").value});

init();
