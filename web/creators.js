'use strict';
// Креаторы: создание проектов через backend (studio_run) с реальными проверками.
// Ничего не отправляется и не выполняется без явного согласия пользователя.
(function(){
 const $=(id)=>document.getElementById(id);
 const KINDS=[['app','Приложение'],['site','Сайт'],['telegram_bot','Telegram-бот'],['program','Программа'],['game','Игра'],['roblox','Roblox'],['video','Видео']];
 let kind='app', jobId=null, pollTimer=null, lastResult=null;
 function status(text){$('creatorStatus').textContent=text;}
 function client(){
  const base=state.settings.backendUrl||'';
  const token=typeof backendSecret==='string'?backendSecret:'';
  if(!base){status('Backend не настроен. Откройте «Настройки» и укажите URL backend и токен.');return null;}
  if(!token){status('Токен backend не введён. Откройте «Настройки».');return null;}
  try{return VisionBackendClient.create(base,token);}catch(err){status('Ошибка настроек backend: '+err.message);return null;}
 }
 for(const button of document.querySelectorAll('#creatorKinds .kind')) button.addEventListener('click',()=>{
  for(const b of document.querySelectorAll('#creatorKinds .kind')) b.classList.toggle('selected',b===button);
  kind=button.dataset.kind;
 });
 function renderResult(result){
  lastResult=result;
  $('creatorResult').hidden=false;
  $('creatorResultTitle').textContent='Проект: '+kind;
  const checks=$('creatorChecks');checks.textContent='';
  for(const c of (result.checks||[])){
   const li=document.createElement('li');
   li.textContent=(c.ok?'✓ ':'✗ ')+(c.check||'check')+(c.ok?'':' — требует внимания')+(c.detail&&typeof c.detail==='object'?' '+JSON.stringify(c.detail).slice(0,160):'');
   li.className=c.ok?'':'dev-error';
   checks.append(li);
  }
  $('creatorReview').textContent=(result.review||'').slice(0,6000);
  const files=$('creatorFiles');files.textContent='';
  for(const f of (result.files||[])){
   const li=document.createElement('li');
   li.textContent=f.path+' ('+new TextEncoder().encode(f.content||'').length+' байт)';
   files.append(li);
  }
 }
 function stopPoll(){if(pollTimer){clearInterval(pollTimer);pollTimer=null;}}
 async function poll(){
  const c=client();if(!c){stopPoll();return;}
  try{
   const job=await c.get(jobId);
   if(job.state==='done'){stopPoll();$('creatorCancelJob').hidden=true;status('Готово. Проверки и файлы ниже.');renderResult(job.result||{});return;}
   if(job.state==='failed'){stopPoll();$('creatorCancelJob').hidden=true;status('Задача завершилась с ошибкой: '+(job.error||'неизвестно'));return;}
   if(job.state==='cancelled'){stopPoll();$('creatorCancelJob').hidden=true;status('Задача отменена.');return;}
   status('Состояние: '+job.state+' · попытка '+(job.attempts||1)+' · ожидание…');
  }catch(err){stopPoll();$('creatorCancelJob').hidden=true;status('Ошибка связи с backend: '+err.message);}
 }
 $('creatorStart').addEventListener('click',async()=>{
  const goal=$('creatorGoal').value.trim();
  if(!goal){status('Опишите проект.');return;}
  if(!$('creatorConsentModel').checked){status('Нужно согласие на отправку описания внешней модели.');return;}
  if(!$('creatorConsentExec').checked){status('Нужно согласие на ограниченное выполнение кода на сервере.');return;}
  const c=client();if(!c)return;
  $('creatorStart').disabled=true;
  try{
   const idempotency='creator-'+Date.now()+'-'+Math.random().toString(36).slice(2,10);
   const created=await c.submitStudio(kind,goal,idempotency);
   jobId=created.id;status('Задача поставлена: '+jobId.slice(0,8)+'…');
   $('creatorCancelJob').hidden=false;
   stopPoll();pollTimer=setInterval(poll,3000);poll();
  }catch(err){status('Не удалось создать задачу: '+err.message);}
  finally{$('creatorStart').disabled=false;}
 });
 $('creatorCancelJob').addEventListener('click',async()=>{
  if(!jobId)return;
  const c=client();if(!c)return;
  try{await c.cancel(jobId);status('Отправлена команда отмены.');}catch(err){status('Ошибка отмены: '+err.message);}
 });
 $('creatorZip').addEventListener('click',()=>{
  if(!lastResult||!Array.isArray(lastResult.files)||!lastResult.files.length){status('Нет файлов для экспорта.');return;}
  try{
   const blob=VisionZip.create(lastResult.files.map(f=>({path:f.path,content:f.content})));
   const url=URL.createObjectURL(blob),a=document.createElement('a');
   a.href=url;a.download='vision-'+kind+'-project.zip';a.click();
   setTimeout(()=>URL.revokeObjectURL(url),1000);
  }catch(err){status('Ошибка экспорта ZIP: '+err.message);}
 });
 document.addEventListener('vision:view',()=>{if(document.getElementById('creators').classList.contains('active'))client();});
})();
