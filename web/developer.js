'use strict';
// Browser project workspace. Generated text is never executed; approval is required.
if (!Array.isArray(state.projects)) state.projects=[];
let selectedFile=null, proposal=null, devBusy=false, proposalRevision=null;
const MAX_FILES=40, MAX_CONTENT=300000, MAX_CONTEXT=120000;
function project(){return state.projects.find(p=>p.id===state.currentProject);}
function addBuildLog(p,message,status){
 if(!p)return false;
 if(!Array.isArray(p.buildLog))p.buildLog=[];
 p.buildLog.push({time:new Date().toISOString(),message:String(message).slice(0,500)});
 p.buildLog=p.buildLog.slice(-80);if(status)p.buildStatus=status;
 const ok=persist();renderJournal(p);return ok;
}
function renderJournal(p){
 const list=$('buildLog');list.replaceChildren();
 $('buildStatus').textContent=p.buildStatus || 'Задача ещё не запускалась.';
 const entries=Array.isArray(p.buildLog)?p.buildLog:[];
 if(!entries.length){list.append(el('li','Событий пока нет.'));return;}
 for(const entry of entries){const row=el('li'),time=el('time',new Date(entry.time).toLocaleString());row.append(time,document.createTextNode(entry.message));list.append(row);}
 list.scrollTop=list.scrollHeight;
}
function restoreProposal(p){
 proposal=null;proposalRevision=null;
 if(!p?.pending || typeof p.pending.revision!=='string' || typeof p.pending.summary!=='string')return;
 try{safeFiles(p.pending.files);proposal={summary:p.pending.summary,files:p.pending.files};proposalRevision=p.pending.revision;}
 catch(_){p.pending=null;addBuildLog(p,'Сохранённое предложение повреждено и не может быть открыто.','Ошибка восстановления');}
}
// A browser page cannot continue work after its JavaScript process is stopped.
for(const p of state.projects){if(p.buildStatus==='Запрос выполняется'){p.buildStatus='Запрос прерван';if(!Array.isArray(p.buildLog))p.buildLog=[];p.buildLog.push({time:new Date().toISOString(),message:'Страница была закрыта или перезагружена. Фоновое выполнение не поддерживается; запустите задачу заново.'});p.buildLog=p.buildLog.slice(-80);persist();}}

