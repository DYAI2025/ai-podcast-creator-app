/* Podcast-Terminal: Oberfläche ohne Build-Schritt. Zustand in S, jede Ansicht zeichnet sich aus S neu. */
(() => {
'use strict';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const S = {
  view: 'kontext',
  contexts: [], selected: new Set(),
  formats: [], status: null, settings: null, podcasts: [],
  gen: { topic: '', format: 'ausfuehrlich', minutes: 5, backend: null },
  job: null, jobTimer: null, resultId: null,
  ep: null, tab: 'skript',
  probe: {},
};

const HOSTS = { MARA: 'Mara', JONAS: 'Jonas' };
const STUFEN = [['kontext', 'Kontext lesen'], ['storyboard', 'Fakten und Storyboard'], ['pruefung', 'Belege prüfen'], ['skript', 'Gespräch schreiben'], ['stimmen', 'Stimmen sprechen'], ['schnitt', 'Schneiden und kodieren']];
const STIMMEN = {
  MARA: [['serena', 'Serena, warm und sanft'], ['vivian', 'Vivian, hell und etwas kantig'], ['sohee', 'Sohee, warm und gefühlvoll'], ['ono_anna', 'Ono Anna, leicht und verspielt']],
  JONAS: [['aiden', 'Aiden, sonnig mit klarer Mitte'], ['ryan', 'Ryan, dynamisch und rhythmisch'], ['uncle_fu', 'Uncle Fu, tief und erfahren'], ['eric', 'Eric, lebhaft und leicht rau'], ['dylan', 'Dylan, jung und direkt']],
};
const ARTEN = { pdf: 'PDF', txt: 'TXT', md: 'MD', youtube: 'YOUTUBE' };

// ---------- Helfer ----------
async function api(path, opts = {}) {
  const o = { headers: {}, ...opts };
  if (o.json !== undefined) {
    o.method = o.method || 'POST';
    o.headers['Content-Type'] = 'application/json';
    o.body = JSON.stringify(o.json);
  }
  let r;
  try { r = await fetch(path, o); } catch { throw new Error('Die App antwortet nicht. Läuft das Startfenster noch?'); }
  let data = null;
  try { data = await r.json(); } catch { /* leer */ }
  if (!r.ok) {
    const d = data && data.detail;
    throw new Error(typeof d === 'string' ? d : `Anfrage fehlgeschlagen (${r.status}).`);
  }
  return data;
}

const dauer = (s) => { s = Math.max(0, Math.round(s || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
const zahl = (n) => Number(n || 0).toLocaleString('de-DE');
const wann = (iso) => { const d = new Date(iso); return isNaN(d) ? '' : d.toLocaleString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }); };
const etwa = (s) => (s < 90 ? 'etwa eine Minute' : `etwa ${Math.round(s / 60)} Minuten`);

let meldungTimer;
function sag(text, fehler = false) {
  const m = $('#meldung');
  m.textContent = text;
  m.classList.toggle('meldung--fehler', fehler);
  m.hidden = false;
  clearTimeout(meldungTimer);
  meldungTimer = setTimeout(() => { m.hidden = true; }, fehler ? 9000 : 4500);
}
const fehler = (e) => sag(e.message || String(e), true);

function frage(titel, text, knoepfe) {
  return new Promise((resolve) => {
    const d = $('#dialog');
    $('#dialog-titel').textContent = titel;
    $('#dialog-text').textContent = text;
    const box = $('#dialog-knoepfe');
    box.innerHTML = '';
    const zu = (wert) => { d.hidden = true; document.removeEventListener('keydown', esc_); resolve(wert); };
    const esc_ = (e) => { if (e.key === 'Escape') zu(null); };
    knoepfe.forEach((k) => {
      const b = document.createElement('button');
      b.className = 'knopf' + (k.haupt ? ' knopf--haupt' : '');
      b.textContent = k.label;
      b.onclick = () => zu(k.wert);
      box.appendChild(b);
    });
    d.hidden = false;
    document.addEventListener('keydown', esc_);
    box.lastChild.focus();
  });
}

// ---------- Daten laden ----------
async function ladeStatus() { try { S.status = await api('/api/status'); } catch { S.status = null; } zeichneLampen(); }
async function ladeKontexte() { S.contexts = await api('/api/contexts'); const ids = new Set(S.contexts.map((c) => c.id)); S.selected.forEach((id) => { if (!ids.has(id)) S.selected.delete(id); }); }
async function ladePodcasts() { S.podcasts = await api('/api/podcasts'); }

// ---------- Rahmen: Tasten, Lampen, Uhr ----------
function zeige(view) {
  S.view = view;
  $$('.taste').forEach((t) => { if (t.dataset.view === view) t.setAttribute('aria-current', 'page'); else t.removeAttribute('aria-current'); });
  zeichne();
  $('#view').scrollTop = 0;
  if (view === 'system' || view === 'generator') ladeStatus();
}

function zeichneLampen() {
  const st = S.status;
  const lampe = (an, text, fehlt = false) => `<span class="lampe ${an ? 'lampe--an' : fehlt ? 'lampe--fehlt' : ''}"><i></i>${esc(text)}</span>`;
  if (!st) { $('#lampen').innerHTML = lampe(false, 'Keine Verbindung zur App', true); return; }
  const ki = st.llm.api_key_found ? lampe(true, 'KI: Schlüssel im Schlüsselbund gefunden')
    : st.llm.cli_found ? lampe(true, 'KI: Claude-Abo verfügbar, kein API-Schlüssel') : lampe(false, 'KI: kein Zugang gefunden', true);
  const tts = st.tts.engine === 'mock' ? lampe(false, 'Stimmen: Testtöne, simuliert', true)
    : st.tts.model_cached ? lampe(true, st.tts.loaded ? 'Stimmen: Qwen3-TTS geladen' : 'Stimmen: Qwen3-TTS vorhanden') : lampe(false, 'Stimmen: Modell fehlt im lokalen Cache', true);
  const ff = st.ffmpeg ? lampe(true, 'Schnitt: ffmpeg bereit') : lampe(false, 'Schnitt: ffmpeg fehlt', true);
  $('#lampen').innerHTML = `${ki}${tts}${ff}<span class="lampen__ende">${zahl(st.disk_free_gb)} GB frei, Version ${esc(st.version)}</span>`;
}

function zeichneTasten() {
  const laeuft = S.job && ['wartet', 'laeuft'].includes(S.job.status) && S.job.kind !== 'stimmprobe';
  const t = $('.taste[data-view="generator"]');
  let m = $('.taste__lauf', t);
  if (laeuft && !m) { m = document.createElement('span'); m.className = 'taste__lauf'; m.textContent = '▶'; m.title = 'Auftrag läuft'; t.appendChild(m); }
  if (!laeuft && m) m.remove();
}

// ---------- Ansicht: Kontext ----------
function vKontext() {
  const zeilen = S.contexts.map((c) => `
    <li class="${S.selected.has(c.id) ? 'ist-gewaehlt' : ''}">
      <label><input type="checkbox" class="kreuz" data-wahl="${c.id}" ${S.selected.has(c.id) ? 'checked' : ''}><span class="liste__titel">${esc(c.title)}</span></label>
      <div class="liste__daten"><span class="marke">${ARTEN[c.kind] || esc(c.kind)}</span>${zahl(c.words)} Wörter, geladen ${wann(c.added_at)}</div>
      <div class="liste__knoepfe">
        <button class="knopf knopf--klein knopf--still" data-act="ansehen" data-id="${c.id}">Ansehen</button>
        <button class="knopf knopf--klein knopf--still" data-act="kontext-loeschen" data-id="${c.id}">Löschen</button>
      </div>
    </li>`).join('');
  const n = S.selected.size;
  return `
    <div class="kopf"><h2>Kontext laden</h2>
      <p>Woraus soll die Sendung entstehen? Lade Textdateien, PDFs oder das Transkript eines YouTube-Videos. Alles bleibt in deinem Ordner auf diesem Rechner.</p></div>
    <div class="abwurf" id="abwurf" role="button" tabindex="0" data-act="dateien">
      <strong>Dateien hier ablegen</strong>oder klicken und auswählen. Gelesen werden txt, md und pdf.
    </div>
    <div class="zweispaltig">
      <form data-form="youtube">
        <label class="feld"><span>YouTube-Link (es wird das Transkript geladen)</span>
          <input type="url" id="yt-url" placeholder="https://www.youtube.com/watch?v=…" required></label>
        <button class="knopf" type="submit">Transkript laden</button>
      </form>
      <form data-form="text">
        <label class="feld"><span>Oder Text einfügen</span><textarea id="text-inhalt" placeholder="Notizen, Artikel, Rohmaterial …" required></textarea></label>
        <div class="reihe"><input type="text" id="text-titel" placeholder="Titel für diesen Text" style="flex:1; min-width:180px">
          <button class="knopf" type="submit">Als Kontext speichern</button></div>
      </form>
    </div>
    <h3>Geladene Kontexte</h3>
    ${S.contexts.length ? `<ul class="liste">${zeilen}</ul>` : '<div class="leer">Noch nichts geladen. Zieh eine Datei auf dieses Fenster oder füge oben einen Link ein.</div>'}
    <div class="reihe" style="margin-top:16px">
      <button class="knopf knopf--haupt" data-act="zum-generator">${n ? `Mit ${n} ${n === 1 ? 'Kontext' : 'Kontexten'} zum Generator` : 'Weiter zum Generator'}</button>
      <span class="leise">${n ? 'Angekreuzte Kontexte gehen in die Sendung.' : 'Kreuze an, was in die Sendung soll.'}</span>
    </div>`;
}

async function ladeDateien(files) {
  if (!files || !files.length) return;
  const fd = new FormData();
  [...files].forEach((f) => fd.append('files', f));
  sag(`${files.length} ${files.length === 1 ? 'Datei wird' : 'Dateien werden'} gelesen …`);
  try {
    const r = await api('/api/contexts/files', { method: 'POST', body: fd });
    r.added.forEach((c) => S.selected.add(c.id));
    await ladeKontexte();
    if (S.view === 'kontext') zeichne();
    if (r.errors.length) sag(r.errors.join(' '), true);
    else sag(`${r.added.length} ${r.added.length === 1 ? 'Kontext' : 'Kontexte'} geladen und angekreuzt.`);
  } catch (e) { fehler(e); }
}

// ---------- Ansicht: Generator ----------
function schaetzung() {
  const rtf = (S.status && S.status.tts_rtf) || 4.7;
  if (S.status && S.status.tts.engine === 'mock') return 'Testtöne sind sofort fertig. Die Stimmen sind dann simuliert.';
  const min = Math.round(S.gen.minutes * rtf + 2);
  return `Rechenzeit für die Stimmen: etwa ${min} Minuten. Dieser Rechner braucht zuletzt das ${String(rtf).replace('.', ',')}-Fache der Audiodauer. Der Auftrag läuft im Hintergrund weiter.`;
}

function vGenerator() {
  const gewaehlt = S.contexts.filter((c) => S.selected.has(c.id));
  const backend = S.gen.backend || (S.settings && S.settings.llm_backend) || 'api';
  const laeuft = S.job && ['wartet', 'laeuft'].includes(S.job.status);
  return `
    <div class="kopf"><h2>Podcast generieren</h2>
      <p>Claude baut aus deinen Kontexten eine Faktenbasis, ein Storyboard und ein Gespräch für Mara und Jonas. Danach spricht Qwen3-TTS jede Zeile auf diesem Rechner.</p></div>
    <h3>Kontext</h3>
    ${gewaehlt.length
      ? `<ul class="liste">${gewaehlt.map((c) => `<li><span class="liste__titel">${esc(c.title)}</span><div class="liste__daten"><span class="marke">${ARTEN[c.kind] || esc(c.kind)}</span>${zahl(c.words)} Wörter</div></li>`).join('')}</ul>`
      : '<div class="leer">Kein Kontext gewählt. Ohne Kontext entsteht die Sendung aus dem Wissen des Modells und wird als unbelegt markiert.</div>'}
    <div class="reihe" style="margin:10px 0 4px"><button class="knopf knopf--klein knopf--still" data-view="kontext">Kontexte wählen</button></div>

    <h3>Auftrag</h3>
    <label class="feld"><span>Thema und Fokus ${gewaehlt.length ? '(freiwillig)' : '(nötig, weil kein Kontext gewählt ist)'}</span>
      <input type="text" id="gen-topic" value="${esc(S.gen.topic)}" placeholder="Worum soll es gehen? Leer lassen, dann sucht die Redaktion den spannendsten Zugang."></label>
    <fieldset><legend>Format</legend><div class="wahl">
      ${S.formats.map((f) => `<label><input type="radio" class="kreuz" name="format" value="${f.id}" ${S.gen.format === f.id ? 'checked' : ''}><span><b>${esc(f.label)}</b></span><small>${esc(f.kurz)}</small></label>`).join('')}
    </div></fieldset>
    <fieldset><legend>Zieldauer</legend><div class="dauer">
      ${[2, 5, 10, 15, 20].map((m) => `<label><input type="radio" class="kreuz" name="minutes" value="${m}" ${S.gen.minutes === m ? 'checked' : ''}><span>${m} Minuten</span></label>`).join('')}
    </div><p class="leise klein" id="schaetzung">${esc(schaetzung())}</p></fieldset>
    <fieldset><legend>KI-Zugang für das Skript (Claude Opus 5.5, Effort medium)</legend><div class="dauer">
      <label><input type="radio" class="kreuz" name="backend" value="api" ${backend === 'api' ? 'checked' : ''}><span>Anthropic-API mit dem Schlüssel aus dem Schlüsselbund</span></label>
      <label><input type="radio" class="kreuz" name="backend" value="cli" ${backend === 'cli' ? 'checked' : ''}><span>Claude-Abo über die claude-CLI</span></label>
    </div></fieldset>
    <div class="reihe"><button class="knopf knopf--haupt" data-act="generieren" ${laeuft ? 'disabled' : ''}>Podcast generieren</button>
      ${laeuft ? '<span class="leise">Es läuft schon ein Auftrag.</span>' : ''}</div>
    <div id="lauf">${vLauf()}</div>`;
}

function vLauf() {
  const j = S.job;
  if (!j || j.kind === 'stimmprobe') return S.resultId ? vErgebnis() : '';
  const aktiv = ['wartet', 'laeuft'].includes(j.status);
  const idx = STUFEN.findIndex(([k]) => k === j.stage);
  const stufen = (j.kind === 'generieren' ? STUFEN : STUFEN.slice(4)).map(([k, label]) => {
    const i = STUFEN.findIndex(([x]) => x === k);
    const cls = j.status === 'fertig' || i < idx ? 'ist-fertig' : i === idx && aktiv ? 'ist-aktiv' : '';
    return `<li class="${cls}">${label}</li>`;
  }).join('');
  const kopf = { wartet: 'Auftrag wartet', laeuft: `Auftrag läuft: ${j.stage_label || 'Start'}`, fertig: 'Auftrag fertig', fehler: 'Auftrag fehlgeschlagen', abgebrochen: 'Auftrag abgebrochen' }[j.status];
  const pct = Math.round(j.progress * 100);
  const rest = j.eta_s != null && aktiv ? `, noch ${etwa(j.eta_s)}` : '';
  const log = j.log.map((l) => `<time>${esc(l.t)}</time>${esc(l.msg)}`).join('\n');
  return `
    <div class="lauf">
      <h3>${esc(kopf)}</h3>
      <ol class="stufen">${stufen}</ol>
      <div class="balken" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><i style="width:${pct}%"></i></div>
      <div class="reihe klein"><span class="leise">${pct} Prozent, läuft seit ${dauer(j.elapsed_s)}${rest}</span>
        ${aktiv ? '<button class="knopf knopf--klein knopf--still" data-act="abbrechen">Abbrechen</button>' : ''}</div>
      ${j.status === 'fehler' ? `<p style="margin-top:10px"><b>Was passiert ist:</b> ${esc(j.error)}</p>` : ''}
      <div class="protokoll" id="protokoll">${log}</div>
    </div>
    ${!aktiv && S.resultId ? vErgebnis() : ''}`;
}

function vErgebnis() {
  const p = S.podcasts.find((x) => x.id === S.resultId);
  if (!p) return '';
  const belege = p.mit_kontext ? `Belege: ${p.fakten_belegt} von ${p.fakten_gesamt} Fakten wörtlich im Kontext gefunden.` : 'Ohne Kontext entstanden, Aussagen sind nicht belegt.';
  const fertig = p.hat_audio;
  return `
    <div class="lauf">
      <h3>${fertig ? 'Sendung fertig' : 'Skript fertig, Audio fehlt noch'}</h3>
      <p>${fertig ? `Dauer ${dauer(p.dauer_s)} Minuten. ` : ''}${esc(belege)} ${p.simuliert ? '<span class="marke marke--voll">SIMULIERTE STIMMEN</span>' : ''}</p>
      ${p.status === 'entwurf' ? `<label class="feld"><span>Titel fürs Archiv</span><input type="text" id="ergebnis-titel" value="${esc(p.titel)}"></label>` : `<p><b>${esc(p.titel)}</b> liegt im Archiv.</p>`}
      <div class="reihe">
        ${p.status === 'entwurf' ? `<button class="knopf knopf--haupt" data-act="speichern" data-id="${p.id}">Im Archiv speichern</button>` : ''}
        <button class="knopf" data-act="laden" data-id="${p.id}">${fertig ? 'Im Player anhören' : 'Skript ansehen'}</button>
        ${fertig ? '' : `<button class="knopf" data-act="vertonen" data-id="${p.id}">Jetzt vertonen</button>`}
        ${p.status === 'entwurf' ? `<button class="knopf knopf--still" data-act="podcast-loeschen" data-id="${p.id}">Verwerfen</button>` : ''}
      </div>
    </div>`;
}

function aktualisiereLauf() {
  zeichneTasten();
  const box = $('#lauf');
  if (S.view !== 'generator' || !box) return;
  const titel = $('#ergebnis-titel');
  if (titel && document.activeElement === titel) return; // nicht unter den Fingern neu zeichnen
  const alt = $('#protokoll');
  const unten = !alt || alt.scrollTop + alt.clientHeight >= alt.scrollHeight - 30;
  box.innerHTML = vLauf();
  const neu = $('#protokoll');
  if (neu && unten) neu.scrollTop = neu.scrollHeight;
}

function beobachte(job) {
  S.job = job;
  clearInterval(S.jobTimer);
  zeichneTasten();
  S.jobTimer = setInterval(async () => {
    try { S.job = await api(`/api/jobs/${job.id}`); } catch { return; }
    if (!['wartet', 'laeuft'].includes(S.job.status)) {
      clearInterval(S.jobTimer);
      await auftragZuEnde(S.job);
    }
    if (S.job.kind === 'stimmprobe') zeichneProbe(); else aktualisiereLauf();
  }, 1500);
}

async function auftragZuEnde(j) {
  ladeStatus();
  if (j.kind === 'stimmprobe') {
    if (j.status === 'fertig') {
      S.probe[j.params.host] = j.result.sample;
      const a = $('#probe');
      a.src = `/api/voices/sample/${j.result.sample}`;
      a.play().catch(() => {});
    } else if (j.status === 'fehler') sag(j.error, true);
    return;
  }
  await ladePodcasts();
  if (j.result && j.result.episode_id) S.resultId = j.result.episode_id;
  if (j.status === 'fertig') {
    const p = S.podcasts.find((x) => x.id === S.resultId);
    sag(`Sendung fertig: ${p ? p.titel : ''}`);
    if (S.ep && S.ep.id === S.resultId) await ladeEpisode(S.resultId, false);
  } else if (j.status === 'fehler') sag(j.error, true);
  if (S.view === 'archiv' || S.view === 'player') zeichne();
}

// ---------- Ansicht: Archiv ----------
function vArchiv() {
  const zeile = (p) => `
    <li>
      <span class="liste__titel" data-act="laden" data-id="${p.id}">${esc(p.titel)}</span>
      <div class="liste__daten">
        ${p.status === 'entwurf' ? '<span class="marke marke--voll">ENTWURF</span>' : ''}${p.simuliert ? '<span class="marke">SIMULIERT</span>' : ''}
        ${p.hat_audio ? `Dauer ${dauer(p.dauer_s)}` : 'noch ohne Audio'}, ${esc(p.format_label)}, ${wann(p.erstellt)}${p.thema ? `<br>Thema: ${esc(p.thema)}` : ''}
      </div>
      <div class="liste__knoepfe">
        <button class="knopf knopf--klein" data-act="laden" data-id="${p.id}">Laden</button>
        ${p.status === 'entwurf' ? `<button class="knopf knopf--klein" data-act="speichern" data-id="${p.id}">Speichern</button>` : ''}
        ${p.hat_audio ? `<button class="knopf knopf--klein knopf--still" data-act="finder" data-id="${p.id}">Im Finder zeigen</button>` : `<button class="knopf knopf--klein" data-act="vertonen" data-id="${p.id}">Vertonen</button>`}
        <button class="knopf knopf--klein knopf--still" data-act="podcast-loeschen" data-id="${p.id}">Löschen</button>
      </div>
    </li>`;
  const fest = S.podcasts.filter((p) => p.status === 'gespeichert');
  const entw = S.podcasts.filter((p) => p.status !== 'gespeichert');
  return `
    <div class="kopf"><h2>Archiv</h2><p>Alle gespeicherten Sendungen mit Thema und Dauer. Laden bringt eine Sendung in den Player.</p></div>
    ${fest.length ? `<ul class="liste">${fest.map(zeile).join('')}</ul>`
      : `<div class="leer">Noch keine Sendung gespeichert. Im Generator entsteht die erste.</div><div class="reihe" style="margin-top:14px"><button class="knopf" data-view="generator">Zum Generator</button></div>`}
    ${entw.length ? `<h3>Entwürfe, noch nicht gespeichert</h3><ul class="liste">${entw.map(zeile).join('')}</ul>` : ''}`;
}

// ---------- Ansicht: Player ----------
const SEG = { 0: 'abcdef', 1: 'bc', 2: 'abdeg', 3: 'abcdg', 4: 'bcfg', 5: 'acdfg', 6: 'acdefg', 7: 'abc', 8: 'abcdefg', 9: 'abcdfg' };
const FORM = { a: '10,4 50,4 43,12 17,12', b: '54,7 46,15 46,45 51,50 54,47', c: '54,97 46,89 46,59 51,54 54,57', d: '10,100 50,100 43,92 17,92', e: '6,97 14,89 14,59 9,54 6,57', f: '6,7 14,15 14,45 9,50 6,47', g: '13,52 18,47.5 42,47.5 47,52 42,56.5 18,56.5' };
const ziffer = (n) => `<svg viewBox="0 0 60 104" aria-hidden="true">${Object.entries(FORM).map(([k, pts]) => `<polygon class="${SEG[n].includes(k) ? 'an' : 'aus'}" points="${pts}"/>`).join('')}</svg>`;
function zaehlerHTML(sek) {
  sek = Math.max(0, Math.ceil(sek));
  const m = String(Math.min(99, Math.floor(sek / 60))).padStart(2, '0');
  const s = String(sek % 60).padStart(2, '0');
  return `${ziffer(+m[0])}${ziffer(+m[1])}<span class="zaehler__punkte"><i></i><i></i></span>${ziffer(+s[0])}${ziffer(+s[1])}`;
}

const audio = () => $('#audio');
const epDauer = () => (S.ep && S.ep.audio && S.ep.audio.dauer_s) || audio().duration || 0;

function vPlayer() {
  const ep = S.ep;
  if (!ep) return `<div class="kopf"><h2>Player</h2><p>Keine Sendung geladen.</p></div><div class="leer">Wähle im Archiv eine Sendung und drück auf Laden.</div><div class="reihe" style="margin-top:14px"><button class="knopf" data-view="archiv">Zum Archiv</button></div>`;
  const hat = !!(ep.audio && ep.audio.datei);
  const p = ep.pruefung || {};
  const tabs = [['skript', 'Skript'], ['storyboard', 'Storyboard'], ['belege', `Belege ${p.mit_kontext ? `${p.fakten_belegt}/${p.fakten_gesamt}` : ''}`], ['quellen', 'Quellen']];
  return `
    <div class="kopf"><h2>${esc(ep.titel)}</h2>
      <p>${ep.status === 'entwurf' ? '<span class="marke marke--voll">ENTWURF</span>' : ''}${ep.audio && ep.audio.simuliert ? '<span class="marke marke--voll">SIMULIERTE STIMMEN</span>' : ''}${esc(ep.beschreibung || ep.kernfrage || '')}</p>
      <p class="klein">${esc(ep.format_label)}, erstellt ${wann(ep.erstellt)}${p.mit_kontext === false ? ', ohne Quellenmaterial' : ''}</p></div>
    ${hat ? '' : `<div class="lauf"><p>Zu dieser Sendung gibt es noch keine Audiodatei.</p><button class="knopf" data-act="vertonen" data-id="${ep.id}">Jetzt vertonen</button></div>`}
    <div class="deck">
      <div><div class="zaehler" id="zaehler" role="timer" aria-label="Restzeit">${zaehlerHTML(epDauer())}</div>
        <div class="zaehler__text" id="zaehler-text">Restzeit, Gesamtdauer ${dauer(epDauer())}</div></div>
      <div><div class="spulen" id="spulen" aria-hidden="true"><div class="spule"></div><div class="spule"></div></div>
        <div class="transport">
          <button class="knopf" id="b-start" data-act="start" ${hat ? '' : 'disabled'}>START</button>
          <button class="knopf" id="b-pause" data-act="pause" ${hat ? '' : 'disabled'}>PAUSE</button>
          <button class="knopf" id="b-stop" data-act="stop" ${hat ? '' : 'disabled'}>STOP</button>
        </div></div>
    </div>
    <div class="spur" id="spur" data-act="springen" title="Klicken zum Springen"><i id="spur-stand"></i></div>
    <div class="laufband" id="laufband" aria-live="off"></div>
    <div class="reihe">
      ${ep.status === 'entwurf' ? `<button class="knopf" data-act="speichern" data-id="${ep.id}">Im Archiv speichern</button>` : ''}
      ${hat ? `<button class="knopf knopf--still" data-act="finder" data-id="${ep.id}">Audiodatei im Finder zeigen</button>` : ''}
      ${hat ? `<button class="knopf knopf--still" data-act="vertonen" data-id="${ep.id}">Neu vertonen</button>` : ''}
    </div>
    <div class="reiter" role="tablist">${tabs.map(([k, l]) => `<button role="tab" aria-selected="${S.tab === k}" data-tab="${k}">${esc(l)}</button>`).join('')}</div>
    <div id="reiter-inhalt">${vReiter()}</div>`;
}

function vReiter() {
  const ep = S.ep;
  if (S.tab === 'storyboard') {
    const pos = ep.positionen ? `<p><b>Rollen in dieser Folge.</b> Mara: ${esc(ep.positionen.MARA)} Jonas: ${esc(ep.positionen.JONAS)}</p>` : '';
    return `${ep.kernfrage ? `<p style="margin-top:12px"><b>Kernfrage:</b> ${esc(ep.kernfrage)}</p>` : ''}${pos}<ol class="beats">${(ep.beats || []).map((b) => {
      const n = Math.max(1, Math.min(5, +b.spannung || 1));
      return `<li><span class="pegel" title="Spannung ${n} von 5">${'█'.repeat(n)}<i>${'█'.repeat(5 - n)}</i></span><span><b>${esc(b.titel)}</b><br><span class="leise">${esc(b.ziel || '')}${b.kniff ? ` Kniff: ${esc(b.kniff)}` : ''}</span></span></li>`;
    }).join('')}</ol>`;
  }
  if (S.tab === 'belege') {
    const text = { belegt: 'belegt', modell: 'Modellwissen, nicht belegt', nicht_gefunden: 'gestrichen: Zitat steht nicht im Kontext', zu_kurz: 'gestrichen: Zitat zu kurz' };
    const kopf = (ep.pruefung || {}).mit_kontext === false
      ? '<p style="margin-top:12px">Diese Sendung entstand ohne Quellenmaterial. Die Aussagen stammen aus dem Wissen des Modells und wurden nicht geprüft.</p>'
      : '<p style="margin-top:12px">Jede Aussage trägt ein Zitat. Die App hat geprüft, ob es Wort für Wort im Kontext steht. Gestrichene Aussagen kommen im Gespräch nicht vor.</p>';
    return `${kopf}<ul class="fakten">${(ep.fakten || []).map((f) => `<li class="${['belegt', 'modell'].includes(f.beleg) ? '' : 'ist-gestrichen'}"><span class="marke ${f.beleg === 'belegt' ? 'marke--voll' : ''}">${esc(f.id)} ${esc(text[f.beleg] || f.beleg)}</span><span>${esc(f.aussage)}</span>${f.zitat ? `<q>${esc(f.zitat)}</q>` : ''}</li>`).join('')}</ul>
      ${(ep.offene_punkte || []).length ? `<h3>Offene Punkte</h3><ul>${ep.offene_punkte.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}`;
  }
  if (S.tab === 'quellen') {
    const l = ep.llm || {};
    return `<ul class="fakten">${(ep.kontext || []).map((c, i) => `<li><span class="marke">K${i + 1} ${ARTEN[c.kind] || esc(c.kind)}</span>${esc(c.title)}<q>${esc(c.origin || '')}</q></li>`).join('') || '<li>Kein Kontext.</li>'}</ul>
      <p class="leise klein" style="margin-top:14px">Skript: ${esc(l.model || '')} über ${l.backend === 'cli' ? 'Claude-Abo' : 'Anthropic-API'}, Effort ${esc(l.effort || '')}${l.cost_usd ? `, rund ${String(l.cost_usd.toFixed(2)).replace('.', ',')} US-Dollar` : ''}.
      ${ep.audio ? `Stimmen: ${ep.audio.simuliert ? 'Testtöne (simuliert)' : 'Qwen3-TTS lokal'}, Mara ${esc(ep.audio.sprecher.MARA)}, Jonas ${esc(ep.audio.sprecher.JONAS)}, Rechenzeit ${dauer(ep.audio.rechenzeit_s)}.` : ''}<br>Ordner: ${esc(ep.ordner || '')}</p>`;
  }
  return `<ol class="skript" id="skript">${(ep.turns || []).map((t, i) => `<li data-act="zeile" data-i="${i}"><b>${HOSTS[t.sprecher]}</b><span>${esc(t.text)}${(t.fakten || []).map((f) => `<sup>${esc(f)}</sup>`).join('')}</span></li>`).join('')}</ol>`;
}

let letzteZeile = -2;
function takt() {
  if (S.view !== 'player' || !S.ep) return;
  const a = audio();
  const ges = epDauer();
  const t = a.currentTime || 0;
  const spielt = !a.paused && !a.ended;
  const z = $('#zaehler');
  if (!z) return;
  z.innerHTML = zaehlerHTML(ges - t);
  z.classList.toggle('laeuft', spielt);
  $('#spulen').classList.toggle('laeuft', spielt);
  $('#spur-stand').style.width = ges ? `${Math.min(100, (t / ges) * 100)}%` : '0';
  const st = $('#b-start'), pa = $('#b-pause'), sp = $('#b-stop');
  st.setAttribute('aria-pressed', spielt); pa.setAttribute('aria-pressed', a.paused && t > 0 && !a.ended);
  sp.setAttribute('aria-pressed', false);
  $('#zaehler-text').textContent = spielt ? `läuft, Gesamtdauer ${dauer(ges)}` : t > 0 && !a.ended ? `pausiert bei ${dauer(t)}` : `Restzeit, Gesamtdauer ${dauer(ges)}`;

  const turns = S.ep.turns || [];
  let i = -1;
  if (t > 0 || spielt) for (let k = 0; k < turns.length; k++) { if (turns[k].start_s != null && turns[k].start_s <= t + 0.05) i = k; else if (turns[k].start_s > t) break; }
  if (i !== letzteZeile) {
    letzteZeile = i;
    const lb = $('#laufband');
    if (i < 0) lb.innerHTML = '<span class="leise">START drücken. Hier läuft dann mit, wer gerade spricht.</span>';
    else {
      const n = turns[i + 1];
      lb.innerHTML = `<b>${HOSTS[turns[i].sprecher]}:</b> ${esc(turns[i].text)}${n ? `<span class="leise klein">Gleich ${HOSTS[n.sprecher]}: ${esc(n.text.slice(0, 90))}${n.text.length > 90 ? ' …' : ''}</span>` : ''}`;
    }
    $$('#skript li').forEach((li, k) => li.classList.toggle('ist-jetzt', k === i));
  }
}

async function ladeEpisode(id, wechseln = true) {
  try {
    const ep = await api(`/api/podcasts/${id}`);
    const a = audio();
    a.pause();
    S.ep = ep;
    letzteZeile = -2;
    if (ep.audio && ep.audio.datei) { a.src = `/api/podcasts/${id}/audio?v=${encodeURIComponent(ep.audio.datei)}-${ep.audio.dauer_s}`; a.load(); } else a.removeAttribute('src');
    if (wechseln) zeige('player'); else if (S.view === 'player') zeichne();
  } catch (e) { fehler(e); }
}

// ---------- Ansicht: System ----------
function vSystem() {
  const st = S.status, se = S.settings;
  if (!st || !se) return '<div class="kopf"><h2>System</h2><p>Die App antwortet nicht.</p></div>';
  const host = (key) => `
    <div>
      <label class="feld"><span>${HOSTS[key]}</span>
        <select data-stimme="${key}">${STIMMEN[key].map(([v, l]) => `<option value="${v}" ${se.hosts[key].speaker === v ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>
      <div class="reihe"><button class="knopf knopf--klein" data-act="probe" data-id="${key}">Stimmprobe erzeugen</button>
        ${S.probe[key] ? `<button class="knopf knopf--klein knopf--still" data-act="probe-hoeren" data-id="${key}">Nochmal hören</button>` : ''}
        <span class="leise klein" data-probe="${key}"></span></div>
    </div>`;
  return `
    <div class="kopf"><h2>System</h2><p>Stimmen, KI-Zugang und Speicherort.</p></div>
    <h3>Stimmen</h3>
    <p class="leise">Die mitgelieferten Stimmen kommen aus dem Englischen, Chinesischen, Japanischen und Koreanischen und sprechen hier Deutsch. Welche gut klingt, entscheidet dein Ohr. Eine Stimmprobe braucht etwa zwei Minuten, weil das Modell erst geladen wird.</p>
    <div class="zweispaltig">${host('MARA')}${host('JONAS')}</div>

    <h3>KI-Zugang</h3>
    <fieldset><legend>Voreinstellung für neue Sendungen</legend><div class="dauer">
      <label><input type="radio" class="kreuz" name="sys-backend" value="api" ${se.llm_backend === 'api' ? 'checked' : ''}><span>Anthropic-API (${st.llm.api_key_found ? 'Schlüssel gefunden' : 'kein Schlüssel gefunden'})</span></label>
      <label><input type="radio" class="kreuz" name="sys-backend" value="cli" ${se.llm_backend === 'cli' ? 'checked' : ''}><span>Claude-Abo (${st.llm.cli_found ? 'claude-CLI gefunden' : 'claude-CLI fehlt'})</span></label>
    </div></fieldset>
    <form data-form="schluessel" class="reihe" style="align-items:flex-end">
      <label class="feld" style="flex:1; min-width:240px; margin:0"><span>Name des Schlüsselbund-Eintrags mit dem Anthropic-Schlüssel</span>
        <input type="text" id="sys-dienst" value="${esc(se.keychain_service)}"></label>
      <button class="knopf" type="submit">Übernehmen</button>
    </form>
    <p class="leise klein" style="margin-top:8px">Modell ${esc(se.llm_model)}, Effort ${esc(se.llm_effort)}. Der Schlüssel wird nur beim Schreiben eines Skripts gelesen und nirgends gespeichert.</p>

    <h3>Sprachausgabe</h3>
    <fieldset><div class="dauer">
      <label><input type="radio" class="kreuz" name="sys-tts" value="mlx_custom" ${se.tts_engine === 'mlx_custom' ? 'checked' : ''}><span>Qwen3-TTS auf diesem Rechner</span></label>
      <label><input type="radio" class="kreuz" name="sys-tts" value="mock" ${se.tts_engine === 'mock' ? 'checked' : ''}><span>Testtöne statt Stimmen (simuliert, zum Ausprobieren ohne Wartezeit)</span></label>
    </div></fieldset>
    <p class="leise klein">Zuletzt gemessen: Rechenzeit ${String(st.tts_rtf).replace('.', ',')}-fache Audiodauer, Sprechtempo ${st.words_per_minute} Wörter pro Minute. Beide Werte passt die App nach jeder Sendung an.</p>

    <h3>Speicherort</h3>
    <p>${esc(st.data_dir)}<br><span class="leise klein">Jede Sendung hat dort einen eigenen Ordner mit der MP3, dem Skript als Markdown und allen Daten. Frei sind ${zahl(st.disk_free_gb)} GB.</span></p>`;
}

function zeichneProbe() {
  const j = S.job;
  if (S.view !== 'system' || !j || j.kind !== 'stimmprobe') return;
  if (j.status === 'fertig') { zeichne(); return; }
  const el = $(`[data-probe="${j.params.host}"]`);
  if (el) el.textContent = ['wartet', 'laeuft'].includes(j.status) ? `läuft seit ${dauer(j.elapsed_s)} …` : j.status === 'fehler' ? 'fehlgeschlagen' : '';
}

async function stelleEin(aenderung, text) {
  try { S.settings = await api('/api/settings', { json: aenderung }); await ladeStatus(); if (text) sag(text); } catch (e) { fehler(e); }
}

// ---------- Zeichnen und Ereignisse ----------
function zeichne() {
  const v = { kontext: vKontext, generator: vGenerator, archiv: vArchiv, player: vPlayer, system: vSystem }[S.view];
  $('#view').innerHTML = v();
  if (S.view === 'player') { letzteZeile = -2; takt(); }
  if (S.view === 'generator') { const p = $('#protokoll'); if (p) p.scrollTop = p.scrollHeight; }
}

const AKTION = {
  dateien: () => $('#datei-wahl').click(),
  'zum-generator': () => zeige('generator'),
  ansehen: async (id) => {
    try { const c = await api(`/api/contexts/${id}`); await frage(c.title, `${c.origin}\n${zahl(c.words)} Wörter\n\n${c.preview}${c.chars > c.preview.length ? '\n\n[… gekürzte Vorschau]' : ''}`, [{ label: 'Schließen', wert: 1, haupt: true }]); } catch (e) { fehler(e); }
  },
  'kontext-loeschen': async (id) => {
    const c = S.contexts.find((x) => x.id === id);
    if (!(await frage('Kontext löschen?', `„${c ? c.title : ''}“ wird aus der App entfernt. Die Originaldatei bleibt, wo sie ist. Fertige Sendungen bleiben erhalten.`, [{ label: 'Behalten', wert: false }, { label: 'Löschen', wert: true, haupt: true }]))) return;
    try { await api(`/api/contexts/${id}`, { method: 'DELETE' }); await ladeKontexte(); zeichne(); } catch (e) { fehler(e); }
  },
  generieren: async () => {
    const backend = S.gen.backend || (S.settings && S.settings.llm_backend) || 'api';
    try {
      S.resultId = null;
      const job = await api('/api/generate', { json: { context_ids: [...S.selected], topic: S.gen.topic, format: S.gen.format, minutes: S.gen.minutes, llm_backend: backend } });
      beobachte(job);
      zeichne();
      $('#lauf').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (e) { fehler(e); }
  },
  abbrechen: async () => {
    if (!S.job) return;
    if (!(await frage('Auftrag abbrechen?', 'Schon gesprochene Zeilen bleiben erhalten. Ein fertiges Skript findest du als Entwurf im Archiv und kannst es später vertonen.', [{ label: 'Weiterlaufen lassen', wert: false }, { label: 'Abbrechen', wert: true, haupt: true }]))) return;
    try { await api(`/api/jobs/${S.job.id}/cancel`, { method: 'POST' }); } catch (e) { fehler(e); }
  },
  laden: (id) => ladeEpisode(id),
  speichern: async (id) => {
    const feld = $('#ergebnis-titel');
    try {
      const p = await api(`/api/podcasts/${id}/save`, { json: { title: feld ? feld.value : null } });
      await ladePodcasts();
      if (S.ep && S.ep.id === id) await ladeEpisode(id, false);
      zeichne();
      sag(`Gespeichert: ${p.titel}`);
    } catch (e) { fehler(e); }
  },
  vertonen: async (id) => {
    try { S.resultId = id; const job = await api(`/api/podcasts/${id}/render`, { method: 'POST' }); beobachte(job); zeige('generator'); } catch (e) { fehler(e); }
  },
  finder: async (id) => { try { const r = await api(`/api/podcasts/${id}/reveal`, { method: 'POST' }); sag(`Liegt hier: ${r.path}`); } catch (e) { fehler(e); } },
  'podcast-loeschen': async (id) => {
    const p = S.podcasts.find((x) => x.id === id);
    if (!(await frage('Sendung löschen?', `„${p ? p.titel : ''}“ wird mit MP3 und Skript endgültig vom Rechner gelöscht.`, [{ label: 'Behalten', wert: false }, { label: 'Endgültig löschen', wert: true, haupt: true }]))) return;
    try {
      await api(`/api/podcasts/${id}`, { method: 'DELETE' });
      if (S.ep && S.ep.id === id) { audio().pause(); audio().removeAttribute('src'); S.ep = null; }
      if (S.resultId === id) S.resultId = null;
      await ladePodcasts(); zeichne();
    } catch (e) { fehler(e); }
  },
  start: () => { const a = audio(); if (a.ended) a.currentTime = 0; a.play().catch(() => sag('Die Audiodatei lässt sich nicht abspielen.', true)); },
  pause: () => audio().pause(),
  stop: () => { const a = audio(); a.pause(); a.currentTime = 0; takt(); },
  springen: (_, e) => { const r = $('#spur').getBoundingClientRect(); const ges = epDauer(); if (ges) { audio().currentTime = Math.max(0, Math.min(ges - 0.2, ((e.clientX - r.left) / r.width) * ges)); takt(); } },
  zeile: (_, e, el) => { const t = S.ep.turns[+el.dataset.i]; if (t && t.start_s != null && S.ep.audio) { audio().currentTime = t.start_s; audio().play().catch(() => {}); } },
  probe: async (key) => {
    try { const job = await api('/api/voices/sample', { json: { host: key } }); beobachte(job); zeichneProbe(); } catch (e) { fehler(e); }
  },
  'probe-hoeren': (key) => { const a = $('#probe'); a.src = `/api/voices/sample/${S.probe[key]}`; a.play().catch(() => {}); },
};

document.addEventListener('click', (e) => {
  const nav = e.target.closest('[data-view]');
  if (nav) { zeige(nav.dataset.view); return; }
  const tab = e.target.closest('[data-tab]');
  if (tab) { S.tab = tab.dataset.tab; $$('.reiter button').forEach((b) => b.setAttribute('aria-selected', b.dataset.tab === S.tab)); $('#reiter-inhalt').innerHTML = vReiter(); letzteZeile = -2; takt(); return; }
  const el = e.target.closest('[data-act]');
  if (el && !el.disabled && AKTION[el.dataset.act]) AKTION[el.dataset.act](el.dataset.id, e, el);
});

document.addEventListener('change', (e) => {
  const t = e.target;
  if (t.dataset.wahl) { if (t.checked) S.selected.add(t.dataset.wahl); else S.selected.delete(t.dataset.wahl); zeichne(); }
  else if (t.name === 'format') S.gen.format = t.value;
  else if (t.name === 'minutes') { S.gen.minutes = +t.value; $('#schaetzung').textContent = schaetzung(); }
  else if (t.name === 'backend') S.gen.backend = t.value;
  else if (t.name === 'sys-backend') stelleEin({ llm_backend: t.value }, 'KI-Zugang umgestellt.');
  else if (t.name === 'sys-tts') stelleEin({ tts_engine: t.value }, t.value === 'mock' ? 'Ab jetzt Testtöne. Sendungen werden als simuliert markiert.' : 'Ab jetzt spricht Qwen3-TTS.');
  else if (t.dataset.stimme) stelleEin({ hosts: { [t.dataset.stimme]: { speaker: t.value } } }, `${HOSTS[t.dataset.stimme]} spricht ab der nächsten Sendung mit dieser Stimme.`);
  else if (t.id === 'datei-wahl') { ladeDateien(t.files); t.value = ''; }
});

document.addEventListener('input', (e) => { if (e.target.id === 'gen-topic') S.gen.topic = e.target.value; });

document.addEventListener('submit', async (e) => {
  const f = e.target.closest('[data-form]');
  if (!f) return;
  e.preventDefault();
  const knopf = $('button[type="submit"]', f);
  knopf.disabled = true;
  try {
    if (f.dataset.form === 'youtube') {
      sag('Transkript wird geladen …');
      const c = await api('/api/contexts/youtube', { json: { url: $('#yt-url').value } });
      S.selected.add(c.id); await ladeKontexte(); zeichne(); sag(`Transkript geladen: ${c.title}`);
    } else if (f.dataset.form === 'text') {
      const c = await api('/api/contexts/text', { json: { title: $('#text-titel').value, text: $('#text-inhalt').value } });
      S.selected.add(c.id); await ladeKontexte(); zeichne(); sag(`Gespeichert: ${c.title}`);
    } else if (f.dataset.form === 'schluessel') {
      await stelleEin({ keychain_service: $('#sys-dienst').value.trim() }, 'Eintrag übernommen.'); zeichne();
    }
  } catch (err) { fehler(err); }
  knopf.disabled = false;
});

document.addEventListener('keydown', (e) => {
  if (e.target.matches('input, textarea, select') || e.metaKey || e.ctrlKey || e.altKey || !$('#dialog').hidden) return;
  const view = { 1: 'kontext', 2: 'generator', 3: 'archiv', 4: 'player', 5: 'system' }[e.key];
  if (view) { zeige(view); return; }
  if (e.key === ' ' && S.view === 'player' && S.ep && S.ep.audio && !e.target.closest('button')) { e.preventDefault(); const a = audio(); if (a.paused) AKTION.start(); else a.pause(); }
  if ((e.key === 'Enter' || e.key === ' ') && e.target.id === 'abwurf') { e.preventDefault(); AKTION.dateien(); }
});

// Dateien irgendwo aufs Fenster ziehen
let zieh = 0;
const hatDateien = (e) => e.dataTransfer && [...e.dataTransfer.types].includes('Files');
document.addEventListener('dragenter', (e) => { if (!hatDateien(e)) return; e.preventDefault(); zieh++; if (S.view !== 'kontext') zeige('kontext'); const a = $('#abwurf'); if (a) a.classList.add('abwurf--aktiv'); });
document.addEventListener('dragover', (e) => { if (hatDateien(e)) e.preventDefault(); });
document.addEventListener('dragleave', (e) => { if (!hatDateien(e)) return; zieh = Math.max(0, zieh - 1); if (!zieh) { const a = $('#abwurf'); if (a) a.classList.remove('abwurf--aktiv'); } });
document.addEventListener('drop', (e) => { if (!hatDateien(e)) return; e.preventDefault(); zieh = 0; const a = $('#abwurf'); if (a) a.classList.remove('abwurf--aktiv'); ladeDateien(e.dataTransfer.files); });

['play', 'pause', 'ended', 'timeupdate', 'loadedmetadata', 'seeked'].forEach((ev) => audio().addEventListener(ev, takt));
(function schleife() { if (!audio().paused) takt(); requestAnimationFrame(schleife); })();

setInterval(() => { $('#uhr').textContent = new Date().toLocaleTimeString('de-DE'); }, 1000);

// ---------- Start ----------
async function hochfahren() {
  const boot = $('#boot'), text = $('#boot-text');
  const zeilen = ['SENDEPULT  WIRD  HOCHGEFAHREN', '', 'Röhre ................. warm', 'Bandlaufwerk .......... bereit', 'Archiv ................ gelesen', 'Zwei Stimmen .......... im Studio'];
  const ruhig = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let weg = false;
  const schluss = () => { if (weg) return; weg = true; boot.classList.add('ist-weg'); setTimeout(() => boot.remove(), 400); };
  boot.addEventListener('click', schluss);
  document.addEventListener('keydown', schluss, { once: true });

  const daten = Promise.all([ladeStatus(), ladeKontexte(), ladePodcasts(),
    api('/api/formats').then((f) => { S.formats = f; }), api('/api/settings').then((s) => { S.settings = s; }),
    api('/api/jobs/active').then((j) => { if (j) beobachte(j); })]).catch(fehler);

  if (!ruhig) for (const z of zeilen) { if (weg) break; text.textContent += z + '\n'; await new Promise((r) => setTimeout(r, 150)); }
  await daten;
  // Direktlink: …/#player=<id> öffnet eine Sendung, …/#archiv einen Bereich
  const ziel = decodeURIComponent(location.hash.slice(1));
  if (ziel.startsWith('player=')) await ladeEpisode(ziel.slice(7));
  else if (['kontext', 'generator', 'archiv', 'system'].includes(ziel)) zeige(ziel);
  else if (S.job && S.job.kind !== 'stimmprobe') zeige('generator');
  else zeige(S.contexts.length || !S.podcasts.length ? 'kontext' : 'archiv');
  setTimeout(schluss, ruhig ? 0 : 250);
}
hochfahren();
})();
