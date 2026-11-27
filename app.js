const $ = s => document.querySelector(s);
const docsEl = $("#documents"), convo = $("#conversation");
async function api(url, opts={}) {
  const r = await fetch(url, opts);
  const data = await r.json().catch(()=>({detail:"Ошибка сервера"}));
  if(!r.ok) throw new Error(data.detail || "Ошибка запроса");
  return data;
}
function esc(s){return String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
async function refresh(){
  const docs = await api("/api/documents");
  docsEl.innerHTML = docs.length ? docs.map(d=>`<div class="doc"><div class="fileicon">DOC</div><div class="docinfo"><b title="${esc(d.name)}">${esc(d.name)}</b><small>${d.chunks} фрагм. · добавлен в базу</small></div><button class="remove" title="Удалить" data-id="${d.id}">×</button></div>`).join("") : '<div class="empty">Пока нет документов</div>';
  $("#count").textContent=docs.length;
  $("#fragments").textContent=docs.reduce((n,d)=>n+d.chunks,0)+" фрагментов";
}
async function upload(fileList){
  if(!fileList.length)return;
  const fd=new FormData(); [...fileList].forEach(f=>fd.append("files",f));
  try{const r=await api("/api/upload",{method:"POST",body:fd}); await refresh(); addMessage("СИСТЕМА",`Загружено: ${r.added.map(x=>x.name).join(", ")}. Теперь можно задавать вопросы.`);}
  catch(e){addMessage("ОШИБКА",e.message,true);}
  $("#files").value="";
}
$("#files").addEventListener("change",e=>upload(e.target.files));
$("#drop").addEventListener("dragover",e=>{e.preventDefault();e.currentTarget.style.borderColor="#83d6c1"});
$("#drop").addEventListener("dragleave",e=>e.currentTarget.style.borderColor="");
$("#drop").addEventListener("drop",e=>{e.preventDefault();e.currentTarget.style.borderColor="";upload(e.dataTransfer.files)});
docsEl.addEventListener("click",async e=>{const b=e.target.closest("[data-id]");if(!b)return;try{await api("/api/documents/"+b.dataset.id,{method:"DELETE"});await refresh()}catch(err){addMessage("ОШИБКА",err.message,true)}});
function addMessage(who, text, error=false, sources=[]){
  const welcome=convo.querySelector(".welcome");if(welcome)welcome.remove();
  const el=document.createElement("div");el.className="message";
  el.innerHTML=`<div class="who">${esc(who)}</div><div class="body ${error?'error':''}">${esc(text)}</div>`;
  if(sources.length){const box=document.createElement("div");box.className="sources";box.innerHTML="<b>ИСТОЧНИКИ В ДОКУМЕНТАХ</b>"+sources.map(s=>`<div class="source"><strong>${esc(s.file)} · стр. ${s.page}</strong><br>${esc(s.excerpt)}</div>`).join("");el.append(box)}
  convo.append(el);convo.scrollTop=convo.scrollHeight;
}
async function ask(q){
  if(!q.trim())return;
  addMessage("ТВОЙ ВОПРОС",q);
  const wait=document.createElement("div");wait.className="typing";wait.textContent="LAW AI анализирует документы…";convo.append(wait);convo.scrollTop=convo.scrollHeight;
  $("#question").value="";
  try{const r=await api("/api/ask",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({question:q})});wait.remove();addMessage("LAW AI",r.answer,false,r.sources);}
  catch(e){wait.remove();addMessage("ОШИБКА",e.message,true);}
}
$("#askForm").addEventListener("submit",e=>{e.preventDefault();ask($("#question").value)});
$("#question").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();$("#askForm").requestSubmit()}});
document.querySelectorAll(".suggestions button").forEach(b=>b.addEventListener("click",()=>{$("#question").value=b.textContent;$("#question").focus()}));
refresh().catch(()=>{});
