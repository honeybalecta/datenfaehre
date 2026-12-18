/* Datenfähre für Windows – Oberfläche. Der Zustand kommt vom lokalen Programm (/api/zustand), Befehle gehen an /api/befehl. */
(() => {
  'use strict';

  const KOPF = { 'X-Datenfaehre': (window.__DF || {}).geheim || '', 'Content-Type': 'application/json' };
  const $ = (s, w = document) => w.querySelector(s);
  const ordnung = new Intl.Collator('de', { numeric: true, sensitivity: 'base' });

  function el(tag, attrs, ...kinder) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') e.className = v;
      else if (k === 'text') e.textContent = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (k === 'data') Object.assign(e.dataset, v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const kind of kinder) if (kind != null) e.append(kind);
    return e;
  }

  // ───────────────────────────── Zustand ─────────────────────────────

  const bekannt = { lokal: -1, fern: -1, schlange: -1, profile: -1, log: 0 };
  let Z = null;            // letzte Momentaufnahme vom Programm
  let START = { version: '', windows: true, orte: [], protokolle: [] };
  const S = {
    lokal: { pfad: '', wurzel: false, eintraege: [], sicht: [], auswahl: new Set(), anker: null, zeiger: null, sort: { spalte: 'name', ab: false }, zeilen: new Map() },
    fern: { pfad: '', wurzel: true, eintraege: [], sicht: [], auswahl: new Set(), anker: null, zeiger: null, sort: { spalte: 'name', ab: false }, zeilen: new Map(), verlauf: [] },
    schlange: [], reiter: 'offen', profile: [], frageOffen: false, weg: false,
  };

  async function befehl(cmd, daten) {
    try {
      const r = await fetch('/api/befehl', { method: 'POST', headers: KOPF, body: JSON.stringify(Object.assign({ cmd }, daten || {})) });
      if (!r.ok) {
        const o = await r.json().catch(() => ({}));
        logZeile('fehler', o.fehler || 'Befehl fehlgeschlagen');
      }
    } catch (e) {
      logZeile('fehler', 'Das Programm antwortet nicht');
    }
    await abfragen();
  }

  let abfrageLaeuft = false, abfrageNochmal = false, abfrageUhr = 0;
  async function abfragen() {
    if (abfrageLaeuft) { abfrageNochmal = true; return; }
    clearTimeout(abfrageUhr);
    abfrageLaeuft = true;
    try {
      const r = await fetch('/api/zustand?' + new URLSearchParams(bekannt), { headers: KOPF, cache: 'no-store' });
      if (!r.ok) throw new Error(String(r.status));
      S.weg = false;
      uebernehmen(await r.json());
    } catch (e) {
      S.weg = true;
      zeichneStatus();
    }
    abfrageLaeuft = false;
    if (abfrageNochmal) { abfrageNochmal = false; return abfragen(); }   // inzwischen kam ein Befehl: gleich noch einmal nachsehen
    abfrageUhr = setTimeout(abfragen, Z && (Z.arbeitet || Z.laufend) ? 250 : 500);
  }

  function uebernehmen(z) {
    Z = z;
    for (const seite of ['lokal', 'fern']) {
      const neu = z[seite];
      if (!neu) continue;
      const s = S[seite];
      const namen = new Set(neu.eintraege.map(e => e.name));
      if (s.pfad !== neu.pfad) { s.auswahl.clear(); s.anker = s.zeiger = null; } else for (const n of [...s.auswahl]) if (!namen.has(n)) s.auswahl.delete(n);
      Object.assign(s, { pfad: neu.pfad, wurzel: neu.wurzel, eintraege: neu.eintraege });
      if (neu.verlauf) s.verlauf = neu.verlauf;
      bekannt[seite] = z[seite + 'Rev'];
      zeichneListe(seite);
    }
    if (z.schlange) { S.schlange = z.schlange; bekannt.schlange = z.schlangeRev; zeichneSchlange(); }
    else if (z.laeuft) for (const a of z.laeuft) fortschritt(a);
    if (z.profile) { S.profile = z.profile; bekannt.profile = z.profileRev; }
    if (z.log) for (const zeile of z.log) logZeile(zeile.art, zeile.text);
    bekannt.log = z.logNr;
    zeichneLeisten();
    zeichneStatus();
    if (z.frage && !S.frageOffen) rueckfrage(z.frage);
  }

  // ───────────────────────────── Formatierung ─────────────────────────────

  function groesseText(n) {
    if (n < 0) return '';
    if (n < 1024) return n + ' B';
    let wert = n / 1024, i = 0;
    const einheiten = ['KB', 'MB', 'GB', 'TB'];
    while (wert >= 1024 && i < einheiten.length - 1) { wert /= 1024; i++; }
    return (wert < 10 ? wert.toFixed(1) : wert.toFixed(0)).replace('.', ',') + ' ' + einheiten[i];
  }
  const zwei = n => String(n).padStart(2, '0');
  function datumText(ms) {
    if (!ms) return '';
    const d = new Date(ms);
    return `${zwei(d.getDate())}.${zwei(d.getMonth() + 1)}.${d.getFullYear()} ${zwei(d.getHours())}:${zwei(d.getMinutes())}`;
  }
  const dateiname = pfad => pfad.replace(/[\\/]+$/, '').split(/[\\/]/).pop();

  // ───────────────────────────── Symbole der Werkzeugleiste ─────────────────────────────

  const svg = inhalt => `<svg viewBox="0 0 20 20" aria-hidden="true">${inhalt}</svg>`;
  const SYM = {
    server: svg('<g fill="#1E6BB8"><rect x="3" y="3" width="14" height="4" rx="1"/><rect x="3" y="8" width="14" height="4" rx="1"/><rect x="3" y="13" width="14" height="4" rx="1"/></g><g fill="#fff"><circle cx="6" cy="5" r=".9"/><circle cx="6" cy="10" r=".9"/><circle cx="6" cy="15" r=".9"/></g>'),
    protokoll: svg('<rect x="3" y="3" width="14" height="14" fill="#fff" stroke="#303030" stroke-width="1.2"/><path d="M6 7h8" stroke="#303030" stroke-width="1.2"/><path d="M6 10h8" stroke="#1E6BB8" stroke-width="1.2"/><path d="M6 13h6" stroke="#138A2E" stroke-width="1.2"/>'),
    schlange: svg('<g fill="none" stroke-width="1.8" stroke-linecap="round"><path d="M7 16V5M7 4L4 8M7 4l3 4" stroke="#138A2E"/><path d="M13 4v11M13 16l-3-4M13 16l3-4" stroke="#1E6BB8"/></g>'),
    aktualisieren: svg('<path d="M15.2 13a6 6 0 1 1 .3-5.2" fill="none" stroke="#138A2E" stroke-width="1.7" stroke-linecap="round"/><path d="M13 2l5 4.5-6 1.5z" fill="#138A2E"/>'),
    start: svg('<path d="M6 4l10 6-10 6z" fill="#138A2E"/>'),
    abbrechen: svg('<circle cx="10" cy="10" r="8" fill="#C40000"/><path d="M7 7l6 6M13 7l-6 6" stroke="#fff" stroke-width="2" stroke-linecap="round"/>'),
    trennen: svg('<rect x="2" y="7" width="5" height="6" fill="#303030"/><rect x="13" y="7" width="5" height="6" fill="#303030"/><path d="M8 7l4 6M12 7l-4 6" stroke="#C40000" stroke-width="1.8" stroke-linecap="round"/>'),
    verbinden: svg('<rect x="2" y="7" width="5" height="6" fill="#303030"/><rect x="13" y="7" width="5" height="6" fill="#303030"/><path d="M7 10h6" stroke="#138A2E" stroke-width="2"/>'),
  };

  // ───────────────────────────── Menüs ─────────────────────────────

  let offenesMenue = null;
  function menueZu() {
    if (!offenesMenue) return;
    offenesMenue.el.remove();
    if (offenesMenue.zu) offenesMenue.zu();
    offenesMenue = null;
  }
  /** punkte: Liste aus '-' (Trennstrich) und { titel, aktion, aus, haken } */
  function menue(x, y, punkte, zu) {
    menueZu();
    const kasten = el('div', { class: 'menue', role: 'menu' });
    for (const p of punkte) {
      if (p === '-') { kasten.append(el('hr')); continue; }
      kasten.append(el('button', {
        type: 'button', role: 'menuitem', text: p.titel, disabled: !!p.aus, class: p.haken ? 'haken' : null, title: p.titel,
        onclick: () => { menueZu(); p.aktion(); },
      }));
    }
    $('#schicht').append(kasten);
    const r = kasten.getBoundingClientRect();
    kasten.style.left = Math.max(2, Math.min(x, innerWidth - r.width - 2)) + 'px';
    kasten.style.top = Math.max(2, Math.min(y, innerHeight - r.height - 2)) + 'px';
    offenesMenue = { el: kasten, zu };
    return kasten;
  }
  addEventListener('mousedown', e => { if (offenesMenue && !offenesMenue.el.contains(e.target) && !e.target.closest('[data-menue]')) menueZu(); }, true);
  addEventListener('blur', menueZu);
  addEventListener('resize', menueZu);
  function menueUnter(knopf, punkte, zu) {
    const r = knopf.getBoundingClientRect();
    menue(r.left, r.bottom, punkte, zu);
  }

  // ───────────────────────────── Dialoge ─────────────────────────────

  /** knoepfe: [{ text, wert, standard }] – liefert den Wert des gedrückten Knopfs (Escape und Schließen: null). */
  function dialog(titel, inhalt, knoepfe, fertig) {
    return new Promise(antwort => {
      const vorher = document.activeElement;
      const zu = wert => { huelle.remove(); removeEventListener('keydown', taste, true); if (vorher && vorher.focus) vorher.focus(); antwort(wert); };
      const koerper = el('div', { class: 'inhalt' + (typeof inhalt === 'string' ? '' : ' roh') });
      koerper.append(inhalt);
      const leiste = el('div', { class: 'knoepfe' });
      let standard = null;
      for (const k of knoepfe) {
        const b = el('button', { type: 'button', class: 'knopf', text: k.text, onclick: () => { if (!k.pruefen || k.pruefen()) zu(k.wert); } });
        if (k.standard) standard = b;
        leiste.append(b);
      }
      const kasten = el('div', { class: 'dialog', role: 'dialog', 'aria-modal': 'true', 'aria-label': titel }, el('h2', { text: titel }), koerper, leiste);
      const huelle = el('div', { class: 'dunkel' }, kasten);
      const taste = e => {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); zu(null); }
        else if (e.key === 'Enter' && standard && e.target.tagName !== 'BUTTON' && e.target.tagName !== 'SELECT') { e.preventDefault(); e.stopPropagation(); standard.click(); }
        else if (!kasten.contains(e.target)) e.stopPropagation();
      };
      addEventListener('keydown', taste, true);
      $('#schicht').append(huelle);
      const erstes = kasten.querySelector('input, select') || standard || leiste.lastChild;
      if (erstes) { erstes.focus(); if (erstes.select) erstes.select(); }
      if (fertig) fertig(kasten);
    });
  }
  const bestaetigen = (titel, text, ja) => dialog(titel, text, [{ text: ja, wert: true, standard: true }, { text: 'Abbrechen', wert: false }]).then(Boolean);
  async function eingabe(titel, frage, start) {
    const feld = el('input', { class: 'feld', value: start || '', spellcheck: 'false' });
    const ok = await dialog(titel, el('div', {}, el('div', { text: frage, style: 'margin-bottom:8px' }), feld),
      [{ text: 'OK', wert: true, standard: true, pruefen: () => feld.value.trim() !== '' && !/[\\/]/.test(feld.value) }, { text: 'Abbrechen', wert: false }]);
    return ok ? feld.value.trim() : null;
  }

  async function rueckfrage(frage) {
    S.frageOffen = true;
    const ja = await dialog(frage.titel, frage.text, [{ text: frage.ja, wert: true }, { text: 'Abbrechen', wert: false, standard: true }]);
    await befehl('frage_antwort', { ja: !!ja });
    S.frageOffen = false;
  }

  // ───────────────────────────── Nachrichtenprotokoll ─────────────────────────────

  const logEl = $('#log');
  const LOGTITEL = { status: 'Status:', befehl: 'Befehl:', antwort: 'Antwort:', fehler: 'Fehler:' };
  function logZeile(art, text) {
    const unten = logEl.scrollTop + logEl.clientHeight >= logEl.scrollHeight - 6;
    logEl.append(el('div', { class: art }, el('b', { text: LOGTITEL[art] || '' }), el('span', { text })));
    while (logEl.childElementCount > 1500) logEl.firstChild.remove();
    if (unten) logEl.scrollTop = logEl.scrollHeight;
  }
  logEl.addEventListener('contextmenu', e => {
    e.preventDefault();
    const markiert = String(getSelection());
    menue(e.clientX, e.clientY, [
      { titel: 'Kopieren', aus: !markiert, aktion: () => navigator.clipboard.writeText(markiert) },
      { titel: 'Alles kopieren', aus: !logEl.childElementCount, aktion: () => navigator.clipboard.writeText([...logEl.children].map(z => z.firstChild.textContent + '\t' + z.lastChild.textContent).join('\r\n')) },
      '-',
      { titel: 'Alles löschen', aus: !logEl.childElementCount, aktion: () => { logEl.textContent = ''; befehl('log_leeren'); } },
    ]);
  });

  // ───────────────────────────── Dateifenster ─────────────────────────────

  const SPALTEN = [['name', 'Dateiname', ''], ['groesse', 'Dateigröße', 'rechts'], ['geaendert', 'Zuletzt geändert', '']];
  const teil = (seite, klasse) => $(`.seite[data-seite="${seite}"] ${klasse}`);
  const verbunden = () => !!(Z && Z.verbunden);
  const bereit = seite => seite === 'lokal' ? !S.lokal.wurzel || !START.windows : verbunden();

  function zeichneListe(seite) {
    const s = S[seite], liste = teil(seite, '.liste'), kopf = teil(seite, '.kopf'), feld = $('#p-' + seite);
    if (document.activeElement !== feld) feld.value = s.pfad;
    kopf.textContent = '';
    for (const [spalte, titel, klasse] of SPALTEN) {
      kopf.append(el('span', { class: klasse, data: { spalte }, text: titel + (s.sort.spalte === spalte ? (s.sort.ab ? ' ▼' : ' ▲') : '') }));
    }
    const richtung = s.sort.ab ? -1 : 1;
    s.sicht = [...s.eintraege].sort((a, b) => (b.ordner - a.ordner) || richtung * (
      s.sort.spalte === 'name' ? ordnung.compare(a.name, b.name) : (a[s.sort.spalte] - b[s.sort.spalte]) || ordnung.compare(a.name, b.name)));
    const oben = liste.scrollTop;
    const stueck = document.createDocumentFragment();
    s.zeilen = new Map();
    const laufwerke = seite === 'lokal' && s.wurzel && START.windows;
    if (seite === 'fern' && !verbunden()) {
      stueck.append(el('div', { class: 'leer', text: 'Mit keinem Server verbunden' }));
    } else {
      if (!s.wurzel) stueck.append(el('div', { class: 'zeile ordner', data: { name: '..' } }, el('span', { class: 'name', text: '..' }), el('span'), el('span')));
      for (const e of s.sicht) {
        const z = el('div', { class: 'zeile ' + (laufwerke ? 'laufwerk' : e.ordner ? 'ordner' : 'datei') + (s.auswahl.has(e.name) ? ' gewaehlt' : ''), draggable: laufwerke ? null : 'true', data: { name: e.name } },
          el('span', { class: 'name', text: e.name, title: e.name }),
          el('span', { class: 'rechts', text: e.ordner ? '' : groesseText(e.groesse) }),
          el('span', { text: datumText(e.geaendert) }));
        s.zeilen.set(e.name, z);
        stueck.append(z);
      }
      if (!s.sicht.length) stueck.append(el('div', { class: 'leer', text: 'Leere Verzeichnisliste' }));
    }
    liste.textContent = '';
    liste.append(stueck);
    liste.scrollTop = oben;
    zeichneFuss(seite);
  }

  function zeichneFuss(seite) {
    const s = S[seite];
    const gewaehlt = s.sicht.filter(e => s.auswahl.has(e.name));
    const quelle = gewaehlt.length ? gewaehlt : s.sicht;
    const dateien = quelle.filter(e => !e.ordner), ordner = quelle.length - dateien.length;
    teil(seite, '.fuss').textContent = (seite === 'fern' && !verbunden()) ? 'Nicht verbunden.'
      : `${gewaehlt.length ? 'Ausgewählt: ' : ''}${dateien.length} ${dateien.length === 1 ? 'Datei' : 'Dateien'} und ${ordner} ${ordner === 1 ? 'Verzeichnis' : 'Verzeichnisse'}. Gesamtgröße: ${groesseText(dateien.reduce((n, e) => n + e.groesse, 0))}`;
  }

  function markieren(seite) {
    const s = S[seite];
    for (const [name, z] of s.zeilen) {
      z.classList.toggle('gewaehlt', s.auswahl.has(name));
      z.classList.toggle('zeiger', s.zeiger === name);
    }
    zeichneFuss(seite);
    zeichneLeisten();
  }
  function waehle(seite, namen, anker) {
    const s = S[seite];
    s.auswahl = new Set(namen);
    if (anker !== undefined) s.anker = s.zeiger = anker;
    markieren(seite);
  }
  function waehleBis(seite, name) {
    const s = S[seite], namen = s.sicht.map(e => e.name);
    const a = namen.indexOf(s.anker), b = namen.indexOf(name);
    if (a < 0 || b < 0) return waehle(seite, [name], name);
    s.auswahl = new Set(namen.slice(Math.min(a, b), Math.max(a, b) + 1));
    s.zeiger = name;
    markieren(seite);
  }
  const gewaehlte = seite => S[seite].sicht.filter(e => S[seite].auswahl.has(e.name)).map(e => e.name);

  function oeffne(seite, name) {
    const s = S[seite];
    if (name === '..') return befehl(seite + '_eltern');
    const e = s.eintraege.find(x => x.name === name);
    if (!e) return;
    if (e.ordner) return befehl(seite + '_kind', { name });
    if (verbunden()) uebertrage(seite, [name], true);
  }
  const uebertrage = (seite, namen, sofort) => befehl('uebertragen', { richtung: seite === 'lokal' ? 'hoch' : 'runter', namen, sofort });

  async function aktion(seite, was) {
    const namen = gewaehlte(seite);
    if (was === 'uebertragen' || was === 'einreihen') {
      if (namen.length && verbunden()) uebertrage(seite, namen, was === 'uebertragen');
    } else if (was === 'ordner') {
      if (!bereit(seite)) return;
      const name = await eingabe('Verzeichnis erstellen', 'Bitte den Namen des neuen Verzeichnisses eingeben:', 'Neues Verzeichnis');
      if (name) befehl(seite + '_ordner', { name });
    } else if (was === 'umbenennen') {
      if (namen.length !== 1 || !bereit(seite)) return;
      const neu = await eingabe('Umbenennen', `Neuer Name für „${namen[0]}“:`, namen[0]);
      if (neu && neu !== namen[0]) befehl(seite + '_umbenennen', { name: namen[0], neu });
    } else if (was === 'loeschen') {
      if (!namen.length || !bereit(seite)) return;
      const mitOrdner = S[seite].eintraege.some(e => e.ordner && S[seite].auswahl.has(e.name));
      const wohin = seite === 'lokal' && START.windows ? 'in den Papierkorb verschieben' : (seite === 'fern' ? 'vom Server löschen' : 'löschen');
      const text = (namen.length === 1 ? `„${namen[0]}“ wirklich ${wohin}?` : `${namen.length} Objekte wirklich ${wohin}?`)
        + (mitOrdner && seite === 'fern' ? '\nVerzeichnisse werden mit ihrem gesamten Inhalt gelöscht.' : '');
      if (await bestaetigen('Löschen bestätigen', text, 'Löschen')) befehl(seite + '_loeschen', { namen });
    } else if (was === 'aktualisieren') {
      befehl(seite + '_aktualisieren');
    } else if (was === 'alles') {
      waehle(seite, S[seite].sicht.map(e => e.name));
    }
  }

  function listenMenue(seite, x, y) {
    const n = gewaehlte(seite).length;
    menue(x, y, [
      { titel: seite === 'lokal' ? 'Hochladen' : 'Herunterladen', aus: !n || !verbunden(), aktion: () => aktion(seite, 'uebertragen') },
      { titel: 'Zur Warteschlange hinzufügen', aus: !n || !verbunden(), aktion: () => aktion(seite, 'einreihen') },
      '-',
      { titel: 'Verzeichnis erstellen', aus: !bereit(seite), aktion: () => aktion(seite, 'ordner') },
      { titel: 'Umbenennen', aus: n !== 1 || !bereit(seite), aktion: () => aktion(seite, 'umbenennen') },
      { titel: 'Löschen', aus: !n || !bereit(seite), aktion: () => aktion(seite, 'loeschen') },
      '-',
      { titel: 'Aktualisieren', aus: seite === 'fern' && !verbunden(), aktion: () => aktion(seite, 'aktualisieren') },
      { titel: 'Alles auswählen', aus: !S[seite].sicht.length, aktion: () => aktion(seite, 'alles') },
    ]);
  }

  for (const seite of ['lokal', 'fern']) {
    const s = S[seite], liste = teil(seite, '.liste');
    const andere = seite === 'lokal' ? 'fern' : 'lokal';
    let spaeter = null;   // Klick auf eine von mehreren gewählten Zeilen: erst beim Loslassen auf diese eine verkleinern (sonst ginge Ziehen nicht)

    liste.addEventListener('mousedown', e => {
      const z = e.target.closest('.zeile');
      spaeter = null;
      if (!z || z.dataset.name === '..') { if (e.button === 0 && !e.ctrlKey) waehle(seite, [], null); return; }
      const name = z.dataset.name;
      if (e.button === 2) { if (!s.auswahl.has(name)) waehle(seite, [name], name); return; }
      if (e.button !== 0) return;
      if (e.shiftKey) waehleBis(seite, name);
      else if (e.ctrlKey) { const neu = new Set(s.auswahl); neu.has(name) ? neu.delete(name) : neu.add(name); waehle(seite, neu, name); }
      else if (s.auswahl.has(name) && s.auswahl.size > 1) { spaeter = name; s.zeiger = name; }
      else waehle(seite, [name], name);
    });
    liste.addEventListener('click', e => { if (spaeter && !e.ctrlKey && !e.shiftKey) waehle(seite, [spaeter], spaeter); spaeter = null; });
    liste.addEventListener('dblclick', e => { const z = e.target.closest('.zeile'); if (z) oeffne(seite, z.dataset.name); });
    liste.addEventListener('contextmenu', e => { e.preventDefault(); liste.focus(); listenMenue(seite, e.clientX, e.clientY); });

    liste.addEventListener('keydown', e => {
      const namen = s.sicht.map(x => x.name);
      const i = namen.indexOf(s.zeiger);
      const geh = ziel => {
        if (!namen.length) return;
        const name = namen[Math.max(0, Math.min(namen.length - 1, ziel))];
        e.shiftKey ? waehleBis(seite, name) : waehle(seite, [name], name);
        const z = s.zeilen.get(name);
        if (z) z.scrollIntoView({ block: 'nearest' });
      };
      const seitenhoehe = Math.max(1, Math.floor(liste.clientHeight / 20) - 1);
      if (e.key === 'ArrowDown') geh(i + 1);
      else if (e.key === 'ArrowUp') geh(i < 0 ? 0 : i - 1);
      else if (e.key === 'PageDown') geh(i + seitenhoehe);
      else if (e.key === 'PageUp') geh(i - seitenhoehe);
      else if (e.key === 'Home') geh(0);
      else if (e.key === 'End') geh(namen.length - 1);
      else if (e.key === 'Enter') { if (s.zeiger) oeffne(seite, s.zeiger); }
      else if (e.key === 'Backspace') { if (!s.wurzel) befehl(seite + '_eltern'); }
      else if (e.key === 'Delete') aktion(seite, 'loeschen');
      else if (e.key === 'F2') aktion(seite, 'umbenennen');
      else if (e.key === 'a' && e.ctrlKey) aktion(seite, 'alles');
      else return;
      e.preventDefault();
    });

    // Ziehen zwischen den beiden Fenstern überträgt
    liste.addEventListener('dragstart', e => {
      const z = e.target.closest('.zeile');
      if (!z || z.dataset.name === '..' || !verbunden()) return e.preventDefault();
      if (!s.auswahl.has(z.dataset.name)) waehle(seite, [z.dataset.name], z.dataset.name);
      spaeter = null;
      e.dataTransfer.setData('application/x-datenfaehre', seite);
      e.dataTransfer.effectAllowed = 'copy';
    });
    liste.addEventListener('dragover', e => {
      if (![...e.dataTransfer.types].includes('application/x-datenfaehre')) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'copy';
      liste.classList.add('ziel');
    });
    liste.addEventListener('dragleave', () => liste.classList.remove('ziel'));
    liste.addEventListener('drop', e => {
      liste.classList.remove('ziel');
      if (e.dataTransfer.getData('application/x-datenfaehre') !== andere) return;
      e.preventDefault();
      const namen = gewaehlte(andere);
      if (namen.length) uebertrage(andere, namen, true);
    });

    teil(seite, '.kopf').addEventListener('click', e => {
      const spalte = e.target.dataset.spalte;
      if (!spalte) return;
      s.sort = { spalte, ab: s.sort.spalte === spalte ? !s.sort.ab : false };
      zeichneListe(seite);
    });
    const feld = $('#p-' + seite);
    feld.addEventListener('keydown', e => {
      if (e.key === 'Enter') { befehl(seite + '_oeffnen', { pfad: feld.value }); liste.focus(); }
      else if (e.key === 'Escape') { feld.value = s.pfad; liste.focus(); }
    });
    feld.addEventListener('blur', () => { feld.value = s.pfad; });
    $(`[data-orte="${seite}"]`).addEventListener('click', e => {
      const punkte = seite === 'lokal'
        ? START.orte.map(o => ({ titel: o.titel === o.pfad ? o.pfad : `${o.titel}  (${o.pfad})`, aktion: () => befehl('lokal_oeffnen', { pfad: o.pfad }) }))
        : ['/', ...S.fern.verlauf.filter(p => p !== '/')].map(p => ({ titel: p, aus: !verbunden(), aktion: () => befehl('fern_oeffnen', { pfad: p }) }));
      menueUnter(e.currentTarget, punkte);
    });
  }

  // ───────────────────────────── Warteschlange ─────────────────────────────

  const REITER = [['offen', 'Zu übertragende Dateien', ['wartet', 'laeuft']], ['fehl', 'Fehlgeschlagene Übertragungen', ['fehler']], ['fertig', 'Erfolgreiche Übertragungen', ['fertig', 'uebersprungen']]];
  const STATUSTEXT = { wartet: 'Wartet', fertig: 'Übertragen', uebersprungen: 'Übersprungen', fehler: 'Fehler' };
  const MAX_ZEILEN = 3000;
  const schlangenliste = $('#schlangenliste');

  function balken(a) {
    const anteil = a.groesse > 0 ? Math.max(0, Math.min(1, a.uebertragen / a.groesse)) : 0;
    return el('span', { class: 'balken' }, el('i', { style: `width:${(anteil * 100).toFixed(1)}%` }), el('em', { text: a.ordner ? 'Verzeichnis' : Math.floor(anteil * 100) + ' %' }));
  }
  function zeichneSchlange() {
    const leiste = $('#reiter');
    leiste.textContent = '';
    for (const [id, titel, status] of REITER) {
      const n = S.schlange.filter(a => status.includes(a.status)).length;
      leiste.append(el('button', { type: 'button', role: 'tab', class: S.reiter === id ? 'an' : null, 'aria-selected': String(S.reiter === id), text: titel + (n ? ` (${n})` : ''), onclick: () => { S.reiter = id; zeichneSchlange(); } }));
    }
    const status = REITER.find(r => r[0] === S.reiter)[2];
    const sicht = S.schlange.filter(a => status.includes(a.status));
    const oben = schlangenliste.scrollTop;
    const stueck = document.createDocumentFragment();
    for (const a of sicht.slice(0, MAX_ZEILEN)) {
      stueck.append(el('div', { class: 'zeile', data: { id: a.id } },
        el('span', { text: a.lokal, title: a.lokal }),
        el('span', { class: 'mitte', text: a.richtung === 'hoch' ? '-->>' : '<<--' }),
        el('span', { text: a.fern, title: a.fern }),
        el('span', { class: 'rechts', text: a.ordner ? '' : groesseText(a.groesse) }),
        a.status === 'laeuft' ? balken(a) : el('span', { class: a.status === 'fehler' ? 'fehlertext' : null, text: a.status === 'fehler' ? a.fehler : STATUSTEXT[a.status], title: a.fehler || null })));
    }
    if (sicht.length > MAX_ZEILEN) stueck.append(el('div', { class: 'leer', text: `… und ${sicht.length - MAX_ZEILEN} weitere` }));
    schlangenliste.textContent = '';
    schlangenliste.append(stueck);
    schlangenliste.scrollTop = oben;
  }
  function fortschritt(a) {
    const eintrag = S.schlange.find(x => x.id === a.id);
    if (eintrag) Object.assign(eintrag, a);
    const z = schlangenliste.querySelector(`.zeile[data-id="${a.id}"]`);
    if (!z || !eintrag) return;
    z.children[3].textContent = eintrag.ordner ? '' : groesseText(eintrag.groesse);
    z.lastChild.replaceWith(balken(eintrag));
  }
  function schlangenPunkte() {
    const zahl = status => S.schlange.filter(a => status.includes(a.status)).length;
    return [
      { titel: 'Warteschlange abarbeiten', aus: !Z || Z.arbeitet || !zahl(['wartet']), aktion: () => befehl('schlange_starten') },
      { titel: 'Übertragung anhalten', aus: !Z || !Z.arbeitet, aktion: () => befehl('abbrechen') },
      '-',
      { titel: 'Fehlgeschlagene erneut versuchen', aus: !zahl(['fehler']), aktion: () => { S.reiter = 'offen'; befehl('erneut_versuchen'); } },
      { titel: 'Abgeschlossene entfernen', aus: !zahl(['fertig', 'uebersprungen', 'fehler']), aktion: () => befehl('schlange_entfernen', { welche: ['fertig', 'uebersprungen', 'fehler'] }) },
      { titel: 'Alle entfernen', aus: !S.schlange.length, aktion: async () => { await befehl('abbrechen'); befehl('schlange_entfernen', { welche: ['wartet', 'fertig', 'uebersprungen', 'fehler'] }); } },
    ];
  }
  $('#schlange').addEventListener('contextmenu', e => { e.preventDefault(); menue(e.clientX, e.clientY, schlangenPunkte()); });

  // ───────────────────────────── Leisten ─────────────────────────────

  const schalte = name => befehl('einstellung', { name, wert: !(Z && Z.einst[name]) });
  const WERKZEUGE = [
    ['server', 'Servermanager öffnen', () => servermanager()],
    '-',
    ['protokoll', 'Nachrichtenprotokoll ein- oder ausblenden', () => schalte('zeigeLog'), () => ({ an: Z.einst.zeigeLog })],
    ['schlange', 'Warteschlange ein- oder ausblenden', () => schalte('zeigeSchlange'), () => ({ an: Z.einst.zeigeSchlange })],
    '-',
    ['aktualisieren', 'Dateilisten aktualisieren (F5)', () => { befehl('lokal_aktualisieren'); if (verbunden()) befehl('fern_aktualisieren'); }],
    ['start', 'Warteschlange abarbeiten', () => befehl('schlange_starten'), () => ({ aus: Z.arbeitet, an: Z.arbeitet })],
    ['abbrechen', 'Laufende Übertragung abbrechen', () => befehl('abbrechen'), () => ({ aus: !Z.arbeitet })],
    '-',
    ['trennen', 'Verbindung zum Server trennen', () => befehl('trennen'), () => ({ aus: !Z.verbunden })],
    ['verbinden', 'Verbindung zum Server neu herstellen', () => befehl('neu_verbinden'), () => ({ aus: !Z.kannNeu })],
  ];
  const werkzeugKnoepfe = [];
  for (const w of WERKZEUGE) {
    if (w === '-') { $('#werkzeuge').append(el('span', { class: 'strich' })); continue; }
    const b = el('button', { type: 'button', title: w[1], 'aria-label': w[1], onclick: w[2] });
    b.innerHTML = SYM[w[0]];
    werkzeugKnoepfe.push([b, w[3]]);
    $('#werkzeuge').append(b);
  }

  const MENUES = [
    ['Datei', () => [
      { titel: 'Servermanager …', aktion: servermanager },
      { titel: 'Einstellungen …', aktion: einstellungen },
    ]],
    ['Ansicht', () => [
      { titel: 'Schnellverbindungsleiste', haken: Z.einst.zeigeSchnell, aktion: () => schalte('zeigeSchnell') },
      { titel: 'Nachrichtenprotokoll', haken: Z.einst.zeigeLog, aktion: () => schalte('zeigeLog') },
      { titel: 'Warteschlange', haken: Z.einst.zeigeSchlange, aktion: () => schalte('zeigeSchlange') },
      '-',
      { titel: 'Versteckte Dateien anzeigen', haken: Z.einst.versteckt, aktion: () => schalte('versteckt') },
      { titel: 'Aktualisieren (F5)', aktion: () => { befehl('lokal_aktualisieren'); if (verbunden()) befehl('fern_aktualisieren'); } },
    ]],
    ['Transfer', schlangenPunkte],
    ['Server', () => [
      { titel: 'Trennen', aus: !Z.verbunden, aktion: () => befehl('trennen') },
      { titel: 'Neu verbinden', aus: !Z.kannNeu, aktion: () => befehl('neu_verbinden') },
      '-',
      ...(S.profile.length ? S.profile.map(p => ({ titel: p.name || p.host, aktion: () => verbindeProfil(p) })) : [{ titel: 'Noch keine gespeicherten Server', aus: true, aktion: () => { } }]),
    ]],
    ['Hilfe', () => [
      { titel: 'Über Datenfähre …', aktion: () => dialog('Über Datenfähre', `Datenfähre ${START.version}\n\nDateien per FTP, FTP über TLS und SFTP übertragen.\nby Honey Balecta`, [{ text: 'OK', wert: true, standard: true }]) },
    ]],
  ];
  for (const [titel, punkte] of MENUES) {
    const b = el('button', { type: 'button', text: titel, data: { menue: titel } });
    const auf = () => { if (!Z) return; b.classList.add('offen'); menueUnter(b, punkte(), () => b.classList.remove('offen')); };
    b.addEventListener('click', () => (offenesMenue && b.classList.contains('offen')) ? menueZu() : auf());
    b.addEventListener('mouseenter', () => { if (offenesMenue && $('#menueleiste .offen') && !b.classList.contains('offen')) auf(); });
    $('#menueleiste').append(b);
  }

  function zeichneLeisten() {
    if (!Z) return;
    for (const [b, zustand] of werkzeugKnoepfe) {
      const z = zustand ? zustand() : {};
      b.disabled = !!z.aus;
      b.classList.toggle('an', !!z.an);
    }
    $('#schnell').hidden = !Z.einst.zeigeSchnell;
    logEl.hidden = !Z.einst.zeigeLog;
    $('[data-teiler="log"]').hidden = !Z.einst.zeigeLog;
    $('#schlange').hidden = !Z.einst.zeigeSchlange;
    $('[data-teiler="schlange"]').hidden = !Z.einst.zeigeSchlange;
  }

  function zeichneStatus() {
    const leiste = $('#statuszeile');
    leiste.classList.toggle('weg', S.weg);
    if (S.weg || !Z) { $('#st-links').textContent = S.weg ? 'Das Programm antwortet nicht' : ''; return; }
    $('#st-links').textContent = Z.laufend ? 'Bitte warten …' : Z.verbunden && Z.aktiv ? `Verbunden mit ${Z.aktiv.host}` : 'Nicht verbunden';
    const offen = S.schlange.filter(a => a.status === 'wartet' || a.status === 'laeuft');
    const rest = offen.reduce((n, a) => n + Math.max(0, a.groesse - a.uebertragen), 0);
    $('#st-rechts').textContent = !offen.length ? 'Warteschlange: leer'
      : `Warteschlange: ${groesseText(rest)}` + (Z.arbeitet && Z.tempo > 0 ? ` · ${groesseText(Z.tempo)}/s` : '');
  }

  // ───────────────────────────── Schnellverbindung ─────────────────────────────

  const SCHEMA = { SFTP: 'sftp://', FTP: 'ftp://', FTPS: 'ftpes://', FTPS_IMPLIZIT: 'ftps://' };
  function verbindeProfil(p) {
    $('#s-host').value = SCHEMA[p.protokoll] + p.host;
    $('#s-benutzer').value = p.benutzer;
    $('#s-passwort').value = '';
    $('#s-passwort').placeholder = p.hatPasswort ? '(gespeichert)' : '';
    $('#s-port').value = p.port || '';
    befehl('verbinden_profil', { id: p.id });
  }
  $('#schnell').addEventListener('submit', e => {
    e.preventDefault();
    befehl('verbinden_schnell', { host: $('#s-host').value, benutzer: $('#s-benutzer').value, passwort: $('#s-passwort').value, port: $('#s-port').value });
  });
  for (const id of ['s-host', 's-benutzer', 's-port']) $('#' + id).addEventListener('input', () => { $('#s-passwort').placeholder = ''; });
  $('#s-port').addEventListener('input', e => { e.target.value = e.target.value.replace(/\D/g, ''); });
  $('#s-liste').dataset.menue = 'liste';
  $('#s-liste').addEventListener('click', e => {
    menueUnter(e.currentTarget, [
      ...(S.profile.length ? S.profile.map(p => ({ titel: p.name || p.host, aktion: () => verbindeProfil(p) })) : [{ titel: 'Noch keine gespeicherten Server', aus: true, aktion: () => { } }]),
      '-',
      { titel: 'Zugangsdaten beim Verbinden speichern', haken: Z && Z.einst.schnellSpeichern, aktion: () => schalte('schnellSpeichern') },
      { titel: 'Servermanager …', aktion: servermanager },
    ]);
  });

  // ───────────────────────────── Servermanager und Einstellungen ─────────────────────────────

  async function servermanager() {
    const liste = S.profile.map(p => Object.assign({ passwort: null }, p));
    let gewaehlt = liste.length ? liste[0].id : null;
    const eintraege = el('div', { class: 'eintraege', tabindex: '0' });
    const formular = el('div', { class: 'formular' });
    const loeschen = el('button', { type: 'button', class: 'knopf', text: 'Löschen' });
    const aktuell = () => liste.find(p => p.id === gewaehlt);
    const feld = (schluessel, attrs) => el('input', Object.assign({ class: 'feld', spellcheck: 'false', value: String(aktuell()[schluessel] ?? ''), oninput: e => { aktuell()[schluessel] = e.target.value; if (schluessel === 'name') zeichneEintraege(); } }, attrs || {}));
    const zeile = (text, steuer) => { const id = 'f' + Math.random().toString(36).slice(2); steuer.id = id; formular.append(el('label', { for: id, text }), steuer); };

    function zeichneEintraege() {
      eintraege.textContent = '';
      for (const p of liste) eintraege.append(el('div', { class: p.id === gewaehlt ? 'gewaehlt' : null, text: p.name || p.host || 'Neuer Server', onmousedown: () => { gewaehlt = p.id; zeichne(); } }));
      loeschen.disabled = !aktuell();
    }
    function zeichne() {
      zeichneEintraege();
      formular.textContent = '';
      const p = aktuell();
      if (!p) { formular.append(el('div', { class: 'voll', style: 'color:#5F5F5F', text: 'Über „Neuer Server“ einen Eintrag anlegen.' })); return; }
      zeile('Name:', feld('name'));
      const wahl = el('select', { onchange: e => { const alt = START.protokolle.find(x => x.id === p.protokoll), neu = START.protokolle.find(x => x.id === e.target.value); if (!p.port || Number(p.port) === alt.port) p.port = neu.port; p.protokoll = neu.id; zeichne(); } });
      for (const art of START.protokolle) wahl.append(el('option', { value: art.id, text: art.titel, selected: art.id === p.protokoll }));
      zeile('Protokoll:', wahl);
      zeile('Server:', feld('host'));
      zeile('Port:', feld('port', { style: 'width:80px', inputmode: 'numeric', maxlength: '5' }));
      zeile('Benutzername:', feld('benutzer'));
      zeile('Passwort:', el('input', { class: 'feld', type: 'password', placeholder: p.hatPasswort && p.passwort === null ? '(gespeichert – zum Ändern neu eingeben)' : '', value: p.passwort || '', oninput: e => { p.passwort = e.target.value; } }));
      if (p.protokoll !== 'SFTP') formular.append(el('label', { class: 'voll wahl' }, el('input', { type: 'checkbox', checked: p.passiv, onchange: e => { p.passiv = e.target.checked; } }), 'Passiver Übertragungsmodus (empfohlen)'));
      zeile('Lokales Verzeichnis:', feld('lokalverzeichnis'));
      zeile('Server-Verzeichnis:', feld('startverzeichnis'));
      if (p.protokoll === 'FTP') formular.append(el('div', { class: 'voll hinweis', text: 'Hinweis: Bei unverschlüsseltem FTP werden Passwort und Dateien im Klartext übertragen.' }));
    }
    const neu = el('button', { type: 'button', class: 'knopf', text: 'Neuer Server', onclick: () => {
      const p = { id: crypto.randomUUID(), name: 'Neuer Server', protokoll: 'FTPS', host: '', port: 21, benutzer: '', passwort: '', passiv: true, startverzeichnis: '', lokalverzeichnis: '', hatPasswort: false };
      liste.push(p); gewaehlt = p.id; zeichne();
      const erstes = formular.querySelector('input'); if (erstes) { erstes.focus(); erstes.select(); }
    } });
    loeschen.addEventListener('click', () => { const i = liste.findIndex(p => p.id === gewaehlt); if (i < 0) return; liste.splice(i, 1); gewaehlt = (liste[Math.min(i, liste.length - 1)] || {}).id || null; zeichne(); });
    zeichne();
    const inhalt = el('div', { class: 'manager' },
      el('div', { class: 'links' }, el('div', { text: 'Eintrag auswählen:', style: 'margin-bottom:4px' }), eintraege, el('div', { class: 'knoepfe2' }, neu, loeschen)),
      formular);
    const wert = await dialog('Servermanager', inhalt, [
      { text: 'Verbinden', wert: 'verbinden', pruefen: () => !!(aktuell() && String(aktuell().host).trim()) },
      { text: 'OK', wert: 'ok', standard: true },
      { text: 'Abbrechen', wert: null },
    ]);
    if (!wert) return;
    const sauber = liste.map(p => ({ id: p.id, name: p.name, protokoll: p.protokoll, host: p.host, port: Number(p.port) || 0, benutzer: p.benutzer, passwort: p.passwort, passiv: p.passiv, startverzeichnis: p.startverzeichnis, lokalverzeichnis: p.lokalverzeichnis }));
    await befehl('profile_speichern', { profile: sauber });
    if (wert === 'verbinden' && aktuell()) verbindeProfil(Object.assign({}, aktuell(), { hatPasswort: aktuell().hatPasswort || !!aktuell().passwort }));
  }

  async function einstellungen() {
    const regeln = [['ueberschreiben', 'Überschreiben'], ['ueberspringen', 'Überspringen'], ['fortsetzen', 'Übertragung fortsetzen']];
    const gruppe = el('div', { class: 'gruppe' }, el('b', { text: 'Wenn die Zieldatei bereits existiert:' }));
    for (const [wert, titel] of regeln) gruppe.append(el('label', { class: 'wahl' }, el('input', { type: 'radio', name: 'vorhanden', value: wert, checked: Z.einst.vorhanden === wert }), titel));
    const versteckt = el('input', { type: 'checkbox', checked: Z.einst.versteckt });
    const speichern = el('input', { type: 'checkbox', checked: Z.einst.schnellSpeichern });
    const inhalt = el('div', {}, gruppe,
      el('div', { class: 'gruppe' }, el('b', { text: 'Lokale Dateiansicht:' }), el('label', { class: 'wahl' }, versteckt, 'Versteckte Dateien anzeigen')),
      el('div', { class: 'gruppe' }, el('b', { text: 'Schnellverbindung:' }), el('label', { class: 'wahl' }, speichern, 'Zugangsdaten beim Verbinden im Servermanager speichern')));
    const ok = await dialog('Einstellungen', inhalt, [{ text: 'OK', wert: true, standard: true }, { text: 'Abbrechen', wert: false }]);
    if (!ok) return;
    const regel = inhalt.querySelector('input[name="vorhanden"]:checked').value;
    if (regel !== Z.einst.vorhanden) await befehl('einstellung', { name: 'vorhanden', wert: regel });
    if (versteckt.checked !== Z.einst.versteckt) await befehl('einstellung', { name: 'versteckt', wert: versteckt.checked });
    if (speichern.checked !== Z.einst.schnellSpeichern) await befehl('einstellung', { name: 'schnellSpeichern', wert: speichern.checked });
  }

  // ───────────────────────────── Teiler und Tasten ─────────────────────────────

  const layout = { log: 96, schlange: 150, links: 50 };
  function setzeLayout() {
    const stil = document.documentElement.style;
    stil.setProperty('--log-h', layout.log + 'px');
    stil.setProperty('--schlange-h', layout.schlange + 'px');
    stil.setProperty('--links', layout.links + '%');
  }
  for (const teiler of document.querySelectorAll('.teiler')) {
    teiler.addEventListener('mousedown', e => {
      e.preventDefault();
      const art = teiler.dataset.teiler, x0 = e.clientX, y0 = e.clientY, start = layout[art], breite = $('#fenster').clientWidth;
      const zieh = ev => {
        if (art === 'log') layout.log = Math.max(40, Math.min(innerHeight - 320, start + ev.clientY - y0));
        else if (art === 'schlange') layout.schlange = Math.max(70, Math.min(innerHeight - 320, start - (ev.clientY - y0)));
        else layout.links = Math.max(15, Math.min(85, start + (ev.clientX - x0) * 100 / breite));
        setzeLayout();
      };
      const ende = () => { removeEventListener('mousemove', zieh); removeEventListener('mouseup', ende); befehl('einstellung', { name: 'layout', wert: layout }); };
      addEventListener('mousemove', zieh);
      addEventListener('mouseup', ende);
    });
  }

  addEventListener('keydown', e => {
    if (e.key === 'Escape') menueZu();
    if (e.key === 'F5') { e.preventDefault(); befehl('lokal_aktualisieren'); if (verbunden()) befehl('fern_aktualisieren'); }
    if (e.key === 's' && e.ctrlKey && !$('.dunkel')) { e.preventDefault(); servermanager(); }
  });
  addEventListener('contextmenu', e => { if (!e.target.closest('input')) e.preventDefault(); });
  addEventListener('dragover', e => e.preventDefault());
  addEventListener('drop', e => e.preventDefault());

  // ───────────────────────────── Start ─────────────────────────────

  (async () => {
    try {
      START = await (await fetch('/api/start', { headers: KOPF })).json();
    } catch (e) { /* Abfrage unten meldet den Ausfall */ }
    await abfragen();
    if (Z && Z.einst.layout) {
      for (const k of Object.keys(layout)) if (typeof Z.einst.layout[k] === 'number') layout[k] = Z.einst.layout[k];
      setzeLayout();
    }
    zeichneListe('fern');
    zeichneSchlange();
    $('#s-host').focus();
  })();
})();
