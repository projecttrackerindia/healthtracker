/* Urban Health partner app: rings host-mode orders as notifications, even when the app is closed (13 Dec 2026).
   Kept small on purpose; the partner portal itself is always loaded fresh from the network. */
self.addEventListener('install',()=>self.skipWaiting());
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('push',e=>{let d={};try{d=e.data?e.data.json():{}}catch(x){d={body:e.data&&e.data.text()}}
 const ring=!!d.ring;
 const opt={body:d.body||'',icon:'/brand/png/partner-icon-192.png',badge:'/brand/png/partner-icon-192.png',tag:d.tag||'uh-partner',renotify:true,
  requireInteraction:ring,vibrate:ring?[400,150,400,150,400,150,400]:[80,40,80],data:{url:d.url||'/partner',order:d.order||''},
  actions:ring&&d.order?[{action:'open',title:'Open and answer'}]:[]};
 e.waitUntil((async()=>{const ws=await clients.matchAll({type:'window',includeUncontrolled:true});
  ws.forEach(w=>{try{w.postMessage({uh:'ring',order:d.order||''})}catch(_){}});
  return self.registration.showNotification(d.title||'Urban Health Partner',opt)})())});
self.addEventListener('notificationclick',e=>{e.notification.close();const url=(e.notification.data&&e.notification.data.url)||'/partner';
 e.waitUntil(clients.matchAll({type:'window',includeUncontrolled:true}).then(ws=>{for(const w of ws){if(w.url.includes('/partner')&&'focus' in w){try{w.postMessage({uh:'nav',url})}catch(_){}return w.focus()}}return clients.openWindow(url)}))});
