const CACHE='vision-shell-v13';
const ASSETS=['./','./index.html','./style.css','./app.js','./backend-client.js','./developer.js','./planner.js','./review.js','./zip.js','./image-tools.js','./manifest.json','./icons/icon-180.png','./icons/icon-192.png','./icons/icon-512.png'];
self.addEventListener('install',event=>event.waitUntil(caches.open(CACHE).then(c=>c.addAll(ASSETS)).then(()=>self.skipWaiting())));
self.addEventListener('activate',event=>event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith('vision-shell-')&&k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',event=>{
  const request=event.request, url=new URL(request.url);
  if(request.method!=='GET' || url.origin!==self.location.origin || !url.href.startsWith(self.registration.scope))return;
  const allowed=ASSETS.some(asset=>new URL(asset,self.registration.scope).href===url.href);
  if(!allowed && request.mode!=='navigate')return;
  event.respondWith(fetch(request).then(response=>{if(allowed && response.ok && response.type==='basic'){const copy=response.clone();caches.open(CACHE).then(c=>c.put(request,copy));}return response;}).catch(()=>caches.match(request).then(cached=>cached || (request.mode==='navigate' ? caches.match('./index.html') : Response.error()))));
});
