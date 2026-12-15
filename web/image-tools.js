'use strict';
// Images are decoded and converted only on this device, sequentially.
(() => {
 const jobs=[];let working=false,cancelled=false;
 const allowed=new Set(['image/jpeg','image/png','image/webp']);
 const notice=text=>{$('imageNotice').textContent=text;};
 function renderQueue(){
  const list=$('imageQueue');list.replaceChildren();
  for(const job of jobs){
   const row=el('div',undefined,'image-job'+(job.error?' error':''));
   row.append(el('strong',job.name),el('p',job.status));
   if(job.url){const link=el('a','Скачать результат');link.href=job.url;link.download=job.outputName;row.append(link);}
   list.append(row);
  }
  $('imageStart').disabled=working;$('imageCancel').disabled=!working;$('imageClear').disabled=working;
 }
 function decode(file){return new Promise((resolve,reject)=>{
  const url=URL.createObjectURL(file),image=new Image();
  image.onload=()=>{URL.revokeObjectURL(url);resolve(image);};
  image.onerror=()=>{URL.revokeObjectURL(url);reject(new Error('Не удалось прочитать изображение.'));};
  image.src=url;
 });}
 function toBlob(canvas,format,quality){return new Promise((resolve,reject)=>canvas.toBlob(blob=>{
  if(!blob||blob.type!==format){reject(new Error('Этот формат не поддерживается браузером. Выберите JPEG или PNG.'));return;}resolve(blob);
 },format,quality));}
 async function process(job,format,max,quality){
  if(!allowed.has(job.file.type))throw new Error('Поддерживаются только JPEG, PNG и WebP.');
  if(job.file.size>10*1024*1024)throw new Error('Файл больше 10 МБ.');
  const img=await decode(job.file),w=img.naturalWidth,h=img.naturalHeight;
  if(!w||!h||w*h>24000000)throw new Error('Слишком большое или повреждённое изображение (максимум 24 Мп).');
  const scale=Math.min(1,max/Math.max(w,h)),width=Math.max(1,Math.round(w*scale)),height=Math.max(1,Math.round(h*scale));
  const canvas=document.createElement('canvas');canvas.width=width;canvas.height=height;
  const ctx=canvas.getContext('2d');if(!ctx)throw new Error('Обработка изображений недоступна в браузере.');
  if(format==='image/jpeg'){ctx.fillStyle='#ffffff';ctx.fillRect(0,0,width,height);}
  ctx.drawImage(img,0,0,width,height);
  const blob=await toBlob(canvas,format,quality/100);canvas.width=canvas.height=1;
  if(cancelled)throw new Error('Отменено.');
  job.url=URL.createObjectURL(blob);job.outputName=(job.name.replace(/\.[^.]*$/,'').slice(0,120)||'image')+'-vision.'+({'image/jpeg':'jpg','image/png':'png','image/webp':'webp'}[format]);
  job.status=`Готово: ${width} × ${height} пикселей, ${(blob.size/1024).toFixed(0)} КБ.`;
 }
 $('imageForm').addEventListener('submit',async event=>{
  event.preventDefault();if(working)return;
  const files=Array.from($('imageFiles').files || []),max=Number($('imageMax').value),quality=Number($('imageQuality').value),format=$('imageFormat').value;
  if(!files.length||files.length>10){notice('Выберите от 1 до 10 изображений.');return;}
  if(jobs.length+files.length>30){notice('В очереди может быть не больше 30 результатов. Очистите очередь.');return;}
  if(!Number.isInteger(max)||max<1||max>4096||!Number.isInteger(quality)||quality<1||quality>100||!allowed.has(format)){notice('Проверьте размер, качество и формат.');return;}
  const batch=files.map(file=>({file,name:file.name,status:'Ожидает обработки',url:null,error:false}));jobs.push(...batch);
  $('imageFiles').value='';working=true;cancelled=false;notice('Обработка идёт последовательно. Не закрывайте приложение.');renderQueue();
  for(const job of batch){
   if(cancelled){job.status='Отменено.';job.file=null;continue;}
   job.status='Обрабатывается…';renderQueue();
   try{await process(job,format,max,quality);}catch(error){job.error=!cancelled;job.status=error.message || 'Ошибка обработки.';}
   finally{job.file=null;renderQueue();}
  }
  working=false;notice(cancelled?'Очередь остановлена. Готовые файлы можно скачать.':'Обработка завершена. Скачайте готовые файлы ниже.');renderQueue();
 });
 $('imageCancel').addEventListener('click',()=>{cancelled=true;notice('Остановка: текущая операция завершится, остальные файлы будут отменены.');$('imageCancel').disabled=true;});
 $('imageClear').addEventListener('click',()=>{if(working)return;for(const job of jobs)if(job.url)URL.revokeObjectURL(job.url);jobs.length=0;notice('Очередь очищена.');renderQueue();});
})();
