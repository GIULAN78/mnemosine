/* Mnemosine - service worker
   Le pagine vanno sempre prese dalla rete (così aggiornando il sito si aggiorna l'app);
   se manca la rete compare la pagina "senza connessione".
   I file statici si servono dalla cache e si aggiornano in secondo piano. */
const VERSIONE = 'mnemosine-v1';
const OFFLINE = '/static/offline.html';
const PRECACHE = [
  OFFLINE,
  '/static/css/mnemosine.css?v=2',
  '/static/js/app.js?v=1',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png'
];

self.addEventListener('install', (evento) => {
  evento.waitUntil(
    caches.open(VERSIONE)
      .then((cache) => Promise.allSettled(PRECACHE.map((url) => cache.add(url))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (evento) => {
  evento.waitUntil(
    caches.keys()
      .then((chiavi) => Promise.all(chiavi.filter((k) => k !== VERSIONE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (evento) => {
  const richiesta = evento.request;
  if (richiesta.method !== 'GET') { return; }
  const url = new URL(richiesta.url);
  if (url.origin !== self.location.origin) { return; }

  if (richiesta.mode === 'navigate') {
    evento.respondWith(
      fetch(richiesta).catch(() => caches.match(OFFLINE))
    );
    return;
  }

  if (url.pathname.startsWith('/static/')) {
    evento.respondWith(
      caches.open(VERSIONE).then((cache) =>
        cache.match(richiesta).then((salvata) => {
          const dallaRete = fetch(richiesta).then((risposta) => {
            if (risposta && risposta.ok) { cache.put(richiesta, risposta.clone()); }
            return risposta;
          }).catch(() => salvata);
          return salvata || dallaRete;
        })
      )
    );
  }
});
