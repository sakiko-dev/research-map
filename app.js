const $=s=>document.querySelector(s);
const viewport=$("#viewport"), cardsEl=$("#cards"), wires=$("#wires"), statusEl=$("#status");
let state={cards:[],links:[]}, drag=null, moved=false;

async function api(url,opt={}){
  const r=await fetch(url,opt);
  if(!r.ok) throw new Error(await r.text());
  return r.json();
}
async function load(){
  state=await api("/api/state");
  render();
  if(state.cards.length) center();
}
function esc(s){return String(s||"").replace(/[&<>"']/g,m=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[m]))}
function card(id){return state.cards.find(x=>x.id===id)}

function render(){
  cardsEl.innerHTML="";
  for(const c of state.cards){
    const e=document.createElement("div");
    e.className="card"; e.dataset.id=c.id; e.style.left=c.x+"px"; e.style.top=c.y+"px";
    const meta=[c.authors,c.year].filter(Boolean).join(" · ");
    e.innerHTML=`<b>${esc(c.title)}</b>${meta?`<div class="meta">${esc(meta)}</div>`:""}<div class="summary">${esc(c.summary)}</div><div class="tags">${esc(c.tags)}</div>`;
    e.onpointerdown=pointerDown; e.onpointerup=pointerUp;
    cardsEl.appendChild(e);
  }
  draw(); search();
}
function path(d,cls){
  const p=document.createElementNS("http://www.w3.org/2000/svg","path");
  p.setAttribute("d",d); p.setAttribute("class",cls); return p;
}
function draw(){
  wires.innerHTML="";
  for(const l of state.links){
    const a=document.querySelector(`.card[data-id="${l.source_id}"]`);
    const b=document.querySelector(`.card[data-id="${l.target_id}"]`);
    if(!a||!b) continue;
    const x1=a.offsetLeft+a.offsetWidth/2,y1=a.offsetTop+a.offsetHeight/2;
    const x2=b.offsetLeft+b.offsetWidth/2,y2=b.offsetTop+b.offsetHeight/2;
    const d=`M${x1},${y1} L${x2},${y2}`;
    const h=path(d,"edgehit"); h.style.pointerEvents="stroke";
    h.onclick=async()=>{if(confirm("この関連線を削除しますか？")){await api(`/api/links/${l.id}`,{method:"DELETE"});await load();}};
    wires.appendChild(h); wires.appendChild(path(d,"edge"));
  }
}
function pointerDown(e){
  const el=e.currentTarget,c=card(+el.dataset.id);
  el.setPointerCapture(e.pointerId);
  drag={el,c,sx:e.clientX,sy:e.clientY,ox:c.x,oy:c.y}; moved=false; el.classList.add("dragging");
  el.onpointermove=ev=>{
    const dx=ev.clientX-drag.sx,dy=ev.clientY-drag.sy;
    if(Math.abs(dx)+Math.abs(dy)>5)moved=true;
    c.x=Math.max(0,drag.ox+dx); c.y=Math.max(0,drag.oy+dy);
    el.style.left=c.x+"px"; el.style.top=c.y+"px"; draw();
  };
}
async function pointerUp(){
  if(!drag)return;
  drag.el.classList.remove("dragging"); drag.el.onpointermove=null;
  if(moved) await api(`/api/cards/${drag.c.id}`,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({x:drag.c.x,y:drag.c.y})});
  else openEditor(drag.c);
  drag=null;
}
function openEditor(c){
  $("#editId").value=c.id; $("#titleInput").value=c.title;
  $("#titleEnInput").value=c.title_en||c.title||"";
  $("#authorsInput").value=c.authors||""; $("#yearInput").value=c.year||"";
  $("#summaryInput").value=c.summary;
  $("#tagsInput").value=c.tags; $("#detailsInput").value=c.details; $("#urlInput").value=c.url;
  $("#purposeInput").value=c.purpose||""; $("#methodsInput").value=c.methods||"";
  $("#resultsInput").value=c.results||""; $("#conclusionInput").value=c.conclusion||"";
  $("#relationInput").value=c.relation||""; $("#aiState").textContent=c.ai_status||"未AI解析";
  const paperLink=$("#openPaper"); paperLink.href=c.url||"#"; paperLink.style.display=c.url?"inline":"none";
  $("#editor").showModal();
}
$("#closeBtn").onclick=()=>$("#editor").close();
$("#editorForm").onsubmit=async e=>{
  e.preventDefault();
  const id=+$("#editId").value;
  const d={
    title_en:$("#titleEnInput").value,
    authors:$("#authorsInput").value,
    year:$("#yearInput").value,
    summary:$("#summaryInput").value,
    tags:$("#tagsInput").value,
    purpose:$("#purposeInput").value,
    methods:$("#methodsInput").value,
    results:$("#resultsInput").value,
    conclusion:$("#conclusionInput").value,
    relation:$("#relationInput").value
  };
  await api(`/api/cards/${id}/fields`,{
    method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify(d)
  });
  // Save the user's memo/URL too.
  await api(`/api/cards/${id}`,{
    method:"PUT",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({
      title:$("#titleInput").value,
      details:$("#detailsInput").value,
      url:$("#urlInput").value
    })
  });
  $("#editor").close(); await load();
};
$("#deleteBtn").onclick=async()=>{
  const id=+$("#editId").value;
  if(!confirm("論文カードを削除しますか？"))return;
  await api(`/api/cards/${id}`,{method:"DELETE"}); $("#editor").close(); await load();
};

async function uploadFiles(files){
  const pdfs=[...files].filter(f=>f.name.toLowerCase().endsWith(".pdf"));
  if(!pdfs.length){statusEl.textContent="PDFが選択されていません";return;}
  statusEl.textContent=`${pdfs.length}報を読み込み中…`;
  const fd=new FormData(); pdfs.forEach(f=>fd.append("files",f,f.name));
  try{
    const r=await api("/api/upload_pdfs",{method:"POST",body:fd});
    statusEl.textContent=`${r.imported.length}報を取り込みました`;
    await load();
    autoArrange();
  }catch(e){statusEl.textContent="PDF読み込みエラー："+e.message; console.error(e);}
}
$("#folderInput").addEventListener("change",e=>uploadFiles(e.target.files));
$("#fileInput").addEventListener("change",e=>uploadFiles(e.target.files));
$("#analyzeBtn").onclick=async()=>{statusEl.textContent="無料解析中…";await api("/api/auto_analyze",{method:"POST"});await load();autoArrange();statusEl.textContent="無料解析しました";};

function autoArrange(){
  const n=state.cards.length;if(!n)return;
  const pos={};
  state.cards.forEach((c,i)=>{const a=2*Math.PI*i/n;pos[c.id]={x:1400+500*Math.cos(a),y:950+420*Math.sin(a),vx:0,vy:0};});
  for(let iter=0;iter<220;iter++){
    for(let i=0;i<n;i++)for(let j=i+1;j<n;j++){
      const a=state.cards[i].id,b=state.cards[j].id,p=pos[a],q=pos[b];
      const dx=q.x-p.x,dy=q.y-p.y,dist=Math.sqrt(dx*dx+dy*dy)+1,rep=90000/(dist*dist);
      p.vx-=rep*dx/dist;p.vy-=rep*dy/dist;q.vx+=rep*dx/dist;q.vy+=rep*dy/dist;
    }
    for(const l of state.links){
      const p=pos[l.source_id],q=pos[l.target_id];if(!p||!q)continue;
      const dx=q.x-p.x,dy=q.y-p.y,dist=Math.sqrt(dx*dx+dy*dy)+1,target=240-(Math.min(.6,l.score||.1)*120),spring=(dist-target)*.005;
      p.vx+=spring*dx/dist;p.vy+=spring*dy/dist;q.vx-=spring*dx/dist;q.vy-=spring*dy/dist;
    }
    for(const c of state.cards){const p=pos[c.id];p.vx*=.82;p.vy*=.82;p.x+=p.vx;p.y+=p.vy;p.x=Math.max(120,Math.min(2550,p.x));p.y=Math.max(120,Math.min(1800,p.y));}
  }
  const jobs=[];
  for(const c of state.cards){c.x=pos[c.id].x;c.y=pos[c.id].y;jobs.push(api(`/api/cards/${c.id}`,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({x:c.x,y:c.y})}));}
  Promise.all(jobs).then(()=>{render();center();});
}
$("#arrangeBtn").onclick=autoArrange;
function center(){
  if(!state.cards.length)return;
  const xs=state.cards.map(c=>c.x),ys=state.cards.map(c=>c.y);
  viewport.scrollLeft=(Math.min(...xs)+Math.max(...xs))/2-viewport.clientWidth/2;
  viewport.scrollTop=(Math.min(...ys)+Math.max(...ys))/2-viewport.clientHeight/2;
}
function search(){
  const q=$("#search").value.trim().toLowerCase();
  document.querySelectorAll(".card").forEach(e=>{
    const c=card(+e.dataset.id),t=[c.title,c.summary,c.tags,c.details].join(" ").toLowerCase();
    e.classList.toggle("dim",!!q&&!t.includes(q));
  });
}
$("#search").oninput=search;
$("#urlBtn").onclick=async()=>{statusEl.textContent="DOI / URLを取得中…";try{const r=await api("/api/resolve_urls",{method:"POST"});await load();statusEl.textContent=`DOI / URL取得：${r.updated}報を更新しました`;}catch(e){statusEl.textContent="URL取得エラー："+e.message;}};
$("#aiOneBtn").onclick=async()=>{const id=+$("#editId").value;statusEl.textContent="ローカルAI解析中…";try{await api(`/api/ai_analyze/${id}`,{method:"POST"});$("#editor").close();await load();statusEl.textContent="無料ローカルAI解析が完了しました";}catch(e){statusEl.textContent="AI解析エラー："+e.message;}};
$("#aiAllBtn").onclick=async()=>{
  if(!confirm("PC内の無料ローカルAIで未解析論文を整理します。外部AI API料金は発生しません。続けますか？"))return;
  statusEl.textContent="ローカルAI解析中…";
  try{const r=await api("/api/ai_analyze_all",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({force:false})});await load();autoArrange();statusEl.textContent=`無料ローカルAI解析完了：${r.done.length}報 / 失敗 ${r.failed.length}報`;}catch(e){statusEl.textContent="AI解析エラー："+e.message;}
};
api("/api/ai_status").then(s=>{
  statusEl.textContent=s.connected
    ? `無料ローカルAI接続済み（${s.model}）— 外部AI API料金 0円`
    : "ローカルAI未起動 — Ollamaを起動すると無料AI要約が使えます";
}).catch(()=>{});
load().catch(e=>{statusEl.textContent="初期化エラー："+e.message;console.error(e);});