function projectError(message){$('devError').textContent=message;$('devError').hidden=!message;}
function mutation(operation){const backup=JSON.stringify(state.projects),selected=state.currentProject;try{operation();if(!persist())throw new Error('Сохранение не удалось. Освободите место и попробуйте снова.');return true;}catch(error){state.projects=JSON.parse(backup);state.currentProject=selected;projectError(error.message);return false;}}
function validPath(path){
 if(typeof path!=='string'||!path||path.length>160||path.startsWith('/')||path.endsWith('/')||/[\\\x00-\x1f\x7f:]/.test(path))return false;
 return path.split('/').every(part=>part && part!=='.' && part!=='..' && !part.startsWith('.git'));
}
function safeFiles(files, allowEmpty=false){
 if(!Array.isArray(files)||(!allowEmpty && !files.length)||files.length>MAX_FILES)throw new Error(`Ответ должен содержать от 1 до ${MAX_FILES} файлов.`);
 const seen=new Set();let total=0;
 for(const file of files){if(!file||!validPath(file.path)||typeof file.content!=='string')throw new Error('Ответ содержит недопустимый путь или содержимое файла.');if(seen.has(file.path))throw new Error('Ответ содержит повторяющийся путь.');seen.add(file.path);total+=file.content.length;}
 if(total>MAX_CONTENT)throw new Error('Ответ слишком большой для локального проекта.');return files;
}
function jsonChecks(files){
 const results=[];
 for(const f of files){if(!f.path.toLowerCase().endsWith('.json'))continue;
  try{JSON.parse(f.content);results.push({path:f.path,ok:true});}
  catch(_){results.push({path:f.path,ok:false});}
 }
 return results;
}
function checkSummary(files){
 const results=jsonChecks(files);if(!results.length)return 'JSON-файлов для проверки нет. Другой код не запускался.';
 const invalid=results.filter(r=>!r.ok);return `Проверен синтаксис JSON: ${results.length} файлов, ошибок: ${invalid.length}.`+(invalid.length?` Ошибки: ${invalid.map(r=>r.path).join(', ')}.`:'')+' Другие языки и работа проекта не проверены.';
}
function isDirty(){return !$('fileEditor').hidden && $('fileContent').value!==$('fileContent').dataset.original;}
function canLeave(){return !isDirty() || confirm('Есть несохранённые изменения файла. Отбросить их?');}
function renderDev(){
 $('dashboardProjects').textContent=String(state.projects.length);
 const list=$('projectList');list.replaceChildren();
 for(const p of state.projects){const b=el('button',p.name);b.type='button';b.className=p.id===state.currentProject?'selected':'';b.onclick=()=>{if(devBusy||!canLeave())return;state.currentProject=p.id;selectedFile=null;restoreProposal(p);$('devPrompt').value=p.lastInstruction || p.description || '';persist();projectError('');renderDev();};list.append(b);}
 const p=project();$('projectEmpty').hidden=!!p;$('projectEditor').hidden=!p;if(!p)return;renderJournal(p);if(window.renderProjectPlan)window.renderProjectPlan(p);if(window.renderProposalReview)window.renderProposalReview(p);
 $('projectTitle').textContent=p.name;$('projectType').textContent=p.kind+' · '+p.files.length+' файлов';
 const files=$('fileList');files.replaceChildren();for(const f of p.files){const b=el('button',f.path);b.type='button';b.className=f.path===selectedFile?'selected':'';b.onclick=()=>{if(devBusy||!canLeave())return;selectedFile=f.path;renderDev();};files.append(b);}
 const f=p.files.find(x=>x.path===selectedFile);$('fileEditor').hidden=!f;
 if(f){$('fileTitle').textContent=f.path;$('fileContent').value=f.content;$('fileContent').dataset.original=f.content;}
 $('proposal').hidden=!proposal;
 if(proposal){$('proposalChecks').textContent=checkSummary(proposal.files);$('proposalSummary').textContent=proposal.summary;const ul=$('proposalFiles');ul.replaceChildren();proposal.files.forEach(f=>ul.append(el('li',f.path)));$('proposalPreview').textContent=proposal.files.map(f=>`--- ${f.path} ---\n${f.content}`).join('\n\n');}
}
$('projectCreate').addEventListener('submit',e=>{e.preventDefault();if(devBusy||!canLeave())return;const name=$('projectName').value.trim(),description=$('projectDescription').value.trim();if(!name)return;const id=uid();if(mutation(()=>{state.projects.unshift({id,name,kind:$('projectKind').value,description,files:[],createdAt:new Date().toISOString()});state.currentProject=id;})){$('projectName').value='';$('projectDescription').value='';selectedFile=null;proposal=null;projectError('');const p=project();addBuildLog(p,'Проект создан на устройстве.','Проект создан');renderDev();if(description){$('devPrompt').value=description;$('devGenerate').click();}}});
$('projectImport').addEventListener('change',async e=>{
 const input=e.target,file=input.files?.[0];if(!file)return;
 try{if(devBusy)return;if(file.size>MAX_CONTENT*4)throw new Error('Файл импорта слишком большой.');const data=JSON.parse(await file.text());if(data?.format!=='vision-web-project'||data.version!==1||!data.project)throw new Error('Неверный формат проекта.');const source=data.project;if(typeof source.name!=='string'||!source.name.trim()||source.name.length>100||typeof source.kind!=='string'||source.kind.length>100)throw new Error('Некорректное название или тип проекта.');safeFiles(source.files,true);if(devBusy||!canLeave())return;const id=uid();if(mutation(()=>{state.projects.unshift({id,name:source.name,kind:source.kind,files:source.files.map(f=>({path:f.path,content:f.content})),createdAt:new Date().toISOString()});state.currentProject=id;})){selectedFile=null;proposal=null;projectError('');renderDev();$('devStatus').textContent='Проект импортирован.';}}catch(error){projectError('Не удалось импортировать проект: '+error.message);}finally{input.value='';}
});
$('fileAdd').addEventListener('submit',e=>{e.preventDefault();const p=project(),path=$('filePath').value.trim();if(!p||devBusy||!canLeave())return;if(!validPath(path)){projectError('Недопустимый путь. Используйте относительный путь без .., обратных слешей и системных файлов .git.');return;}if(p.files.some(f=>f.path===path)){projectError('Файл с таким путём уже существует.');return;}if(p.files.length>=MAX_FILES){projectError(`Лимит: ${MAX_FILES} файлов.`);return;}if(mutation(()=>p.files.push({path,content:''}))){$('filePath').value='';selectedFile=path;projectError('');renderDev();}});
$('fileSave').onclick=()=>{const p=project(),f=p?.files.find(x=>x.path===selectedFile);if(!f||devBusy)return;const content=$('fileContent').value;if(content.length>MAX_CONTENT||p.files.reduce((n,x)=>n+(x===f?content.length:x.content.length),0)>MAX_CONTENT){projectError('Проект слишком большой для браузерного хранилища.');return;}if(mutation(()=>{f.content=content;})){projectError('');$('devStatus').textContent='Файл сохранён.';renderDev();}};
$('fileDelete').onclick=()=>{const p=project();if(!p||devBusy||!selectedFile||!confirm(`Удалить файл ${selectedFile}?`))return;if(mutation(()=>{p.files=p.files.filter(f=>f.path!==selectedFile);})){selectedFile=null;proposal=null;renderDev();}};
$('projectDelete').onclick=()=>{const p=project();if(!p||devBusy||!confirm(`Удалить проект «${p.name}» и все его файлы?`))return;if(mutation(()=>{state.projects=state.projects.filter(x=>x.id!==p.id);state.currentProject=null;})){selectedFile=null;proposal=null;projectError('');renderDev();}};
$('projectZip').onclick=()=>{
 const p=project();if(!p)return;if(isDirty()){projectError('Сначала сохраните изменения файла.');return;}
 try{if(!p.files.length)throw new Error('В проекте пока нет файлов.');const blob=window.VisionZip.create(p.files),url=URL.createObjectURL(blob),a=el('a');a.href=url;a.download='vision-project.zip';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);projectError('');}catch(error){projectError('Не удалось создать ZIP: '+error.message);}
};
$('projectExport').onclick=()=>{const p=project();if(!p)return;if(isDirty()){projectError('Сначала сохраните изменения файла.');return;}const blob=new Blob([JSON.stringify({format:'vision-web-project',version:1,project:p},null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=el('a');a.href=url;a.download='vision-project.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
$('journalExport').onclick=()=>{
 const p=project();if(!p)return;const lines=[`Проект: ${p.name}`,`Тип: ${p.kind}`,`Статус: ${p.buildStatus || 'не запускался'}`,`Описание: ${p.description || 'не задано'}`,'', 'Журнал:',...(p.buildLog || []).map(x=>`${x.time} — ${x.message}`),'','Важно: выполнение кода и автоматические тесты не проводились.'];
 const blob=new Blob([lines.join('\n')],{type:'text/plain;charset=utf-8'}),url=URL.createObjectURL(blob),a=el('a');a.href=url;a.download='vision-development-report.txt';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
};
$('devGenerate').onclick=async()=>{
 const p=project(),instruction=$('devPrompt').value.trim();if(!p||devBusy||controller)return;if(isDirty()){projectError('Сначала сохраните изменения файла.');return;}if(!instruction){projectError('Опишите задачу.');return;}let url;try{url=endpoint(state.settings.url);if(!state.settings.model)throw new Error('Укажите модель.');}catch(_){projectError('Настройте HTTPS-сервер и модель в разделе «Настройки».');return;}
 const existing=JSON.stringify(p.files);if(existing.length>MAX_CONTEXT){projectError('Проект превышает размер контекста этой версии. Разбейте задачу на части.');return;}
 let shouldRefine=false;const id=p.id, planStep=Number.isInteger(p.nextPlanStep)?p.nextPlanStep:null;p.nextPlanStep=null;
 if(p.pending && !confirm('Создать новое предложение? Сохранённое предложение будет удалено.'))return;
 p.pending=null;p.lastInstruction=instruction;proposalRevision=existing;proposal=null;
 if(!addBuildLog(p,'Начата отправка запроса. Проект и описание задачи передаются настроенному API.','Запрос выполняется')){projectError('Не удалось сохранить состояние задачи.');return;}
 renderDev();projectError('');$('devStatus').textContent='Модель готовит изменения…';devBusy=true;controller=new AbortController();$('devGenerate').disabled=true;$('devCancel').hidden=false;
 const messages=[{role:'system',content:'Ты — разработчик. Верни только JSON: {"summary":"описание и план","files":[{"path":"relative/path","content":"полное содержимое файла"}]}. Верни только изменённые или новые файлы, никаких удалений. Не включай ключи, пароли и токены. Код не запускается автоматически.'},{role:'user',content:`Тип: ${p.kind}\nНазвание: ${p.name}\nТекущие файлы JSON:\n${existing}\nЗадача:\n${instruction}`}];
 try{const headers={'Content-Type':'application/json'};if(secret)headers.Authorization=`Bearer ${secret}`;const {response,model:usedModel}=await requestModel({url,headers,messages,stream:false,signal:controller.signal,role:'developer',onFallback:(from,status,to)=>addBuildLog(p,`Модель ${from} вернула ${status}; пробуем указанную резервную модель ${to}.`)});addBuildLog(p,`Ответ на запрос к модели ${usedModel}: HTTP ${response.status}.`);if(!response.ok)throw new Error(`Ошибка сервера ${response.status}`);const raw=await response.text();if(raw.length>MAX_CONTENT*3)throw new Error('Слишком большой ответ сервера.');const body=JSON.parse(raw);let content=body.choices?.[0]?.message?.content;if(typeof content!=='string')throw new Error('Сервер не вернул текст предложения.');content=content.trim().replace(/^```(?:json)?\s*/i,'').replace(/\s*```$/,'');const result=JSON.parse(content);if(typeof result.summary!=='string'||result.summary.length>10000)throw new Error('Отсутствует корректное описание.');safeFiles(result.files);if(state.currentProject!==id)throw new Error('Активный проект изменился.');proposal={summary:result.summary,files:result.files.map(f=>({path:f.path,content:f.content}))};p.pending={...proposal,revision:existing,planStep};
 if(!addBuildLog(p,`Получено ${proposal.files.length} файлов: ${proposal.files.map(f=>f.path).join(', ')}. Проверены структура ответа, пути и объём. Код не запускался, тесты не проводились.`, 'Ожидает вашего подтверждения')){p.pending=null;proposal=null;throw new Error('Не удалось сохранить предложение в хранилище.');}
 addBuildLog(p,checkSummary(proposal.files));$('devStatus').textContent='Предложение готово к проверке.';shouldRefine=true;renderDev();
 }catch(error){const stopped=error.name==='AbortError';addBuildLog(p,stopped?'Запрос остановлен пользователем.':`Ошибка: ${String(error.message).slice(0,200)}`,stopped?'Остановлено':'Ошибка');projectError(stopped?'Запрос остановлен.':`Не удалось подготовить изменения: ${error.message}`);$('devStatus').textContent='';}finally{controller=null;devBusy=false;$('devGenerate').disabled=false;$('devCancel').hidden=true;if(project()&&window.renderProposalReview)window.renderProposalReview(project());if(project()&&window.renderProjectPlan)window.renderProjectPlan(project());if(shouldRefine && state.settings.autoRefine && project()===p && window.autoRefineProposal)window.autoRefineProposal();}
};
$('devCancel').onclick=()=>controller?.abort();
$('proposalDiscard').onclick=()=>{const p=project();if(!p||devBusy)return;p.pending=null;proposal=null;addBuildLog(p,'Предложение отклонено пользователем. Файлы не изменены.','Предложение отклонено');renderDev();};
$('proposalApply').onclick=()=>{const p=project();if(!p||!proposal||devBusy)return;if(isDirty()){projectError('Сначала сохраните изменения файла.');return;}if(JSON.stringify(p.files)!==proposalRevision){projectError('Проект изменился после генерации. Сформируйте предложение заново.');return;}try{safeFiles(proposal.files);const merged=p.files.map(f=>({...f}));for(const file of proposal.files){const i=merged.findIndex(x=>x.path===file.path);if(i<0)merged.push({...file});else merged[i]={...file};}if(merged.length>MAX_FILES||merged.reduce((n,f)=>n+f.content.length,0)>MAX_CONTENT)throw new Error('Результат превышает лимит локального проекта.');if(!confirm(`Применить ${proposal.files.length} файлов? Существующие файлы с теми же путями будут заменены.`))return;const step=p.pending?.planStep;if(mutation(()=>{p.files=merged;if(Number.isInteger(step) && Array.isArray(p.plan?.steps) && p.plan.steps[step])p.plan.steps[step].done=true;p.pending=null;})){proposal=null;selectedFile=null;projectError('');addBuildLog(p,`Пользователь применил предложение; всего файлов в проекте: ${merged.length}. Код не запускался, тесты не проводились.`, 'Изменения применены');$('devStatus').textContent='Изменения сохранены в проекте.';renderDev();}}catch(error){projectError(error.message);}};
document.addEventListener('vision:view',event=>{if(event.detail==='developer')renderDev();});
restoreProposal(project());if(project())$('devPrompt').value=project().lastInstruction || project().description || '';renderDev();
