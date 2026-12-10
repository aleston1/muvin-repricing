// Service worker mínimo: permite instalar la app en el celular. No cachea datos
// (la info de la moto siempre tiene que ser la del momento).
self.addEventListener('install', e => self.skipWaiting());
self.addEventListener('activate', e => self.clients.claim());
self.addEventListener('fetch', () => {});