const repairBtn=document.querySelector("#repairTitlesBtn");
if(repairBtn){
  repairBtn.addEventListener("click",async()=>{
    if(!confirm("ファイル名になっている論文タイトルだけを、保存済みPDFから再取得します。AIはタイトルを変更しません。")) return;
    const old=repairBtn.textContent; repairBtn.disabled=true; repairBtn.textContent="再取得中…";
    try{
      const r=await api("/api/repair_titles",{method:"POST"});
      alert(`タイトル再取得: ${r.fixed.length}報 / 変更不要: ${r.skipped.length}報 / 未特定: ${r.failed.length}報`);
      await load();
    }catch(e){ alert("タイトル再取得エラー: "+e.message); }
    finally{ repairBtn.disabled=false; repairBtn.textContent=old; }
  });
}

async function addFreeNode(kind){
  await api("/api/add_free_node",{method:"POST",body:JSON.stringify({
    card_type:kind,title:kind==="note"?"メモ":"図形",x:520,y:360,
    color:kind==="note"?"#fff1a8":"#dff3ff",shape:kind==="note"?"sticky":"rounded"
  })});
  await load();
}
document.querySelector("#addNoteBtn")?.addEventListener("click",()=>addFreeNode("note"));
document.querySelector("#addShapeBtn")?.addEventListener("click",()=>addFreeNode("shape"));

