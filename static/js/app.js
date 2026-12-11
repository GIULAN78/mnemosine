/* Mnemosine - comportamento lato browser */
(function () {
  'use strict';

  var meta = document.querySelector('meta[name="csrf-token"]');
  var CSRF = meta ? meta.content : '';

  // --- Service worker (app installabile e pagina offline) ---
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () {});
    });
  }

  function avviso(testo) {
    var t = document.createElement('div');
    t.className = 'toast';
    t.setAttribute('role', 'status');
    t.textContent = testo;
    document.body.appendChild(t);
    setTimeout(function () { t.remove(); }, 2600);
  }

  function rapido(id, dati) {
    return fetch('/api/libro/' + id + '/rapido', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': CSRF },
      body: JSON.stringify(dati)
    }).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok) { throw new Error(j.errore || 'Operazione non riuscita.'); }
        return j;
      });
    });
  }

  function disegnaStelle(contenitore, voto) {
    var stelle = contenitore.querySelectorAll('.stella');
    for (var i = 0; i < stelle.length; i++) {
      stelle[i].classList.toggle('piena', !!voto && (i + 1) <= voto);
    }
  }

  // --- Voto rapido a stelle ---
  document.addEventListener('click', function (e) {
    var stella = e.target.closest ? e.target.closest('.stelle .stella') : null;
    if (!stella) { return; }
    var contenitore = stella.parentNode;
    var id = contenitore.getAttribute('data-libro');
    var valore = parseInt(stella.getAttribute('data-valore'), 10);
    var attuale = contenitore.querySelectorAll('.stella.piena').length;
    var nuovo = (attuale === valore) ? null : valore;
    disegnaStelle(contenitore, nuovo);
    rapido(id, { voto: nuovo }).then(function (j) {
      disegnaStelle(contenitore, j.voto);
      avviso(j.voto ? 'Voto: ' + j.voto + ' su 5' : 'Voto rimosso');
    }).catch(function (err) {
      disegnaStelle(contenitore, attuale);
      avviso(err.message);
    });
  });

  // --- Cambio rapido di stato ---
  document.addEventListener('change', function (e) {
    var sel = e.target;
    if (!sel.classList || !sel.classList.contains('stato-rapido')) { return; }
    var id = sel.getAttribute('data-libro');
    var radice = sel.closest('article') || document;
    rapido(id, { stato: sel.value }).then(function (j) {
      var badge = radice.querySelector('[data-badge-stato]');
      if (badge) {
        badge.className = 'badge stato-' + j.stato;
        badge.textContent = j.stato_etichetta;
      }
      avviso('Stato: ' + j.stato_etichetta);
    }).catch(function (err) { avviso(err.message); });
  });

  // --- Filtri che si applicano da soli ---
  var modulo = document.querySelector('form[data-autosubmit]');
  if (modulo) {
    modulo.addEventListener('change', function () { modulo.submit(); });
  }

  // --- Conferma prima di azioni distruttive ---
  document.addEventListener('submit', function (e) {
    var testo = e.target.getAttribute ? e.target.getAttribute('data-conferma') : null;
    if (testo && !window.confirm(testo)) { e.preventDefault(); }
  });

  // --- Scelta colore categoria ---
  var palette = document.querySelector('.palette');
  if (palette) {
    palette.addEventListener('click', function (e) {
      var b = e.target.closest('button[data-colore]');
      var campo = document.getElementById('nc-colore');
      if (b && campo) { campo.value = b.getAttribute('data-colore'); }
    });
  }

  // --- Ricerca del libro nel modulo ---
  var q = document.getElementById('cerca-q');
  var esiti = document.getElementById('cerca-esiti');
  if (q && esiti) {
    var timer = null;
    var risultati = [];

    var campo = function (id) { return document.getElementById(id); };

    var messaggio = function (testo) {
      esiti.innerHTML = '';
      var p = document.createElement('p');
      p.className = 'tenue';
      p.textContent = testo;
      esiti.appendChild(p);
    };

    var compila = function (r) {
      campo('f-titolo').value = r.titolo || '';
      campo('f-autore').value = r.autore || '';
      campo('f-isbn').value = r.isbn || '';
      campo('f-pagine').value = r.pagine || '';
      campo('f-anno').value = (r.anno === null || r.anno === undefined) ? '' : r.anno;
      campo('f-google').value = r.google_id || '';
      campo('f-copertina').value = r.copertina_url || '';
      var img = campo('anteprima');
      if (r.copertina_url) { img.src = r.copertina_url; img.hidden = false; } else { img.hidden = true; }
      esiti.innerHTML = '';
      campo('f-titolo').scrollIntoView({ behavior: 'smooth', block: 'center' });
      avviso('Dati compilati: controlla e salva');
    };

    var mostra = function (lista) {
      risultati = lista;
      esiti.innerHTML = '';
      if (!lista.length) {
        messaggio('Nessun risultato: puoi compilare i dati a mano qui sotto.');
        return;
      }
      lista.forEach(function (r, i) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'risultato';
        b.setAttribute('data-indice', i);
        var copertina;
        if (r.copertina_url) {
          copertina = document.createElement('img');
          copertina.src = r.copertina_url;
          copertina.alt = '';
          copertina.loading = 'lazy';
          copertina.referrerPolicy = 'no-referrer';
        } else {
          copertina = document.createElement('span');
          copertina.className = 'vuota';
        }
        var testo = document.createElement('span');
        var t = document.createElement('strong');
        t.textContent = r.titolo;
        var s = document.createElement('small');
        s.textContent = [r.autore, r.anno].filter(Boolean).join(' · ');
        testo.appendChild(t);
        testo.appendChild(s);
        b.appendChild(copertina);
        b.appendChild(testo);
        esiti.appendChild(b);
      });
    };

    var cerca = function () {
      var testo = q.value.trim();
      if (testo.length < 2) { esiti.innerHTML = ''; return; }
      messaggio('Cerco…');
      fetch('/api/cerca-libri?q=' + encodeURIComponent(testo), { credentials: 'same-origin' })
        .then(function (r) {
          return r.json().then(function (j) {
            if (!r.ok) { throw new Error(j.errore || 'Ricerca non riuscita.'); }
            return j;
          });
        })
        .then(function (j) { if (q.value.trim() === testo) { mostra(j.risultati || []); } })
        .catch(function (err) { messaggio(err.message + ' Puoi compilare i dati a mano.'); });
    };

    esiti.addEventListener('click', function (e) {
      var b = e.target.closest('button[data-indice]');
      if (b) { compila(risultati[parseInt(b.getAttribute('data-indice'), 10)]); }
    });
    q.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(cerca, 500); });
    q.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); clearTimeout(timer); cerca(); }
    });
    var vai = document.getElementById('cerca-vai');
    if (vai) { vai.addEventListener('click', function () { clearTimeout(timer); cerca(); }); }

    // --- Scansione del codice a barre (dove il dispositivo la supporta) ---
    var bScan = document.getElementById('scansiona');
    var box = document.getElementById('scanner');
    var video = document.getElementById('video-scan');
    var chiudiScan = document.getElementById('scan-chiudi');
    if (bScan && box && video && 'BarcodeDetector' in window && navigator.mediaDevices) {
      bScan.parentNode.hidden = false;
      var flusso = null;
      var attivo = false;

      var ferma = function () {
        attivo = false;
        if (flusso) { flusso.getTracks().forEach(function (t) { t.stop(); }); flusso = null; }
        video.srcObject = null;
        box.hidden = true;
      };

      var ciclo = function (rilevatore) {
        if (!attivo) { return; }
        rilevatore.detect(video).then(function (codici) {
          if (codici && codici.length) {
            var valore = codici[0].rawValue;
            ferma();
            q.value = valore;
            cerca();
          } else {
            setTimeout(function () { ciclo(rilevatore); }, 300);
          }
        }).catch(function () { setTimeout(function () { ciclo(rilevatore); }, 500); });
      };

      bScan.addEventListener('click', function () {
        navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false })
          .then(function (stream) {
            flusso = stream;
            video.srcObject = stream;
            return video.play();
          })
          .then(function () {
            box.hidden = false;
            attivo = true;
            ciclo(new window.BarcodeDetector({ formats: ['ean_13', 'ean_8', 'upc_a'] }));
          })
          .catch(function () { ferma(); avviso('Fotocamera non disponibile: scrivi il titolo o l\'ISBN.'); });
      });
      if (chiudiScan) { chiudiScan.addEventListener('click', ferma); }
    }
  }
})();
