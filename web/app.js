'use strict';
const $ = (id) => document.getElementById(id);
const STORE = 'vision.web.v1';
const SECRET_STORE = 'vision.web.apiKey.v1';
const initial = () => ({conversations: [], current: null, memory: [], projects: [], currentProject: null, settings: {url:'', model:'', speak:false}});
let state = initial(), secret = '', secretEndpoint = '', rememberedKey = false, controller = null;
try { const saved = JSON.parse(localStorage.getItem(STORE) || 'null'); if(saved && Array.isArray(saved.conversations) && Array.isArray(saved.memory)) state = {...initial(), ...saved, settings:{...initial().settings, ...saved.settings}}; } catch (_) { showStorageWarning(); }
function showStorageWarning(){ setTimeout(()=>{ $('chatError').hidden=false; $('chatError').textContent='Локальное хранилище недоступно или повреждено. Не очищайте данные сайта без резервной копии.'; },0); }
function persist(){ try { localStorage.setItem(STORE, JSON.stringify(state)); return true; } catch (_) { showStorageWarning(); return false; } }
function uid(){ return globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`; }
function current(){ return state.conversations.find(c=>c.id===state.current); }
function createChat(){ const chat={id:uid(),title:'Новый диалог',messages:[]}; state.conversations.unshift(chat); state.current=chat.id; persist(); render(); return chat; }
function el(tag, text, className){ const node=document.createElement(tag); if(text!==undefined) node.textContent=text; if(className) node.className=className; return node; }
function view(name){ document.querySelectorAll('.view').forEach(e=>e.classList.toggle('active', e.id===name)); document.querySelectorAll('.nav').forEach(e=>e.classList.toggle('active', e.dataset.view===name)); window.scrollTo(0,0); document.dispatchEvent(new CustomEvent('vision:view',{detail:name})); }
for(const b of document.querySelectorAll('.nav')) b.addEventListener('click',()=>view(b.dataset.view));
for(const b of document.querySelectorAll('[data-go]')) b.addEventListener('click',()=>view(b.dataset.go));
function render(){
 $('dashboardChats').textContent=String(state.conversations.length); $('dashboardProjects').textContent=String(Array.isArray(state.projects)?state.projects.length:0); $('dashboardModel').textContent=state.settings.model || 'Не настроена';
 const list=$('conversationList'); list.replaceChildren(); $('chatCount').textContent=String(state.conversations.length);
 for(const c of state.conversations){ const b=el('button',c.title); b.type='button'; b.className=c.id===state.current?'selected':''; b.addEventListener('click',()=>{if(controller)return;state.current=c.id;persist();render();});list.append(b); }
 const box=$('messages'); box.replaceChildren(); const chat=current();
 $('conversationActions').hidden=!chat; $('conversationTitle').textContent=chat?.title || '';
 if(!chat || !chat.messages.length){ const empty=el('div',undefined,'empty'), orb=el('div','✧','orb'); empty.append(orb,el('h2','Начните с идеи'),el('p','Спросите о чём угодно или опишите задачу, над которой хотите поработать.'));box.append(empty); }
 else for(const m of chat.messages){const item=el('div',undefined,`message ${m.role}`);item.append(el('span',m.role==='user'?'Вы':'VISION AI','role'),document.createTextNode(m.content));box.append(item);} box.scrollTop=box.scrollHeight;
 $('modelStatus').textContent=state.settings.model ? `Модель: ${state.settings.model}` : 'Подключите модель в настройках'; document.querySelector('.statusdot').classList.toggle('ready',!!state.settings.model && !!state.settings.url);
 const memory=$('memoryList');memory.replaceChildren();state.memory.forEach((value,i)=>{let li=el('li'),label=el('span',value),del=el('button','Удалить');del.type='button';del.onclick=()=>{state.memory.splice(i,1);persist();render();};li.append(label,del);memory.append(li);});
}
function endpoint(base){const url=new URL(base);if(url.protocol!=='https:' || url.username || url.password || url.search || url.hash)throw new Error('Нужен HTTPS URL без имени пользователя, пароля и параметров.');url.pathname=url.pathname.replace(/\/+$/,'')+'/chat/completions';return url.toString();}
// Saved keys are explicit opt-in, stored separately from exported user data.
try {
 const savedKey=JSON.parse(localStorage.getItem(SECRET_STORE) || 'null');
 if(savedKey && typeof savedKey.key==='string' && savedKey.key && typeof savedKey.endpoint==='string' && state.settings.url && endpoint(state.settings.url)===savedKey.endpoint){secret=savedKey.key;secretEndpoint=savedKey.endpoint;rememberedKey=true;}
} catch (_) { showStorageWarning(); }
function updateKeyStatus(){
 $('rememberKey').checked=rememberedKey;
 $('apiKey').value='';
 $('apiKey').placeholder=secret ? 'Ключ установлен; введите новый для замены' : 'Введите ключ';
 $('keyStatus').textContent=rememberedKey ? 'Ключ сохранён на этом устройстве для указанного сервера.' : (secret ? 'Ключ действует только в этой сессии.' : 'Ключ не сохранён.');
}
$('settingsForm').addEventListener('submit',e=>{
 e.preventDefault();
 try{
  const base=$('apiUrl').value.trim(), target=endpoint(base), model=$('apiModel').value.trim();
  if(!model)throw new Error('Укажите имя модели.');
  const typed=$('apiKey').value.trim();
  // Never send a remembered credential to a different server automatically.
  const nextSecret=typed || (secretEndpoint===target ? secret : '');
  const remember=$('rememberKey').checked && !!nextSecret;
  try {
   if(remember) localStorage.setItem(SECRET_STORE,JSON.stringify({endpoint:target,key:nextSecret}));
   else localStorage.removeItem(SECRET_STORE);
  } catch (_) { throw new Error('Не удалось изменить сохранение ключа. Проверьте доступность хранилища браузера.'); }
  secret=nextSecret; secretEndpoint=nextSecret ? target : ''; rememberedKey=remember;
  state.settings.url=base;state.settings.model=model;
  if(!persist())throw new Error('Не удалось сохранить настройки. Проверьте хранилище браузера.');
  updateKeyStatus();render();$('chatError').hidden=true;view('chat');
 }catch(err){alert(err.message);}
});
$('removeKey').addEventListener('click',()=>{
 try{localStorage.removeItem(SECRET_STORE);}catch(_){alert('Не удалось удалить ключ из хранилища браузера.');return;}
 secret='';secretEndpoint='';rememberedKey=false;updateKeyStatus();
});
$('apiUrl').value=state.settings.url;$('apiModel').value=state.settings.model;$('speak').checked=!!state.settings.speak;updateKeyStatus();
$('speak').addEventListener('change',e=>{state.settings.speak=e.target.checked;persist();});
$('memoryForm').addEventListener('submit',e=>{e.preventDefault();const v=$('memoryInput').value.trim();if(!v)return;state.memory.push(v);$('memoryInput').value='';persist();render();});
$('newChat').addEventListener('click',()=>{
 if(controller)return;
 if($('prompt').value.trim() && !confirm('Начать новый чат? Несохранённый текст сообщения будет удалён.'))return;
 $('prompt').value='';$('chatError').hidden=true;createChat();$('prompt').focus();
});
$('renameChat').addEventListener('click',()=>{
 const chat=current();if(!chat||controller)return;
 const value=prompt('Новое название чата:',chat.title);
 if(value===null)return;const trimmed=value.trim();if(!trimmed){alert('Название не может быть пустым.');return;}
 chat.title=trimmed.slice(0,100);persist();render();
});
$('deleteChat').addEventListener('click',()=>{
 const chat=current();if(!chat||controller||!confirm(`Удалить чат «${chat.title}»? Это действие нельзя отменить.`))return;
 state.conversations=state.conversations.filter(c=>c.id!==chat.id);state.current=state.conversations[0]?.id || null;
 $('chatError').hidden=true;persist();render();
});
$('stop').addEventListener('click',()=>controller?.abort());
function setBusy(b){$('send').disabled=b;$('stop').hidden=!b;$('prompt').disabled=b;$('newChat').disabled=b;$('renameChat').disabled=b;$('deleteChat').disabled=b;}
$('chatForm').addEventListener('submit',async e=>{
 e.preventDefault(); const text=$('prompt').value.trim();if(!text || controller)return;
 let url;try{url=endpoint(state.settings.url);if(!state.settings.model)throw new Error('Укажите модель в настройках.');}catch(err){$('chatError').textContent='Сначала настройте HTTPS-сервер и модель.';$('chatError').hidden=false;return;}
 const chat=current() || createChat();chat.messages.push({role:'user',content:text});if(chat.title==='Новый диалог' && chat.messages.filter(x=>x.role==='user').length===1)chat.title=text.slice(0,40);$('prompt').value='';$('chatError').hidden=true;persist();render();
 const messages=[];if(state.memory.length)messages.push({role:'system',content:'Контекст, сохранённый пользователем:\n'+state.memory.map(x=>'- '+x).join('\n')});messages.push(...chat.messages.map(({role,content})=>({role,content})));
 controller=new AbortController();setBusy(true);let answer='',lastSave=Date.now();
 try{
  const headers={'Content-Type':'application/json'};if(secret)headers.Authorization=`Bearer ${secret}`;
  const response=await fetch(url,{method:'POST',headers,body:JSON.stringify({model:state.settings.model,messages,stream:true}),signal:controller.signal});
  if(!response.ok){if(response.status===401)throw new Error('Ошибка 401: проверьте API-ключ в настройках; возможно, он не введён или недействителен.');const body=await response.text();throw new Error(`Ошибка сервера ${response.status}: ${body.slice(0,300)}`);}
  if(!response.body)throw new Error('Поток ответа недоступен в браузере.');
  const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';let inserted=false;
  const onEvent=(event)=>{for(const line of event.split('\n')){if(!line.startsWith('data:'))continue;const raw=line.slice(5).trim();if(!raw || raw==='[DONE]')continue;let data;try{data=JSON.parse(raw);}catch(_){throw new Error('Сервер вернул некорректный поток ответа.');}if(data.error)throw new Error(data.error.message || 'Ошибка модели');const delta=data.choices?.[0]?.delta?.content;if(typeof delta==='string'){answer+=delta;if(!inserted){chat.messages.push({role:'assistant',content:''});inserted=true;}chat.messages[chat.messages.length-1].content=answer;if(Date.now()-lastSave>=1000){persist();lastSave=Date.now();}render();}}};
  while(true){const {done,value}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});buffer=buffer.replace(/\r\n/g,'\n');let index;while((index=buffer.indexOf('\n\n'))>=0){onEvent(buffer.slice(0,index));buffer=buffer.slice(index+2);}}
  buffer+=decoder.decode();if(buffer.trim())onEvent(buffer);if(!answer.trim())throw new Error('Модель вернула пустой ответ.');persist();
  if(state.settings.speak && 'speechSynthesis' in window){speechSynthesis.cancel();speechSynthesis.speak(new SpeechSynthesisUtterance(answer.slice(0,4000)));}
 }catch(err){persist();$('chatError').textContent=err.name==='AbortError'?'Генерация остановлена.':`Не удалось получить ответ: ${err.message}. Проверьте адрес, CORS и доступность сервера.`;$('chatError').hidden=false;}finally{controller=null;setBusy(false);}
});
const SpeechRecognition=window.SpeechRecognition || window.webkitSpeechRecognition;
$('voice').addEventListener('click',()=>{if(!SpeechRecognition){alert('Голосовой ввод не поддерживается этим браузером. Попробуйте диктовку на клавиатуре iPhone.');return;}try{const recognition=new SpeechRecognition();recognition.lang=navigator.language || 'ru-RU';recognition.onresult=e=>{$('prompt').value += e.results[0][0].transcript;};recognition.onerror=e=>{$('chatError').textContent=`Ошибка микрофона: ${e.error}`;$('chatError').hidden=false;};recognition.start();}catch(err){alert('Не удалось запустить голосовой ввод: '+err.message);}});
$('exportData').addEventListener('click',()=>{const blob=new Blob([JSON.stringify(state,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=el('a');a.href=url;a.download='vision-ai-data.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
$('clearData').addEventListener('click',()=>{if(controller){alert('Сначала остановите генерацию.');return;}if(!confirm('Удалить диалоги, память и настройки на этом устройстве? Это нельзя отменить.'))return;try{localStorage.removeItem(SECRET_STORE);localStorage.removeItem(STORE);}catch(_){alert('Не удалось полностью удалить данные из хранилища браузера.');return;}state=initial();secret='';secretEndpoint='';rememberedKey=false; $('apiUrl').value='';$('apiModel').value='';$('speak').checked=false;updateKeyStatus();render();});
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='hidden' && controller)persist();});
render();
if('serviceWorker' in navigator && location.protocol==='https:')navigator.serviceWorker.register('./sw.js').catch(()=>{});