document.querySelector("#saveAllFieldsBtn")?.addEventListener("click", async ()=>{
  try{
    const cid=+document.querySelector("#editId").value;
    if(!cid){ alert("編集する論文カードを選択してください。"); return; }
    const val=s=>document.querySelector(s)?.value ?? "";
    const data={
      title_en:val("#titleEnInput"), authors:val("#authorsInput"), year:val("#yearInput"),
      summary:val("#summaryInput"), tags:val("#tagsInput"), purpose:val("#purposeInput"),
      methods:val("#methodsInput"), results:val("#resultsInput"),
      conclusion:val("#conclusionInput"), relation:val("#relationInput")
    };
    await api(`/api/cards/${cid}/fields`,{
      method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)
    });
    await api(`/api/cards/${cid}`,{
      method:"PUT",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({title:val("#titleInput")})
    });
    await load();
    const updated=card(cid); if(updated) openEditor(updated);
    alert("10項目すべて保存しました。");
  }catch(e){ alert("保存エラー: "+e.message); }
});

document.querySelector("#exportRenderBtn")?.addEventListener("click",()=>{
  window.location.href="/api/export_render";
});
document.querySelector("#importRenderBtn")?.addEventListener("click",async()=>{
  const f=document.querySelector("#importRenderFile")?.files?.[0];
  if(!f){alert("PC版から書き出したZIPを選択してください。");return;}
  if(!confirm("現在のRender側マップを、選択したPC版データで置き換えますか？"))return;
  const fd=new FormData(); fd.append("file",f);
  const r=await fetch("/api/import_render",{method:"POST",body:fd});
  const d=await r.json();
  if(!r.ok){alert("読み込みエラー: "+(d.error||"不明"));return;}
  alert("読み込みました。");
  location.reload();
});
