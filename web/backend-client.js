'use strict';
// Transport preparation only. No endpoint, token, task or connection is created automatically.
window.VisionBackendClient = Object.freeze({
 create(rawBase, token){
  const base=new URL(rawBase);
  if(base.protocol!=='https:' || base.username || base.password || base.search || base.hash)throw new Error('Backend должен иметь HTTPS-адрес без пароля и параметров.');
  if(typeof token!=='string' || token.length<32 || token.length>4096 || /[^\x21-\x7e]/.test(token))throw new Error('Некорректный токен backend.');
  base.pathname=base.pathname.replace(/\/+$/,'');
  const baseURL=base.toString().replace(/\/$/,'');
  const validID=id=>{if(typeof id!=='string'||!/^[0-9a-f]{32}$/.test(id))throw new Error('Некорректный ID задачи.');return id;};
  async function request(method,path,body,options={}){
   const headers={'Authorization':'Bearer '+token,'Accept':'application/json'};
   let data;
   if(body!==undefined){data=JSON.stringify(body);if(new TextEncoder().encode(data).length>2000000)throw new Error('Запрос слишком большой.');headers['Content-Type']='application/json';}
   if(options.idempotency!==undefined){if(typeof options.idempotency!=='string'||!/^[A-Za-z0-9._-]{1,100}$/.test(options.idempotency))throw new Error('Некорректный ключ повторного запроса.');headers['Idempotency-Key']=options.idempotency;}
   const timeoutMs=typeof options.timeout==='number'&&options.timeout>0?options.timeout:30000;
   const controller=typeof AbortController==='function'?new AbortController():null;
   let timer=null,timedOut=false;
   if(controller){
    timer=setTimeout(function(){timedOut=true;try{controller.abort();}catch(_){}},timeoutMs);
    if(options.signal){if(options.signal.aborted)controller.abort();else options.signal.addEventListener('abort',function(){try{controller.abort();}catch(_){}});}
   }
   let response;
   try{
    response=await fetch(baseURL+path,{method,headers,body:data,signal:controller?controller.signal:options.signal,credentials:'omit',redirect:'error',cache:'no-store',referrerPolicy:'no-referrer'});
   }catch(err){
    if(timedOut){const e=new Error('Backend не ответил за '+Math.round(timeoutMs/1000)+' с — запрос прерван. Проверьте соединение и повторите.');e.timeout=true;throw e;}
    throw new Error('Сетевая ошибка: '+(err&&err.message?err.message:'запрос не выполнен')+'. Проверьте URL backend и подключение.');
   }finally{if(timer)clearTimeout(timer);}
   const text=await response.text();if(text.length>2000000)throw new Error('Ответ backend слишком большой.');
   if(!response.ok){
    let detail='';
    try{const parsed=JSON.parse(text);detail=String((parsed&&(parsed.error||parsed.message))||text).slice(0,240);}catch(_){detail=text.slice(0,240);}
    const hint=response.status===401?' (проверьте токен backend в настройках)':response.status===429?' (слишком много запросов — подождите минуту)':'';
    const error=new Error('Ошибка backend: HTTP '+response.status+' — '+detail+hint);
    error.status=response.status;
    throw error;
   }
   try{return JSON.parse(text);}catch(_){throw new Error('Backend вернул некорректный JSON.');}
  }
  return Object.freeze({
   health:(signal)=>request('GET','/health',undefined,{signal}),
   list:(signal)=>request('GET','/jobs',undefined,{signal}),
   get:(id,signal)=>request('GET','/jobs/'+validID(id),undefined,{signal}),
   submitValidation:(files,idempotency,signal)=>request('POST','/jobs',{kind:'validate_project',payload:{files}},{idempotency,signal}),
   submitAgent:(goal,idempotency,signal)=>{if(typeof goal!=='string'||goal.trim().length<1||goal.length>20000)throw new Error('Некорректная цель задачи (1..20000 символов).');return request('POST','/jobs',{kind:'agent_run',payload:{goal:goal.trim(),allow_external_model:true}},{idempotency,signal});},
   submitPlan:(goal,allowTrusted,board,files,idempotency,signal)=>{if(typeof goal!=='string'||goal.trim().length<1)throw new Error('Нужна цель.');const payload={goal:goal.trim(),allow_external_model:true,allow_trusted_execution:!!allowTrusted};if(board)payload.board=board;if(files)payload.files=files;return request('POST','/jobs',{kind:'plan_run',payload},{idempotency,signal});},
   submitUnderstand:(files,idempotency,signal)=>{if(!Array.isArray(files)||files.length<1)throw new Error('Нужны файлы проекта.');return request('POST','/jobs',{kind:'understand_run',payload:{files}},{idempotency,signal});},
   submitBuild:(kind,files,name,idempotency,signal)=>{if(typeof kind!=='string'||!Array.isArray(files)||files.length<1)throw new Error('Нужны тип сборки и файлы.');const payload={kind,files};if(name)payload.name=name;return request('POST','/jobs',{kind:'build_run',payload},{idempotency,signal});},
   submitWebControl:(actions,allowBrowser,idempotency,signal)=>{if(!Array.isArray(actions)||actions.length<1)throw new Error('Нужны действия.');return request('POST','/jobs',{kind:'web_control_run',payload:{actions,allow_browser_control:!!allowBrowser}},{idempotency,signal});},
   submitAutonomous:(goal,consentTrusted,opts,idempotency,signal)=>{if(typeof goal!=='string'||goal.trim().length<3)throw new Error('Нужна цель.');if(goal.length>20000)throw new Error('Текст цели длиннее 20 000 символов ('+goal.length+') — сократите или разбейте задание.');const payload={goal:goal.trim(),allow_external_model:true,allow_trusted_execution:!!consentTrusted};if(opts&&opts.build_kind)payload.build_kind=opts.build_kind;if(opts&&opts.project_id)payload.project_id=String(opts.project_id).slice(0,64);if(opts&&opts.parallel)payload.parallel=opts.parallel;if(opts&&opts.webcheck_url){payload.webcheck_url=opts.webcheck_url;payload.allow_browser_control=true;}return request('POST','/jobs',{kind:'autonomous_run',payload},{idempotency,signal});},
   submitQuality:(files,allowTrusted,idempotency,signal)=>{if(!Array.isArray(files)||files.length<1)throw new Error('Нужны файлы проекта.');return request('POST','/jobs',{kind:'quality_run',payload:{files,allow_trusted_execution:!!allowTrusted}},{idempotency,signal});},
   submitStudio:(kind,goal,idempotency,signal)=>{const kinds=['app','program','site','game','telegram_bot','roblox','video','godot','unity','unreal','ai_app','rag','agent_system'];if(!kinds.includes(kind))throw new Error('Неизвестный тип креатора.');if(typeof goal!=='string'||goal.trim().length<1||goal.length>20000)throw new Error('Некорректная цель задачи (1..20000 символов).');return request('POST','/jobs',{kind:'studio_run',payload:{kind,goal:goal.trim(),allow_external_model:true,allow_trusted_execution:true}},{idempotency,signal});},
   cancel:(id,signal)=>request('POST','/jobs/'+validID(id)+'/cancel',undefined,{signal}),
   notifications:(signal)=>request('GET','/notifications',undefined,{signal}),
   notificationsRead:(ids,signal)=>request('POST','/notifications/read',{ids:Array.isArray(ids)?ids.slice(0,200):[]},{signal}),
   vapidKey:(signal)=>request('GET','/push/vapid-public-key',undefined,{signal}),
   pushSubscribe:(sub,signal)=>{if(!sub||typeof sub!=='object')throw new Error('Нужна подписка.');return request('POST','/push/subscribe',sub,{signal});},
   remove:(id,signal)=>request('DELETE','/jobs/'+validID(id),undefined,{signal}),
   platforms:(signal)=>request('GET','/platforms',undefined,{signal}),
   listTools:(signal)=>request('GET','/tools',undefined,{signal}),
   toolJournal:(limit,signal)=>request('GET','/tools/journal?limit='+encodeURIComponent(String(limit||20)),undefined,{signal}),
   callTool:(tool,payload,signal)=>request('POST','/tools/call',{tool,payload},{signal}),
   setToolEnabled:(tool,enabled,signal)=>request('POST','/tools',{tool,action:enabled?'enable':'disable'},{signal})
  });
 }
});
