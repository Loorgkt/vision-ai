'use strict';
// R6: extensions/tools management panel — real statuses from the backend registry.
(function(){
 const $=id=>document.getElementById(id);
 function client(){
  try{
   const base=localStorage.getItem('visionBackendUrl')||'';
   const token=localStorage.getItem('visionBackendToken')||'';
   if(!base||!token)return null;
   return VisionBackendClient.create(base,token);
  }catch(_){return null;}
 }
 function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
 function notice(msg){const el=$('toolsNotice');if(el){el.textContent=msg;el.hidden=false;}}
 async function refresh(){
  const c=client();const list=$('toolsList');const journal=$('toolsJournal');
  if(!c){notice('Настройте backend в разделе «Настройки».');if(list)list.innerHTML='';return;}
  try{
   const data=await c.listTools();
   if(list)list.innerHTML=(data.tools||[]).map(t=>
    `<div class="tool-row" data-tool="${esc(t.name)}">
      <div><b>${esc(t.name)}</b><span class="muted"> — ${esc(t.description)}</span>
       <div class="hint">вызовов: ${t.calls}, ошибок: ${t.errors}</div></div>
      <label class="switch"><span>${t.enabled?'Включён':'Выключен'}</span>
       <input type="checkbox" data-toggle="${esc(t.name)}" ${t.enabled?'checked':''}></label>
     </div>`).join('');
   (data.tools||[]).forEach(t=>{
    const box=list.querySelector(`[data-toggle="${t.name}"]`);
    if(box)box.addEventListener('change',async()=>{
     try{await c.setToolEnabled(t.name,box.checked);await refresh();await loadJournal();}
     catch(err){notice('Ошибка: '+err.message);}
    });
   });
   const sel=$('toolsCallName');
   if(sel&&data.tools){const cur=sel.value;sel.innerHTML=(data.tools||[]).map(t=>`<option value="${esc(t.name)}">${esc(t.name)}</option>`).join('');if(cur)sel.value=cur;}
   notice('Статусы обновлены.');
  }catch(err){notice('Ошибка загрузки: '+err.message);}
 }
 async function loadJournal(){
  const c=client();const journal=$('toolsJournal');
  if(!c||!journal)return;
  try{
   const data=await c.toolJournal(15);
   journal.innerHTML='<div class="asidehead">ЖУРНАЛ ВЫЗОВОВ</div>'+(data.journal||[]).length?
    '<table class="tool-journal"><thead><tr><th>Инструмент</th><th>Итог</th><th>мс</th><th>Заметка</th></tr></thead><tbody>'+
    (data.journal||[]).slice().reverse().map(e=>
     `<tr><td>${esc(e.tool)}</td><td>${e.ok?'ok':'ошибка'}</td><td>${e.duration_ms}</td><td>${esc(e.note)}</td></tr>`).join('')+'</tbody></table>'
    :'<p class="hint">Вызовов ещё не было.</p>';
  }catch(err){journal.textContent='Ошибка журнала: '+err.message;}
 }
 async function runCall(){
  const c=client();const out=$('toolsCallResult');
  if(!c){notice('Настройте backend.');return;}
  const tool=$('toolsCallName').value;
  const text=$('toolsCallInput').value;
  if(!text.trim()){notice('Введите текст для проверки.');return;}
  out.textContent='Выполняется…';out.hidden=false;
  try{
   const payload=tool==='docs_search'?{query:text,docs:[]}:{text};
   const result=await c.callTool(tool,payload);
   out.textContent=JSON.stringify(result,null,2);
   await loadJournal();
   const list=await c.listTools();
   void list;
  }catch(err){out.textContent='Ошибка: '+err.message;}
 }
 function init(){
  if($('toolsRefresh'))$('toolsRefresh').addEventListener('click',()=>{refresh();loadJournal();});
  if($('toolsCallRun'))$('toolsCallRun').addEventListener('click',runCall);
  if($('toolsCallForm'))$('toolsCallForm').addEventListener('submit',e=>{e.preventDefault();runCall();});
  document.addEventListener('vision:view',e=>{if(e.detail==='platform'){refresh();loadJournal();}});
 }
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})();
