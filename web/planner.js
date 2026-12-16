'use strict';
// Plans are suggestions, not proof that code has been executed or validated.
(() => {
 const MAX_STEPS=8;
 window.renderProjectPlan = (p) => {
  const list=$('planSteps');list.replaceChildren();
  const steps=Array.isArray(p.plan?.steps)?p.plan.steps:[];
  $('planStatus').textContent=p.plan?.summary || 'План ещё не создан.';
  steps.forEach((step,index)=>{
   const li=el('li'),title=el('strong',step.title),details=el('p',step.details),status=el('p',step.done?'Применено пользователем':'Ожидает выполнения',step.done?'done':'');
   const button=el('button',step.done?'Подготовить заново':'Подготовить этот этап','secondary');button.type='button';button.disabled=devBusy;
   button.addEventListener('click',()=>{
    if(devBusy||controller)return;
    if(p.pending){projectError('Сначала примените или отклоните текущее предложение.');return;}
    const task=`Общая цель: ${p.plan.goal}\nПлан проекта:\n${p.plan.steps.map((s,i)=>`${i+1}. ${s.title}: ${s.details}`).join('\n')}\n\nВыполни только этап ${index+1}: ${step.title}\n${step.details}\nНе утверждай, что запустил код или тесты. Сохрани совместимость с существующими файлами.`;
    if(task.length>10000){projectError('Описание этапа слишком большое. Сократите задачу и создайте план заново.');return;}
    if(isDirty()){projectError('Сначала сохраните изменения файла.');return;}
    p.nextPlanStep=index;$('devPrompt').value=task;$('devGenerate').click();
   });li.append(title,details,status,button);list.append(li);
  });
 };
 $('planGenerate').onclick=async()=>{
  const p=project();if(!p||devBusy||controller)return;
  if(isDirty()){projectError('Сначала сохраните изменения файла.');return;}
  if(p.pending){projectError('Сначала примените или отклоните текущее предложение.');return;}
  const goal=$('devPrompt').value.trim() || p.description || '';
  if(!goal){projectError('Сначала опишите задачу в поле «Задача для модели».');return;}
  if(p.plan && !confirm('Заменить текущий план новым? Прогресс прежнего плана будет удалён.'))return;
  let url;try{url=endpoint(state.settings.url);if(!state.settings.model)throw new Error();}catch(_){projectError('Настройте HTTPS-сервер и модель в разделе «Настройки».');return;}
  const files=JSON.stringify(p.files);if(files.length>MAX_CONTEXT){projectError('Проект слишком большой для контекста этой версии.');return;}
  devBusy=true;controller=new AbortController();$('planGenerate').disabled=true;$('planStop').hidden=false;projectError('');
  if(!addBuildLog(p,'Начат запрос модели на составление плана. Код не запускается.','Запрос выполняется')){controller=null;devBusy=false;$('planGenerate').disabled=false;$('planStop').hidden=true;projectError('Не удалось сохранить состояние задачи.');return;}
  window.renderProjectPlan(p);$('planStatus').textContent='Модель составляет план…';
  try{
   const headers={'Content-Type':'application/json'};if(secret)headers.Authorization=`Bearer ${secret}`;
   const messages=[{role:'system',content:'Ты инженер-планировщик. Верни только JSON без markdown: {"summary":"краткое описание","steps":[{"title":"название","details":"конкретные результаты этапа"}]}. От 2 до 8 последовательных этапов. Не заявляй что запускал код или тесты. Каждый этап должен быть достаточно небольшим для отдельного изменения файлов.'},{role:'user',content:`Тип: ${p.kind}\nНазвание: ${p.name}\nЦель: ${goal}\nТекущие файлы JSON:\n${files}`}];
   const {response,model:usedModel}=await requestModel({url,headers,messages,stream:false,signal:controller.signal,role:'architect',onFallback:(from,status,to)=>addBuildLog(p,`Модель ${from} вернула ${status}; пробуем указанную резервную модель ${to}.`)});addBuildLog(p,`Архитектор: модель ${usedModel}, HTTP ${response.status}.`);
   if(!response.ok)throw new Error(`Ошибка сервера ${response.status}`);
   const raw=await response.text();if(raw.length>200000)throw new Error('Ответ слишком большой.');
   const body=JSON.parse(raw);let content=body.choices?.[0]?.message?.content;if(typeof content!=='string')throw new Error('Сервер не вернул текст плана.');
   content=content.trim().replace(/^```(?:json)?\s*/i,'').replace(/\s*```$/,'');const plan=JSON.parse(content);
   if(typeof plan.summary!=='string'||plan.summary.length>2000||!Array.isArray(plan.steps)||plan.steps.length<2||plan.steps.length>MAX_STEPS)throw new Error('Модель вернула план неверного формата.');
   const steps=plan.steps.map(s=>{if(!s||typeof s.title!=='string'||!s.title.trim()||s.title.length>120||typeof s.details!=='string'||!s.details.trim()||s.details.length>600)throw new Error('Этап плана имеет неверный формат.');return {title:s.title.trim(),details:s.details.trim(),done:false};});
   const previous=p.plan;p.plan={summary:plan.summary,goal,steps};
   if(!persist()){p.plan=previous;throw new Error('Не удалось сохранить план.');}
   addBuildLog(p,`План получен: ${steps.length} этапов. Код и тесты не выполнялись.`, 'План готов');
  }catch(error){const stopped=error.name==='AbortError';addBuildLog(p,stopped?'Создание плана остановлено.':`Ошибка создания плана: ${String(error.message).slice(0,200)}`,stopped?'Остановлено':'Ошибка');projectError(stopped?'Создание плана остановлено.':`Не удалось составить план: ${error.message}`);}
  finally{controller=null;devBusy=false;$('planGenerate').disabled=false;$('planStop').hidden=true;renderDev();}
 };
 $('planStop').onclick=()=>controller?.abort();
 if(project())window.renderProjectPlan(project());
})();
