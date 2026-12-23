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
  gen: { topic: '', format: 'ausfuehrlich', minutes: 5, art: 'gespraech', wer: 'hosts', figuren: [], ziel: '' },
  chars: { daten: null, edit: null, besetzung: null }, // Charakter-Bibliothek, offener Bogen, Vorschau der Besetzung
  lesen: null, // Titel, Text und Stimmwahl fürs Vorlesen; die Stimmwahl startet mit der zuletzt benutzten
  job: null, jobTimer: null, resultId: null,
  ep: null, tab: 'skript', mehr: false,
  voices: null, probe: {}, pruef: {},
  // Stimmen-Werkstatt
  werk: { daten: null, analyse: null, klon: { name: '', wortlaut: '', geschlecht: '', einwilligung: false }, entwurf: { beschreibung: '', anzahl: 2, geschlecht: '' }, entwuerfe: [], variante: null },
};

const HOSTS = { MARA: 'Mara', JONAS: 'Jonas', LESER: 'Vorgelesen' };
const TEMPI = [[0.8, 'deutlich langsamer'], [0.85, 'langsamer'], [0.9, 'etwas langsamer'], [0.95, 'eine Spur langsamer'], [1, 'wie die Stimme selbst'], [1.05, 'eine Spur schneller'], [1.1, 'etwas schneller']];
const STUFEN = [['kontext', 'Kontext lesen'], ['storyboard', 'Fakten und Storyboard'], ['pruefung', 'Belege prüfen'], ['skript', 'Gespräch schreiben'], ['stimmen', 'Stimmen sprechen'], ['schnitt', 'Schneiden und kodieren']];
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
  try { r = await fetch(path, o); } catch { throw new Error('Die App antwortet nicht. Bitte neu starten.'); }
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
  if (view === 'stimmen') ladeWerk();
  if (view === 'generator') ladeBesetzung();
  if (view === 'charaktere') ladeCharaktere().then(() => { if (S.view === 'charaktere' && !S.chars.edit) zeichne(); }).catch(fehler);
}

function zeichneLampen() {
  const st = S.status;
  const lampe = (an, text) => `<span class="lampe ${an ? 'lampe--an' : 'lampe--fehlt'}"><i></i>${esc(text)}</span>`;
  if (!st) { $('#lampen').innerHTML = lampe(false, 'Keine Verbindung zur App'); return; }
  const fehlt = [];
  if (!st.llm.ready) fehlt.push('Zugang für das Skript fehlt (Einstellungen)');
  if (!st.tts.ready) fehlt.push(st.tts.engine === 'dashscope' ? 'Alibaba-Schlüssel für die Cloud-Stimmen fehlt' : 'Sprachmodell oder Vorlagenstimmen fehlen auf diesem Rechner');
  if (st.tts.engine === 'mock') fehlt.push('Testtöne statt Stimmen gewählt');
  if (!st.ffmpeg) fehlt.push('ffmpeg fehlt');
  if (st.disk_free_gb < 3) fehlt.push(`Nur noch ${zahl(st.disk_free_gb)} GB frei`);
  const stimmen = { dashscope: 'Qwen-Cloud', mlx_clone: 'Qwen3-TTS auf diesem Rechner', mlx_custom: 'Qwen3-TTS auf diesem Rechner (alte Stimmen)', mock: 'Testtöne' }[st.tts.engine];
  $('#lampen').innerHTML = fehlt.length ? fehlt.map((t) => lampe(false, t)).join('') : lampe(true, `Bereit. Skript: ${st.llm.name}, Stimmen: ${stimmen}`);
}

function zeichneTasten() {
  const laeuft = S.job && ['wartet', 'laeuft'].includes(S.job.status) && !nebenbei(S.job);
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
      <div class="liste__daten"><span class="marke">${ARTEN[c.kind] || esc(c.kind)}</span>${zahl(c.words)} Wörter</div>
      <div class="liste__knoepfe">
        <button class="knopf knopf--klein knopf--still" data-act="ansehen" data-id="${c.id}">Ansehen</button>
        <button class="knopf knopf--klein knopf--still" data-act="kontext-loeschen" data-id="${c.id}">Löschen</button>
      </div>
    </li>`).join('');
  const n = S.selected.size;
  return `
    <div class="kopf"><h2>Kontext laden</h2><p>Woraus soll die Sendung entstehen?</p></div>
    <div class="abwurf" id="abwurf" role="button" tabindex="0" data-act="dateien">
      <strong>Dateien hier ablegen</strong>oder klicken und auswählen: txt, md, pdf
    </div>
    <form data-form="youtube" class="reihe reihe--feld">
      <input type="url" id="yt-url" aria-label="YouTube-Link" placeholder="YouTube-Link einfügen, das Transkript wird geladen" required>
      <button class="knopf" type="submit">Transkript laden</button>
    </form>
    <details class="klappe"><summary>Text einfügen</summary>
      <form data-form="text">
        <label class="feld"><span>Text</span><textarea id="text-inhalt" placeholder="Notizen, Artikel, Rohmaterial …" required></textarea></label>
        <div class="reihe reihe--feld"><input type="text" id="text-titel" aria-label="Titel" placeholder="Titel für diesen Text">
          <button class="knopf" type="submit">Als Kontext speichern</button></div>
      </form>
    </details>
    ${S.contexts.length ? `<ul class="liste" style="margin-top:18px">${zeilen}</ul>` : '<div class="leer" style="margin-top:18px">Noch nichts geladen.</div>'}
    <div class="reihe" style="margin-top:16px">
      <button class="knopf knopf--haupt" data-act="zum-generator">${n ? `Mit ${n} ${n === 1 ? 'Kontext' : 'Kontexten'} weiter` : 'Weiter zum Generator'}</button>
    </div>`;
}

async function pruefeAufnahmen(files) {
  const liste = [...(files || [])];
  if (!liste.length) return;
  const fd = new FormData();
  liste.forEach((f) => fd.append('dateien', f));
  sag(liste.length === 1 ? 'Aufnahme wird gemessen …' : `${liste.length} Aufnahmen werden gemessen und zu einer Probe zusammengestellt …`);
  try {
    S.werk.analyse = await api('/api/stimmen/pruefen', { method: 'POST', body: fd });
    if (!S.werk.klon.name) S.werk.klon.name = liste.length === 1 ? liste[0].name.replace(/\.[^.]+$/, '').slice(0, 40) : 'Meine Stimme';
    sag(S.werk.analyse.probleme.length ? 'Die Aufnahmen passen so noch nicht.' : 'Probe fertig. Anhören, Haken setzen, klonen.', !!S.werk.analyse.probleme.length);
  } catch (e) { S.werk.analyse = null; fehler(e); }
  zeichne();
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
function minuten(engine) {
  const st = S.status;
  const rtf = engine === 'dashscope' ? st.rtf.cloud : st.rtf.lokal;
  return Math.max(1, Math.round(S.gen.minutes * rtf + 3));
}

function stimmenWahl() {
  const st = S.status;
  if (!st) return '';
  const e = st.tts.engine;
  return `
    <label><input type="radio" class="kreuz" name="gen-tts" value="dashscope" ${e === 'dashscope' ? 'checked' : ''}><span>Cloud, fertig in etwa ${minuten('dashscope')} Minuten</span></label>
    ${st.lokal.bereit ? `<label><input type="radio" class="kreuz" name="gen-tts" value="mlx_clone" ${e === 'mlx_clone' ? 'checked' : ''}><span>Lokal auf diesem Rechner, etwa ${minuten('mlx_clone')} Minuten</span></label>` : ''}
    ${e === 'mock' ? '<label><input type="radio" class="kreuz" name="gen-tts" value="mock" checked><span>Testtöne (in den Einstellungen gewählt)</span></label>' : ''}`;
}

function artWahl() {
  return `<fieldset><legend>Was soll entstehen?</legend><div class="dauer">
      <label><input type="radio" class="kreuz" name="gen-art" value="gespraech" ${S.gen.art === 'gespraech' ? 'checked' : ''}><span>Gespräch zu zweit</span></label>
      <label><input type="radio" class="kreuz" name="gen-art" value="vorlesen" ${S.gen.art === 'vorlesen' ? 'checked' : ''}><span>Eigenen Text vorlesen</span></label>
    </div></fieldset>`;
}

function vGenerator() {
  if (S.gen.art === 'vorlesen') return vLesen();
  const gewaehlt = S.contexts.filter((c) => S.selected.has(c.id));
  const laeuft = S.job && ['wartet', 'laeuft'].includes(S.job.status);
  return `
    <div class="kopf"><h2>Podcast generieren</h2>
      <p>${gewaehlt.length ? `Aus: ${gewaehlt.map((c) => esc(c.title)).join(', ')}` : 'Kein Kontext gewählt. Die Sendung entsteht dann aus dem Wissen des Modells und gilt als unbelegt.'}
        <button class="knopf knopf--klein knopf--still" data-view="kontext" style="margin-left:8px">ändern</button></p></div>
    ${artWahl()}
    ${werWahl()}
    <label class="feld"><span>Thema und Fokus ${gewaehlt.length ? '(freiwillig)' : ''}</span>
      <input type="text" id="gen-topic" value="${esc(S.gen.topic)}" placeholder="Worum soll es gehen?"></label>
    <fieldset><legend>Format</legend><div class="wahl">
      ${S.formats.map((f) => `<label><input type="radio" class="kreuz" name="format" value="${f.id}" ${S.gen.format === f.id ? 'checked' : ''}><span><b>${esc(f.label)}</b></span><small>${esc(f.kurz)}</small></label>`).join('')}
    </div></fieldset>
    <fieldset><legend>Zieldauer</legend><div class="dauer">
      ${[2, 5, 10, 15, 20].map((m) => `<label><input type="radio" class="kreuz" name="minutes" value="${m}" ${S.gen.minutes === m ? 'checked' : ''}><span>${m} Minuten</span></label>`).join('')}
    </div></fieldset>
    <fieldset><legend>Stimmen</legend><div class="dauer" id="stimmen-wahl">${stimmenWahl()}</div></fieldset>
    <div class="reihe"><button class="knopf knopf--haupt" data-act="generieren" ${laeuft || (S.gen.wer === 'figuren' && S.chars.besetzung && S.chars.besetzung.fehler) ? 'disabled' : ''}>Podcast generieren</button>
      ${laeuft ? '<span class="leise">Es läuft schon ein Auftrag.</span>' : ''}</div>
    <div id="lauf">${vLauf()}</div>`;
}

// Eigene Stimmen aus der Werkstatt als Optionen einer Auswahlliste, nur die, die dort nutzbar sind
function eigeneOptionen(wo, gewaehlt) {
  const liste = ((S.voices && S.voices.eigene) || []).filter((e) => e[wo]);
  if (!liste.length) return '';
  return `<optgroup label="Eigene Stimmen">${liste.map((e) => `<option value="${e.key}" ${gewaehlt === e.key ? 'selected' : ''}>${esc(e.label)}</option>`).join('')}</optgroup>`;
}

// ---------- Charaktere: Bibliothek einzelner Figuren, zwei davon führen das Gespräch ----------
const HERKUNFT = { start: 'STARTFIGUR', angepasst: 'ANGEPASST', eigen: 'EIGENE FIGUR' };
const figuren = () => (S.chars.daten && S.chars.daten.charaktere) || [];
const figur = (id) => figuren().find((f) => f.id === id);
// Wer in einer Sendung spricht: die Rufnamen der Figuren, sonst Mara und Jonas
const sprecherName = (ep, key) => (ep && ep.besetzung && ep.besetzung[key] && ep.besetzung[key].name) || HOSTS[key];

async function ladeCharaktere() {
  S.chars.daten = await api('/api/charaktere');
  const ids = figuren().map((f) => f.id);
  if (S.gen.figuren.length !== 2 || S.gen.figuren[0] === S.gen.figuren[1] || !S.gen.figuren.every((id) => ids.includes(id))) { S.gen.figuren = ids.slice(0, 2); S.chars.besetzung = null; }
  if (ids.length < 2) S.gen.wer = 'hosts';
}

async function ladeBesetzung() {
  if (S.gen.wer !== 'figuren' || S.gen.art !== 'gespraech') return;
  const [a, b] = S.gen.figuren;
  let antwort;
  try { antwort = await api(`/api/charaktere/besetzung?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`); }
  catch (e) { antwort = { fehler: e.message }; }
  if (S.gen.figuren[0] !== a || S.gen.figuren[1] !== b) return; // inzwischen andere Figuren gewählt: Diese Antwort ist überholt
  S.chars.besetzung = antwort;
  const el = $('#besetzung');
  if (el) el.innerHTML = vBesetzung();
  const knopf = $('[data-act="generieren"]');
  if (knopf && !(S.job && ['wartet', 'laeuft'].includes(S.job.status))) knopf.disabled = !!S.chars.besetzung.fehler;
}

function vBesetzung() {
  const b = S.chars.besetzung;
  if (!b) return '<p class="klein leise">Die Besetzung wird geprüft …</p>';
  if (b.fehler) return `<p class="besetzung__fehler">${esc(b.fehler)}</p>`;
  return `<ul class="besetzung">${b.plaetze.map((p, i) => {
    const f = figur(p.charakter) || {};
    const woher = p.eigene_stimme ? '' : ` (${p.stimme_fehlt ? 'die Stimme der Figur ist gerade nicht bereit' : 'die Figur hat keine eigene Stimme'}, es spricht die ${i ? 'zweite' : 'erste'} Stimme aus den Einstellungen)`;
    return `<li><b>${esc(p.name)}</b><span class="marke">${esc(p.titel)}</span>
      <span class="klein leise">${esc(f.wesen || '')}</span>
      <span class="klein">Stimme: ${esc(p.stimme_name)}${woher}. Grammatik: ${esc(p.grammatik)}.</span></li>`;
  }).join('')}</ul>`;
}

function werWahl() {
  const liste = figuren();
  const mit = S.gen.wer === 'figuren';
  const wahl = (i) => `<label class="feld"><span>${i ? 'Zweite Figur' : 'Erste Figur'}</span><select data-gen-figur="${i}">${liste.map((f) => `<option value="${f.id}" ${S.gen.figuren[i] === f.id ? 'selected' : ''} ${S.gen.figuren[1 - i] === f.id ? 'disabled' : ''}>${esc(f.titel)} (${esc(f.rufname)})</option>`).join('')}</select></label>`;
  return `<fieldset><legend>Wer spricht?</legend><div class="dauer">
      <label><input type="radio" class="kreuz" name="gen-wer" value="hosts" ${mit ? '' : 'checked'}><span>Mara und Jonas</span></label>
      <label><input type="radio" class="kreuz" name="gen-wer" value="figuren" ${mit ? 'checked' : ''} ${liste.length < 2 ? 'disabled' : ''}><span>Zwei Charaktere aus der Bibliothek</span></label>
    </div>
    ${mit ? `<div class="zweispaltig">${wahl(0)}${wahl(1)}</div>
      <div id="besetzung">${vBesetzung()}</div>
      <label class="feld"><span>Gesprächsziel (freiwillig)</span><input type="text" id="gen-ziel" maxlength="600" value="${esc(S.gen.ziel)}" placeholder="Worauf soll das Gespräch hinauslaufen? Etwa: Am Ende bleiben die beiden uneins."></label>
      <p class="klein leise">Wie die beiden miteinander umgehen, kommt aus den Figuren. Das Format legt nur noch fest, wie die Sendung aufgebaut ist.
        <button class="knopf knopf--klein knopf--still" data-view="charaktere" style="margin-left:8px">Charaktere ansehen</button></p>` : ''}
  </fieldset>`;
}

const charLeer = () => ({ titel: '', rufname: '', cloud_voice: '', cloud_rate: 1, wesen: '', antrieb: '', ziel: 'verstehen', vermeidet: '', innere_spannung: '', blick: '',
  regler: Object.fromEntries(Object.keys(S.chars.daten.regler).map((k) => [k, 3])), humor_art: 'trocken', antwort: 'nachdenklich',
  fakten: Object.fromEntries(Object.keys(S.chars.daten.fakten).map((k) => [k, ''])), wenn_dann: Object.fromEntries(Object.keys(S.chars.daten.wenn_dann).map((k) => [k, ''])),
  satzbau: '', wortwahl: '', tonproben: '', sagt_nie: '', klang: '' });
const charWert = (f, pfad) => pfad.split('.').reduce((o, k) => (o == null ? '' : o[k]), f);
function charSetze(f, pfad, wert) { const teile = pfad.split('.'); const letztes = teile.pop(); teile.reduce((o, k) => o[k], f)[letztes] = wert; }
const charStufe = (k, f) => String(S.chars.daten.regler[k].stufen[f.regler[k]] || '').replace('{art}', f.humor_art || 'trocken');
function charStimme(key) {
  const vo = S.voices || {};
  if (!key) return { name: 'keine eigene Stimme', g: null };
  const fest = [['f', vo.f || []], ['m', vo.m || []]].map(([g, l]) => { const t = l.find(([v]) => v === key); return t && { name: t[1], g }; }).find(Boolean);
  if (fest) return fest;
  const e = (vo.eigene || []).find((x) => x.key === key);
  return e ? { name: e.label, g: e.geschlecht || '' } : { name: key, g: '', fehlt: true };
}
function charGrammatik(key) {
  const s = charStimme(key);
  if (s.g === null) return 'Ohne eigene Stimme spricht die Figur mit der Stimme ihres Platzes aus den Einstellungen. Ob sie weiblich oder männlich von sich spricht, richtet sich dann nach dieser Stimme.';
  if (s.fehlt) return 'Diese Stimme gibt es nicht mehr oder sie ist noch nicht bereit. Bis dahin spricht die Stimme des Platzes aus den Einstellungen.';
  return `Grammatik aus dieser Stimme: ${S.chars.daten.grammatik[s.g]}.${s.g === '' ? ' Die Figur spricht dann neutral von sich. Das Geschlecht einer eigenen Stimme legst du in der Stimmen-Werkstatt fest.' : ''}${((S.voices || {}).ohne_regie || []).includes(key) ? ' Diese Stimme nimmt keine Sprechanweisung an, der Klang unten wirkt bei ihr nicht.' : ''}`;
}

function vCharEditor() {
  const e = S.chars.edit, f = e.f, d = S.chars.daten, vo = S.voices || {};
  const eing = (pfad, titel, hilfe, max) => `<label class="feld"><span>${titel}</span><input type="text" data-char="${pfad}" maxlength="${max}" value="${esc(charWert(f, pfad))}" placeholder="${esc(hilfe)}"></label>`;
  const text = (pfad, titel, hilfe, max = 400, zeilen = 2) => `<label class="feld"><span>${titel}</span><textarea class="char__text" rows="${zeilen}" data-char="${pfad}" maxlength="${max}" placeholder="${esc(hilfe)}">${esc(charWert(f, pfad))}</textarea></label>`;
  const opt = (liste) => liste.map(([v, t]) => `<option value="${v}" ${f.cloud_voice === v ? 'selected' : ''}>${esc(t)}</option>`).join('');
  const eigene = (vo.eigene || []).filter((x) => x.cloud || x.lokal);
  const fremd = f.cloud_voice && charStimme(f.cloud_voice).fehlt;
  return `
    <div class="kopf"><h2>${e.id ? esc(f.titel || 'Figur bearbeiten') : 'Neue Figur'}</h2>
      <p>Die Figur beschreibt nur sich selbst. Mit wem sie spricht, entscheidest du später im Generator.</p></div>
    <h3>Name und Stimme</h3>
    <div class="zweispaltig">
      ${eing('titel', 'Titel', 'Zwei, drei Wörter, die die Figur beschreiben, etwa: Klar und verbunden', 60)}
      ${eing('rufname', 'Rufname', 'So spricht die andere Figur sie an, etwa: Alex', 24)}
    </div>
    <div class="zweispaltig">
      <label class="feld"><span>Stimme</span><select data-char="cloud_voice">
        <option value="" ${f.cloud_voice ? '' : 'selected'}>Keine eigene: Stimme des Platzes aus den Einstellungen</option>
        <optgroup label="Frauenstimmen">${opt(vo.f || [])}</optgroup><optgroup label="Männerstimmen">${opt(vo.m || [])}</optgroup>
        ${eigene.length ? `<optgroup label="Eigene Stimmen">${eigene.map((x) => `<option value="${x.key}" ${f.cloud_voice === x.key ? 'selected' : ''}>${esc(x.label)}${x.cloud ? '' : ' (nur lokal)'}</option>`).join('')}</optgroup>` : ''}
        ${fremd ? `<option value="${esc(f.cloud_voice)}" selected>${esc(f.cloud_voice)} (nicht bereit)</option>` : ''}
      </select></label>
      <label class="feld"><span>Sprechtempo</span><select data-char="cloud_rate">${TEMPI.map(([v, l]) => `<option value="${v}" ${+f.cloud_rate === v ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
    </div>
    <p class="klein leise" id="char-grammatik">${esc(charGrammatik(f.cloud_voice))}</p>
    <div class="char__regie"><label class="feld"><span><span class="fein__schild">Regie</span>Klang der Stimme · wird nicht gesprochen</span>
      <input type="text" data-char="klang" maxlength="160" value="${esc(f.klang)}" placeholder="Wie die Stimme bei jeder Zeile klingen soll, etwa: Ruhig und zugewandt, mit Nachdruck auf dem Punkt."></label></div>

    <h3>Haltung</h3>
    ${text('wesen', 'Wesen', 'Ein Satz: Wer ist diese Figur im Gespräch?')}
    ${text('antrieb', 'Antrieb', 'Was will sie erreichen, und was nimmt sie dafür in Kauf?')}
    <label class="feld"><span>Ziel im Gespräch</span><select data-char="ziel">${Object.entries(d.ziele).map(([k, t]) => `<option value="${k}" ${f.ziel === k ? 'selected' : ''}>${esc(k)}: ${esc(t)}</option>`).join('')}</select></label>
    ${text('vermeidet', 'Meidet', 'Was sie nie tut oder nicht aushält')}
    ${text('innere_spannung', 'Innere Spannung', 'Zwei Seiten, die in ihr gegeneinander ziehen')}
    ${text('blick', 'Blick', 'Wonach sie bei jedem Thema zuerst sucht')}

    <h3>Verhalten im Gespräch</h3>
    <p class="klein leise">Jede Stufe wird zu einem festen Satz im Schreibauftrag. Er steht jeweils darunter.</p>
    ${Object.entries(d.regler).map(([k, r]) => `<fieldset class="char__regler"><legend>${esc(r.name)}</legend><div class="dauer">
        ${[1, 2, 3, 4, 5].map((n) => `<label><input type="radio" class="kreuz" name="char-regler-${k}" value="${n}" ${+f.regler[k] === n ? 'checked' : ''}><span>${n}</span></label>`).join('')}
      </div><p class="klein" id="char-stufe-${k}">${esc(charStufe(k, f))}</p></fieldset>`).join('')}
    <div class="zweispaltig">
      ${eing('humor_art', 'Art des Humors', 'etwa: trocken, ironisch, warm', 40)}
      <label class="feld"><span>Antwortet</span><select data-char="antwort">${Object.entries(d.antworten).map(([k, t]) => `<option value="${k}" ${f.antwort === k ? 'selected' : ''}>${esc(k)}: ${esc(t)}</option>`).join('')}</select></label>
    </div>

    <h3>Umgang mit Fakten</h3>
    <p class="klein leise">Der Charakter bestimmt, welche Fakten eine Figur aufgreift und wie sie sie gewichtet. Was stimmt, ändert er nie.</p>
    ${Object.entries(d.fakten).map(([k, t]) => text(`fakten.${k}`, t, '', 300)).join('')}

    <h3>Wenn, dann</h3>
    ${Object.entries(d.wenn_dann).map(([k, t]) => text(`wenn_dann.${k}`, t, 'führt den Satz zu Ende, etwa: fragt nach, bevor sie widerspricht.', 300)).join('')}

    <h3>Sprechweise</h3>
    ${text('satzbau', 'Satzbau', 'Wie ihre Sätze gebaut sind')}
    ${text('wortwahl', 'Wortwahl', 'Welche Wörter und Bilder sie benutzt')}
    ${text('tonproben', 'Tonproben, eine je Zeile, höchstens sechs', 'Sätze, die nach ihr klingen. Sie zeigen nur den Ton und kommen nie wörtlich ins Gespräch.', 1000, 4)}
    ${text('sagt_nie', 'Sagt nie, eins je Zeile, höchstens sechs', '', 1000, 3)}
    <div class="reihe" style="margin-top:8px"><button class="knopf knopf--haupt" data-act="char-speichern">Speichern</button><button class="knopf knopf--still" data-act="char-zu">Abbrechen</button></div>`;
}

function vCharaktere() {
  if (!S.chars.daten) return '<div class="kopf"><h2>Charaktere</h2><p>Wird geladen …</p></div>';
  if (S.chars.edit) return vCharEditor();
  const zeile = (f) => {
    const s = charStimme(f.cloud_voice);
    const stimme = !f.cloud_voice ? 'Stimme des Platzes aus den Einstellungen' : f.stimme_bereit ? `${esc(s.name)}, Grammatik ${esc(S.chars.daten.grammatik[f.geschlecht])}` : `${esc(s.name)} (nicht bereit, es spricht die Stimme des Platzes)`;
    return `<li>
      <span class="liste__titel" data-act="char-bearbeiten" data-id="${f.id}">${esc(f.titel)}</span>
      <div class="liste__daten"><span class="marke">${HERKUNFT[f.herkunft] || ''}</span>Rufname ${esc(f.rufname)}. Stimme: ${stimme}.<br>${esc(f.wesen)}</div>
      <div class="liste__knoepfe">
        <button class="knopf knopf--klein" data-act="char-bearbeiten" data-id="${f.id}">Bearbeiten</button>
        <button class="knopf knopf--klein knopf--still" data-act="char-ansehen" data-id="${f.id}">Im Auftrag ansehen</button>
        <button class="knopf knopf--klein knopf--still" data-act="char-kopie" data-id="${f.id}">Kopie</button>
        ${f.herkunft === 'start' ? '' : `<button class="knopf knopf--klein knopf--still" data-act="char-loeschen" data-id="${f.id}">${f.herkunft === 'angepasst' ? 'Zurücksetzen' : 'Löschen'}</button>`}
      </div></li>`;
  };
  return `
    <div class="kopf"><h2>Charaktere</h2>
      <p>Jede Figur beschreibt nur sich selbst: ihre Haltung, wie sie mit Fakten umgeht, wie sie redet. Im Generator wählst du zwei aus. Was zwischen ihnen passiert, entsteht beim Schreiben.</p></div>
    <div class="reihe" style="margin-bottom:14px"><button class="knopf" data-act="char-neu">Neue Figur</button>
      <span class="leise klein">Die Stimme weist du der Figur zu. Aus der Stimme folgt, ob sie weiblich oder männlich von sich spricht.</span></div>
    <ul class="liste liste--figuren">${figuren().map(zeile).join('')}</ul>`;
}

// ---------- Ansicht: Stimmen-Werkstatt ----------
async function ladeWerk() {
  try {
    const [d, v] = await Promise.all([api('/api/stimmen'), api('/api/voices')]);
    S.werk.daten = d; S.voices = v;
    if (!S.werk.klon.wortlaut) S.werk.klon.wortlaut = d.lesetext;
  } catch (e) { fehler(e); }
  if (S.view === 'stimmen') zeichne();
}

function werkLaeuft() { return S.job && ['wartet', 'laeuft'].includes(S.job.status); }

function vWerkLauf() {
  const j = S.job;
  if (!j || !(WERKSTATT.includes(j.kind) || (j.kind === 'stimmprobe' && j.params.stimme))) return '';
  const aktiv = ['wartet', 'laeuft'].includes(j.status);
  if (!aktiv && j.kind === 'stimmprobe') return '';
  const was = j.kind === 'stimmprobe' ? 'Hörprobe' : j.stage_label || 'Auftrag';
  const letzte = j.log.length ? j.log[j.log.length - 1].msg : '';
  const kopf = { wartet: 'wartet', laeuft: 'läuft', fertig: 'fertig', fehler: 'fehlgeschlagen', abgebrochen: 'abgebrochen' }[j.status];
  return `<div class="lauf"><h3>${esc(was)}: ${kopf}</h3>
    ${aktiv && j.kind !== 'stimmprobe' ? `<div class="balken" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(j.progress * 100)}"><i style="width:${Math.round(j.progress * 100)}%"></i></div>` : ''}
    <div class="reihe klein"><span class="leise">${aktiv ? `läuft seit ${dauer(j.elapsed_s)}. ` : ''}${esc(j.status === 'fehler' ? j.error : letzte)}</span>
      ${aktiv && j.kind !== 'stimmprobe' ? '<button class="knopf knopf--klein knopf--still" data-act="abbrechen-werk">Abbrechen</button>' : ''}</div></div>`;
}

function zeichneWerkLauf() { const b = $('#werk-lauf'); if (S.view === 'stimmen' && b) b.innerHTML = vWerkLauf(); }

function vStimmen() {
  const d = S.werk.daten;
  if (!d) return '<div class="kopf"><h2>Stimmen-Werkstatt</h2><p>Wird geladen …</p></div>';
  const st = S.status || {};
  const engine = st.tts ? st.tts.engine : 'dashscope';
  const besetzt = werkLaeuft();
  const zust = (e) => e.cloud ? 'Cloud: bereit' : e.cloud_fehler ? `Cloud: ${e.cloud_fehler}` : d.cloud_moeglich ? 'Cloud: noch nicht angelegt' : 'Cloud: Schlüssel fehlt';
  const v = S.werk.variante;
  const liste = d.eigene.length ? `<ul class="liste">${d.eigene.map((e) => `
    <li>
      <span class="liste__titel">${esc(e.name)}</span>
      <div class="liste__daten"><span class="marke">${e.art === 'klon' ? 'GEKLONT' : 'ENTWORFEN'}</span>${esc(zust(e))}, lokal ${e.lokal ? 'nutzbar' : 'nicht nutzbar (Wortlaut fehlt)'}, Vorlage ${String(e.dauer_s || 0).replace('.', ',')} s${e.herkunft ? `<br>${esc(e.herkunft)}` : ''}${e.beschreibung ? `<br>Beschreibung: ${esc(e.beschreibung)}` : ''}</div>
      <div class="liste__knoepfe">
        <button class="knopf knopf--klein" data-act="werk-vorlage" data-id="${e.kennung}">Vorlage hören</button>
        <button class="knopf knopf--klein" data-act="werk-hoerprobe" data-id="${e.kennung}" ${besetzt || (engine === 'dashscope' && !e.cloud) || (engine === 'mlx_clone' && !e.lokal) ? 'disabled' : ''}>Hörprobe ${engine === 'dashscope' ? 'aus der Cloud' : engine === 'mlx_clone' ? 'lokal' : '(Testtöne)'}</button>
        ${!e.cloud && d.cloud_moeglich ? `<button class="knopf knopf--klein" data-act="werk-cloud" data-id="${e.kennung}" ${besetzt ? 'disabled' : ''}>In der Cloud anlegen</button>` : ''}
        <button class="knopf knopf--klein knopf--still" data-act="werk-variante" data-id="${e.kennung}">Variante</button>
        <button class="knopf knopf--klein knopf--still" data-act="werk-loeschen" data-id="${e.kennung}" ${besetzt ? 'disabled' : ''}>Löschen</button>
      </div>
      ${v && v.kennung === e.kennung ? `<div class="variante">
        <p class="klein">Eine Variante ist eine neue Stimme aus derselben Vorlage, nur tiefer oder höher, dunkler oder heller. Das Tempo bleibt.</p>
        <div class="zweispaltig">
          <label class="feld"><span>Tonhöhe</span><select data-werk-variante="halbtoene">${[[-3, '3 Halbtöne tiefer'], [-2, '2 Halbtöne tiefer'], [-1, '1 Halbton tiefer'], [0, 'gleich'], [1, '1 Halbton höher'], [2, '2 Halbtöne höher'], [3, '3 Halbtöne höher']].map(([w, t]) => `<option value="${w}" ${+v.halbtoene === w ? 'selected' : ''}>${t}</option>`).join('')}</select></label>
          <label class="feld"><span>Klang</span><select data-werk-variante="klang">${[['', 'gleich'], ['dunkler', 'dunkler, weniger Höhen'], ['heller', 'heller, mehr Höhen']].map(([w, t]) => `<option value="${w}" ${v.klang === w ? 'selected' : ''}>${t}</option>`).join('')}</select></label>
        </div>
        <div class="reihe"><button class="knopf" data-act="werk-variante-anlegen" data-id="${e.kennung}" ${besetzt ? 'disabled' : ''}>Variante anlegen</button><button class="knopf knopf--still" data-act="werk-variante-zu">Schließen</button></div>
      </div>` : ''}
    </li>`).join('')}</ul>` : '<div class="leer">Noch keine eigene Stimme. Entwirf eine aus einer Beschreibung oder klone eine aus einer Aufnahme.</div>';

  // Klonen
  const a = S.werk.analyse, k = S.werk.klon;
  const analyse = a ? `<div class="lauf">
      <h3>Probe für die Stimme</h3>
      <p class="klein">${a.quellen.length === 1 ? 'Aus 1 Aufnahme' : `Aus ${a.quellen.length} Aufnahmen`}: ${String(a.dauer_s).replace('.', ',')} s${a.zusammengestellt && a.abschnitte ? ` in ${a.abschnitte} Stellen` : ''}.</p>
      <ul class="klein">${a.quellen.map((q) => `<li>${esc(q.name)}: ${String(q.dauer_s).replace('.', ',')} s, davon genutzt ${String(q.genutzt_s).replace('.', ',')} s${q.hinweis ? ` (${esc(q.hinweis)})` : ''}</li>`).join('')}</ul>
      ${a.marke ? `<div class="reihe"><button class="knopf knopf--klein" data-act="werk-probe-hoeren" data-id="${esc(a.marke)}">Probe anhören</button></div>` : ''}
      ${a.probleme.map((x) => `<p><span class="marke marke--voll">GEHT SO NICHT</span>${esc(x)}</p>`).join('')}
      ${a.hinweise.map((x) => `<p class="klein"><span class="marke">HINWEIS</span>${esc(x)}</p>`).join('')}
      ${a.probleme.length ? '' : `
        <div class="zweispaltig">
          <label class="feld"><span>Name der Stimme</span><input type="text" id="klon-name" maxlength="40" value="${esc(k.name)}" placeholder="z. B. Meine Erzählstimme"></label>
          <label class="feld"><span>Frauen- oder Männerstimme (für die Auswahllisten)</span><select id="klon-geschlecht">${[['', 'keine Angabe'], ['f', 'Frauenstimme'], ['m', 'Männerstimme']].map(([w, t]) => `<option value="${w}" ${k.geschlecht === w ? 'selected' : ''}>${t}</option>`).join('')}</select></label>
        </div>
        ${a.wortlaut_passt ? `<label class="feld"><span>Was in der Aufnahme gesagt wird (nur für die lokale Nutzung nötig; ändern, falls du etwas anderes gesagt hast)</span><textarea id="klon-wortlaut" rows="3">${esc(k.wortlaut)}</textarea></label>` : '<p class="leise klein">Die Probe ist aus mehreren Stellen zusammengesetzt; die Stimme ist deshalb für die Cloud gedacht. Lokal nutzbar wird sie mit einer einzelnen Aufnahme bis 29 Sekunden, deren Wortlaut du angibst.</p>'}
        <label class="haken"><input type="checkbox" class="kreuz" id="klon-einwilligung" ${k.einwilligung ? 'checked' : ''}><span>Das ist meine eigene Stimme, oder die Person, die spricht, ist einverstanden, dass ihre Stimme hier nachgebildet wird.</span></label>
        <div class="reihe"><button class="knopf knopf--haupt" data-act="werk-klonen" ${besetzt || !k.einwilligung ? 'disabled' : ''}>Stimme klonen</button>
          <span class="leise klein">${d.cloud_moeglich ? 'Die Probe geht an Alibaba Cloud in Singapur; dort entsteht die Stimme in rund 15 Sekunden. Die Aufnahmen selbst bleiben auf diesem Mac.' : 'Ohne Alibaba-Schlüssel wird die Stimme nur für die lokale Nutzung angelegt.'}</span></div>`}
    </div>` : '';

  // Entwerfen
  const z = d.lokal || {};
  const ew = S.werk.entwurf;
  const dauerSchaetzung = Math.round(1.5 + ew.anzahl * (12 * ((st.rtf && st.rtf.lokal) || 5)) / 60);
  const entwerfen = !z.moeglich ? '<p>Entwerfen läuft nur auf Macs mit Apple-Chip.</p>'
    : !z.entwurf ? `<p>Zum Entwerfen braucht die App einmal das Entwurfsmodell Qwen3-TTS VoiceDesign, rund ${String(z.entwurf_download_gb).replace('.', ',')} GB. Es läuft auf diesem Mac; die Beschreibung verlässt den Rechner nicht.</p>
        <div class="reihe"><button class="knopf" data-act="werk-modell" ${besetzt ? 'disabled' : ''}>Entwurfsmodell laden (rund ${String(z.entwurf_download_gb).replace('.', ',')} GB)</button></div>`
    : `<label class="feld"><span>Beschreibung der Stimme</span><textarea id="entwurf-beschreibung" rows="4" placeholder="Wer spricht, wie alt, wie tief, wie schnell, welcher Klang, welche Haltung, wofür?">${esc(ew.beschreibung)}</textarea></label>
      <p class="leise klein">Hilfreich sind konkrete Angaben: Geschlecht und Alter, Tonhöhe (tief, mittel, hoch), Tempo, Klangfarbe (warm, rau, hell, behaucht), Haltung (ruhig, freundlich, sachlich) und wofür die Stimme gedacht ist. Keine echten Personen nachahmen. Beispiele zum Übernehmen:</p>
      <div class="reihe">${[
        'Ruhige, warme Männerstimme um die 45, tief, leicht rau, langsames Erzähltempo, freundlich und vertrauenswürdig, für Hörbücher am Abend.',
        'Klare, helle Frauenstimme um die 30, mittlere Tonhöhe, zügig, aber nicht gehetzt, sachlich und zugewandt, für Erklärtexte und Nachrichten.',
        'Weiche, leise Frauenstimme um die 50, eher tief, sehr langsam, mit viel Atem und langen Pausen, beruhigend, zum Einschlafen.',
      ].map((t, i) => `<button class="knopf knopf--klein knopf--still" data-act="werk-beispiel" data-id="${i}" data-text="${esc(t)}">Beispiel ${i + 1}</button>`).join('')}</div>
      <div class="zweispaltig">
        <fieldset><legend>Wie viele Entwürfe?</legend><div class="dauer">${[1, 2, 3].map((n) => `<label><input type="radio" class="kreuz" name="entwurf-anzahl" value="${n}" ${ew.anzahl === n ? 'checked' : ''}><span>${n}</span></label>`).join('')}</div></fieldset>
        <label class="feld"><span>Frauen- oder Männerstimme (für die Auswahllisten)</span><select id="entwurf-geschlecht">${[['', 'keine Angabe'], ['f', 'Frauenstimme'], ['m', 'Männerstimme']].map(([w, t]) => `<option value="${w}" ${ew.geschlecht === w ? 'selected' : ''}>${t}</option>`).join('')}</select></label>
      </div>
      <div class="reihe"><button class="knopf knopf--haupt" data-act="werk-entwerfen" ${besetzt ? 'disabled' : ''}>Entwürfe erzeugen</button><span class="leise klein">Lokal auf diesem Mac, etwa ${dauerSchaetzung} Minuten.</span></div>
      ${S.werk.entwuerfe.length ? `<ul class="liste">${S.werk.entwuerfe.map((x, i) => `<li>
        <span class="liste__titel">Entwurf ${i + 1}</span>
        <div class="liste__knoepfe"><button class="knopf knopf--klein" data-act="werk-entwurf-hoeren" data-id="${esc(x.datei)}">Anhören</button></div>
        <div class="reihe reihe--feld"><input type="text" maxlength="40" data-entwurf-name="${i}" value="${esc(x.name)}" placeholder="Name, unter dem die Stimme gespeichert wird" aria-label="Name für Entwurf ${i + 1}">
          <button class="knopf" data-act="werk-uebernehmen" data-id="${i}" ${besetzt ? 'disabled' : ''}>Übernehmen</button></div>
      </li>`).join('')}</ul><p class="leise klein">Entwürfe, die du nicht übernimmst, löscht die App nach einem Tag.</p>` : ''}`;

  return `
    <div class="kopf"><h2>Stimmen-Werkstatt</h2>
      <p>Eigene Stimmen entwerfen oder aus einer Aufnahme klonen. Sie stehen danach beim Vorlesen und in den Einstellungen für Mara und Jonas zur Wahl.</p></div>
    <div id="werk-lauf">${vWerkLauf()}</div>
    <h3>Eigene Stimmen</h3>
    ${liste}
    <h3>Stimme klonen</h3>
    <p>Leg eine oder mehrere Aufnahmen hinein, gern ganz unterschiedliche: ruhig, lebhaft, fragend, erzählend. Die App schneidet Stille weg, gleicht die Lautstärke an und wählt die Stellen, die zusammen am meisten Vielfalt zeigen, bis 29 Sekunden; mehr wertet der Dienst nicht aus. Damit es gut wird:</p>
    <ul class="klein">
      <li>WAV, MP3, M4A und andere gängige Formate, bis zu 12 Dateien, beliebig lang (gelesen werden je Datei höchstens zehn Minuten)</li>
      <li>Insgesamt mindestens 5 Sekunden Sprechen, besser eine Minute oder mehr, damit die App auswählen kann</li>
      <li>Eine einzige Person, ganze Sätze, keine Musik im Hintergrund</li>
      <li>Keine Musik, kein Hall, keine Geräusche: ein kleiner, ruhiger Raum, etwa 10 Zentimeter vom Mikrofon</li>
      <li>Abtastrate mindestens 16.000 Hz, besser 24.000 Hz oder mehr. Sprachmemos und QuickTime Player (Ablage, Neue Audioaufnahme) schaffen das.</li>
    </ul>
    <details class="klappe"><summary>Text zum Vorlesen beim Aufnehmen</summary><p style="margin-top:10px">${esc(d.lesetext)}</p></details>
    <div class="abwurf" id="klon-abwurf" role="button" tabindex="0" data-act="werk-datei">
      <strong>Aufnahmen hier ablegen</strong>oder klicken und auswählen, eine oder mehrere
    </div>
    <input type="file" id="klon-datei" accept=".wav,.mp3,.m4a,.aac,.flac,.aiff,.aif,.caf,.ogg,.opus,audio/*" multiple hidden>
    ${analyse}
    <h3>Stimme entwerfen</h3>
    <p>Aus einer Beschreibung entsteht eine neue Stimme, die es so nicht gibt. Du hörst dir die Entwürfe an und übernimmst den passenden; danach legt die App ihn auch in der Cloud an.</p>
    ${entwerfen}`;
}

// ---------- Ansicht: Vorlesen (Teil des Generators) ----------
function lesenStand() {
  if (!S.lesen) {
    const v = (S.settings && S.settings.vorlesen) || {};
    S.lesen = { titel: '', text: '', cloud_voice: v.cloud_voice || 'xunanchuan', local_voice: v.local_voice || 'jonas', cloud_rate: +(v.cloud_rate || 1), stil: v.stil || '', betonung: false };
  }
  return S.lesen;
}

function lesenSchaetzung() {
  const l = lesenStand(), st = S.status;
  const woerter = l.text.trim() ? l.text.trim().split(/\s+/).length : 0;
  if (!woerter) return 'Noch kein Text.';
  const sek = (woerter / ((st && st.words_per_minute) || 140)) * 60 / (l.cloud_rate || 1);
  const cloud = !st || st.tts.engine === 'dashscope';
  const rechnen = sek * (cloud ? st.rtf.cloud : st.rtf.lokal);
  return `${zahl(woerter)} Wörter, ${zahl(l.text.length)} Zeichen. Gesprochen ${etwa(sek)}, fertig in ${etwa(rechnen + 20)}.`;
}

function vLesen() {
  const l = lesenStand(), st = S.status, vo = S.voices || { f: [], m: [], ohne_regie: [] };
  const laeuft = S.job && ['wartet', 'laeuft'].includes(S.job.status);
  const engine = st ? st.tts.engine : 'dashscope';
  const cloud = engine !== 'mlx_clone'; // Testtöne zeigen dieselbe Auswahl wie die Cloud
  const ohneRegie = (vo.ohne_regie || []).includes(l.cloud_voice);
  const opt = (liste) => liste.map(([v, t]) => `<option value="${v}" ${l.cloud_voice === v ? 'selected' : ''}>${esc(t)}</option>`).join('');
  const eigene = eigeneOptionen('cloud', l.cloud_voice);
  const stimme = cloud
    ? `<div class="zweispaltig">
        <label class="feld"><span>Stimme</span><select data-lesen="cloud_voice"><optgroup label="Frauenstimmen">${opt(vo.f)}</optgroup><optgroup label="Männerstimmen">${opt(vo.m)}</optgroup>${eigene}</select></label>
        <label class="feld"><span>Sprechtempo</span><select data-lesen="cloud_rate">${TEMPI.map(([v, t]) => `<option value="${v}" ${+l.cloud_rate === v ? 'selected' : ''}>${t}</option>`).join('')}</select></label>
      </div>
      <label class="feld"><span>Vortragsart, freiwillig: Tonlage, Haltung, Tempo, was betont werden soll</span>
        <input type="text" id="lesen-stil" maxlength="200" value="${esc(l.stil)}" placeholder="z. B. ruhig und warm wie ein Hörbuch am Abend, Fragen deutlich anheben" ${ohneRegie ? 'disabled' : ''}></label>
      <p class="leise klein">${ohneRegie ? 'Diese Stimme nimmt keine Vortragsart an; sie liest so, wie der Text es vorgibt.' : `Gilt für den ganzen Text, höchstens 200 Zeichen. Leer gelassen liest die Stimme natürlich und unaufgeregt. Die Betonung im Einzelnen leitet die Stimme aus dem Text ab: aus Satzbau, Komma, Punkt, Frage- und Ausrufezeichen.`}</p>
      ${ohneRegie ? '' : `<label class="haken"><input type="checkbox" class="kreuz" data-lesen-haken="betonung" ${l.betonung ? 'checked' : ''}><span>Betonung je Abschnitt vom Sprachmodell planen lassen (${esc((st && st.llm.name) || 'Sprachmodell')}). Es liest den Text vorher und gibt jedem Abschnitt eine kurze Sprechanweisung; der Wortlaut bleibt gleich. Dauert länger und kann gekünstelt klingen.</span></label>`}`
    : `<label class="feld"><span>Stimme auf diesem Rechner</span><select data-lesen="local_voice">${[['mara', 'Mara'], ['jonas', 'Jonas']].map(([v, t]) => `<option value="${v}" ${l.local_voice === v ? 'selected' : ''}>${t}</option>`).join('')}${eigeneOptionen('lokal', l.local_voice)}</select></label>
      <p class="leise klein">Die lokalen Stimmen nehmen weder Tempo noch Vortragsart an.</p>`;
  return `
    <div class="kopf"><h2>Text vorlesen lassen</h2>
      <p>Der Text wird Wort für Wort gesprochen, nichts wird umgeschrieben. Nur Formatierungszeichen wie Rauten, Sternchen und Link-Adressen fallen weg, Absätze werden zu Pausen.</p></div>
    ${artWahl()}
    <label class="feld"><span>Titel fürs Archiv (freiwillig)</span><input type="text" id="lesen-titel" value="${esc(l.titel)}" placeholder="Sonst wird die erste Zeile zum Titel"></label>
    <label class="feld"><span>Text</span><textarea id="lesen-text" class="lesen-text" spellcheck="false" placeholder="Text hier einfügen">${esc(l.text)}</textarea></label>
    <p class="leise klein" id="lesen-zahl">${esc(lesenSchaetzung())}</p>
    <fieldset><legend>Stimmen</legend><div class="dauer">
      <label><input type="radio" class="kreuz" name="gen-tts" value="dashscope" ${engine === 'dashscope' ? 'checked' : ''}><span>Cloud</span></label>
      ${st && st.lokal.bereit ? `<label><input type="radio" class="kreuz" name="gen-tts" value="mlx_clone" ${engine === 'mlx_clone' ? 'checked' : ''}><span>Lokal auf diesem Rechner</span></label>` : ''}
      ${engine === 'mock' ? '<label><input type="radio" class="kreuz" name="gen-tts" value="mock" checked><span>Testtöne (in den Einstellungen gewählt)</span></label>' : ''}
    </div></fieldset>
    ${stimme}
    <div class="reihe"><button class="knopf knopf--haupt" data-act="vorlesen" ${laeuft ? 'disabled' : ''}>Vorlesen lassen</button>
      ${cloud && !ohneRegie ? `<button class="knopf" data-act="lesen-vorschlag" ${laeuft ? 'disabled' : ''}>Erst Tags und Regie ansehen</button>` : ''}
      ${laeuft ? '<span class="leise">Es läuft schon ein Auftrag.</span>' : ''}</div>
    ${cloud && !ohneRegie ? '<p class="leise klein">„Erst Tags und Regie ansehen“: Das Sprachmodell schlägt je Abschnitt einen Ton und eine Regieanweisung vor. Du siehst, setzt und änderst sie, dann wird vertont. Der Wortlaut bleibt gleich.</p>' : ''}
    <div id="lauf">${vLauf()}</div>
    <div id="feinschnitt">${vFeinschnitt()}</div>`;
}

// ---------- Feinschnitt einer Lesung: Tags und Regie je Abschnitt ----------
// Gleiche Regeln wie regie.tags_fehler auf dem Server; der Server prüft beim Speichern noch einmal.
function feinTags() { const t = (S.voices && S.voices.tags) || {}; return { steuerung: t.steuerung || [], geraeusch: t.geraeusch || [], automatik: t.automatik || [], namen: t.namen || {} }; }
function feinName(tag) { return feinTags().namen[tag] || tag; }
function feinOhneTags(s) { return s.replace(/\[[a-z][a-z ]*[a-z]\]/g, ' '); }
function feinNorm(s) { return s.replace(/\s+/g, ' ').replace(/\s+([,.;:!?…])/g, '$1').trim(); }
function feinPruefen(a) {
  const erlaubt = [...feinTags().steuerung, ...feinTags().geraeusch];
  const fremd = [...new Set((a.stimme.match(/\[[^\[\]]*\]/g) || []).filter((t) => !erlaubt.includes(t.slice(1, -1))))];
  if (fremd.length) return { ok: false, text: `Unbekannte Tags: ${fremd.join(', ')}` };
  if (feinNorm(feinOhneTags(a.stimme)) !== feinNorm(a.text)) return { ok: false, text: 'Der Wortlaut weicht vom Text ab. Nur Tags dürfen dazukommen.' };
  const tags = a.stimme.match(/\[[a-z][a-z ]*[a-z]\]/g) || [], n = tags.length;
  // was die gesetzten Tags bedeuten, steht gleich unter dem Abschnitt
  const liste = [...new Set(tags)].map((t) => `${t} ${feinName(t.slice(1, -1))}`).join(' · ');
  return { ok: true, text: n ? `${n} Tag${n > 1 ? 's' : ''}: ${liste}` : 'ohne Tags' };
}
function feinZeile(a, i) {
  const p = feinPruefen(a);
  return `<span class="${p.ok ? 'leise' : 'fein__fehler'}">${esc(p.text)}</span>`;
}
function vFeinschnitt() {
  const f = S.fein;
  if (!f) return '';
  if (!f.abschnitte) return '<div class="lauf"><p class="leise">Vorschlag wird geplant …</p></div>';
  const laeuft = S.job && ['wartet', 'laeuft'].includes(S.job.status);
  const t = feinTags();
  // Auf dem Knopf steht die Bedeutung, daneben der Tag, wie er im Text landet
  const chips = (liste) => liste.map((x) => `<button class="knopf knopf--klein fein__chip" data-act="fein-tag" data-id="${esc(x)}" title="Fügt [${esc(x)}] an der Schreibmarke ein">${esc(feinName(x))} <span class="fein__chip-tag">[${esc(x)}]</span></button>`).join('');
  const ruhig = t.steuerung.filter((x) => t.automatik.includes(x)), stark = t.steuerung.filter((x) => !t.automatik.includes(x));
  const fehlerhaft = f.abschnitte.some((a) => !feinPruefen(a).ok);
  const zeilen = f.abschnitte.map((a, i) => `
    <li class="${a.ueberschrift ? 'ist-titel' : ''}">
      <label class="fein__marke" for="fein-stimme-${i}">Abschnitt ${i + 1}${a.ueberschrift ? ', Überschrift' : ''} · wird gesprochen</label>
      <textarea class="fein__text" id="fein-stimme-${i}" data-fein-stimme="${i}" rows="${Math.min(8, Math.max(2, Math.ceil(a.stimme.length / 70)))}" spellcheck="false">${esc(a.stimme)}</textarea>
      <div class="fein__pruefung">
        <p class="klein" id="fein-check-${i}">${feinZeile(a, i)}${(f.hinweise || []).includes(i + 1) ? ' <span class="leise">· beim Speichern angepasst</span>' : ''}</p>
        <button class="knopf knopf--klein knopf--still" data-act="fein-ohne" data-id="${i}" title="Nimmt alle Tags aus Abschnitt ${i + 1}, der Wortlaut bleibt">Tags entfernen</button>
      </div>
      <div class="fein__regie">
        <label class="fein__marke fein__marke--regie" for="fein-regie-${i}"><span class="fein__schild">Regie</span>Regieanweisung für Abschnitt ${i + 1} · wird nicht gesprochen</label>
        <input type="text" id="fein-regie-${i}" data-fein-regie="${i}" maxlength="200" value="${esc(a.regie)}" placeholder="Wie Abschnitt ${i + 1} klingen soll, z. B. ruhig, Betonung auf «Wort»">
      </div>
    </li>`).join('');
  return `
    <div class="lauf fein">
      <h3>Feinschnitt: Tags und Regie je Abschnitt</h3>
      <p class="klein">In das Textfeld eines Abschnitts klicken, dann einen Tag wählen: Er landet an der Schreibmarke. Ton-Tags gelten bis zum nächsten Ton-Tag, Geräusche erklingen an ihrer Stelle, nie am Ende eines Abschnitts. Der Wortlaut selbst bleibt gesperrt. Beim Vertonen werden nur geänderte Abschnitte neu gesprochen.</p>
      <p class="klein">Unter jedem Abschnitt steht eingerückt seine <span class="fein__regie-wort">Regieanweisung</span>. Sie sagt der Stimme, wie der Abschnitt darüber klingen soll, und wird selbst nicht gesprochen.</p>
      <p class="klein leise">Die starken Töne wie Schreien, Weinen und Panik sowie Husten und Schnauben setzt nur du. Die Vorschläge der App bleiben bei den ruhigen Tags.</p>
      <div class="fein__palette">
        <div class="fein__reihe klein"><span class="leise">Ton</span><div class="fein__chips">${chips(ruhig)}</div></div>
        <div class="fein__reihe klein"><span class="leise">Ton, stark</span><div class="fein__chips">
          <button class="knopf knopf--klein knopf--still fein__chip" data-act="fein-stark" aria-controls="fein-stark" aria-expanded="${f.stark ? 'true' : 'false'}">${f.stark ? 'ausblenden' : `${stark.length} starke Töne zeigen`}</button>
          <span id="fein-stark" ${f.stark ? '' : 'hidden'}>${chips(stark)}</span></div></div>
        <div class="fein__reihe klein"><span class="leise">Geräusch</span><div class="fein__chips">${chips(t.geraeusch)}</div></div>
      </div>
      <ol class="fein__liste">${zeilen}</ol>
      <div class="reihe">
        <button class="knopf knopf--haupt" data-act="fein-vertonen" ${laeuft || fehlerhaft ? 'disabled' : ''}>Speichern und vertonen</button>
        <button class="knopf" data-act="fein-speichern" ${laeuft || fehlerhaft ? 'disabled' : ''}>Nur speichern</button>
        <button class="knopf knopf--still" data-act="fein-zu">Schließen</button>
        ${fehlerhaft ? '<span class="fein__fehler klein">Erst die markierten Abschnitte korrigieren.</span>' : ''}
      </div>
    </div>`;
}
async function feinLaden(id) {
  const ep = await api(`/api/podcasts/${id}`);
  S.fein = { id, hinweise: [], abschnitte: (ep.turns || []).map((t) => ({ text: t.text, regie: t.regie || '', stimme: t.stimme || t.text, ueberschrift: t.abschnitt === 'ueberschrift' })) };
  if (S.view === 'generator') { zeichne(); const box = $('#feinschnitt'); if (box) box.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
}
function feinKnoepfe() {
  const box = $('#feinschnitt');
  if (!box || !S.fein || !S.fein.abschnitte) return;
  const fehlerhaft = S.fein.abschnitte.some((a) => !feinPruefen(a).ok);
  const laeuft = S.job && ['wartet', 'laeuft'].includes(S.job.status);
  ['fein-vertonen', 'fein-speichern'].forEach((k) => { const b = $(`[data-act="${k}"]`, box); if (b) b.disabled = laeuft || fehlerhaft; });
}
async function feinSpeichern() {
  const f = S.fein;
  const r = await api(`/api/podcasts/${f.id}/abschnitte`, { method: 'PUT', json: { abschnitte: f.abschnitte.map((a) => ({ regie: a.regie, stimme: feinNorm(a.stimme) === feinNorm(a.text) ? '' : a.stimme })) } });
  r.abschnitte.forEach((x, i) => { f.abschnitte[i].regie = x.regie; f.abschnitte[i].stimme = x.stimme || f.abschnitte[i].text; });
  f.hinweise = r.hinweise || [];
  return r;
}

function vLauf() {
  const j = S.job;
  if (!j || nebenbei(j)) return S.resultId ? vErgebnis() : '';
  const aktiv = ['wartet', 'laeuft'].includes(j.status);
  const liste = j.kind === 'generieren' ? STUFEN : j.kind === 'vorlesen' && j.params.nur_planen ? [['betonung', 'Tags und Regie vorschlagen']] : j.kind === 'vorlesen' && j.params.betonung ? [['betonung', 'Betonung planen'], ...STUFEN.slice(4)] : STUFEN.slice(4);
  const idx = liste.findIndex(([k]) => k === j.stage);
  const stufen = liste.map(([k, label], i) => {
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
  const belege = p.art === 'vorlesen' ? 'Vorgelesener Text, Wortlaut unverändert.' : p.mit_kontext ? `Belege: ${p.fakten_belegt} von ${p.fakten_gesamt} Fakten wörtlich im Kontext gefunden.` : 'Ohne Kontext entstanden, Aussagen sind nicht belegt.';
  const fertig = p.hat_audio;
  return `
    <div class="lauf">
      <h3>${fertig ? (p.art === 'vorlesen' ? 'Lesung fertig' : 'Sendung fertig') : (p.art === 'vorlesen' ? 'Text angelegt, Audio fehlt noch' : 'Skript fertig, Audio fehlt noch')}</h3>
      <p>${fertig ? `Dauer ${dauer(p.dauer_s)} Minuten. ` : ''}${esc(belege)} ${p.simuliert ? '<span class="marke marke--voll">SIMULIERTE STIMMEN</span>' : ''}</p>
      ${p.status === 'entwurf' ? `<label class="feld"><span>Titel fürs Archiv</span><input type="text" id="ergebnis-titel" value="${esc(p.titel)}"></label>` : `<p><b>${esc(p.titel)}</b> liegt im Archiv.</p>`}
      <div class="reihe">
        ${p.status === 'entwurf' ? `<button class="knopf knopf--haupt" data-act="speichern" data-id="${p.id}">Im Archiv speichern</button>` : ''}
        <button class="knopf" data-act="laden" data-id="${p.id}">${fertig ? 'Im Player anhören' : p.art === 'vorlesen' ? 'Text ansehen' : 'Skript ansehen'}</button>
        ${fertig ? '' : `<button class="knopf" data-act="vertonen" data-id="${p.id}">Jetzt vertonen</button>`}
        ${p.art === 'vorlesen' && (!S.status || S.status.tts.engine !== 'mlx_clone') && !(S.fein && S.fein.id === p.id) ? `<button class="knopf" data-act="fein-oeffnen" data-id="${p.id}">Tags und Regie anpassen</button>` : ''}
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

// Aufträge, die keine Sendung erzeugen
const WERKSTATT = ['stimme_entwerfen', 'stimme_cloud', 'design_modell'];
const nebenbei = (j) => j.kind === 'stimmprobe' || j.kind === 'lokal' || WERKSTATT.includes(j.kind);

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
    if (S.job.kind === 'stimmprobe') { zeichneProbe(); zeichneWerkLauf(); } else if (S.job.kind === 'lokal') zeichneLokal(); else if (WERKSTATT.includes(S.job.kind)) zeichneWerkLauf(); else aktualisiereLauf();
  }, 1500);
}

async function auftragZuEnde(j) {
  await ladeStatus();
  if (WERKSTATT.includes(j.kind)) {
    if (j.kind === 'stimme_entwerfen' && j.result && j.result.entwuerfe) S.werk.entwuerfe = j.result.entwuerfe.map((n) => ({ datei: n, name: '' }));
    if (j.status === 'fertig') sag({ stimme_entwerfen: 'Entwürfe fertig. Hör sie dir an und übernimm den, der passt.', stimme_cloud: 'Die Stimme ist in der Cloud angelegt.', design_modell: 'Das Entwurfsmodell ist geladen.' }[j.kind]);
    else if (j.status === 'fehler') sag(j.error, true);
    await ladeWerk();
    return;
  }
  if (j.kind === 'lokal') {
    if (j.status === 'fertig') sag('Lokale Stimmen sind eingerichtet. Du kannst sie jetzt im Generator wählen.');
    else if (j.status === 'fehler') sag(j.error, true);
    if (S.view === 'system' || S.view === 'generator') zeichne();
    return;
  }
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
  if (j.kind === 'vorlesen' && j.params.nur_planen) {
    if (j.status === 'fertig') { sag('Vorschlag steht. Tags und Regie jetzt ansehen und anpassen.'); await feinLaden(j.result.episode_id); }
    else { if (j.status === 'fehler') sag(j.error, true); S.fein = null; if (S.view === 'generator') zeichne(); }
    return;
  }
  feinKnoepfe();
  if (j.status === 'fertig') {
    const p = S.podcasts.find((x) => x.id === S.resultId);
    sag(`${p && p.art === 'vorlesen' ? 'Lesung' : 'Sendung'} fertig: ${p ? p.titel : ''}`);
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
        ${p.hat_audio ? `Dauer ${dauer(p.dauer_s)}` : 'noch ohne Audio'}, ${esc(p.format_label)}${(p.besetzung || []).length ? `, mit ${p.besetzung.map(esc).join(' und ')}` : ''}, ${wann(p.erstellt)}${p.thema ? `<br>Thema: ${esc(p.thema)}` : ''}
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
  const lesung = ep.art === 'vorlesen';
  const tabs = lesung ? [['skript', 'Text'], ['quellen', 'Angaben']] : [['skript', 'Skript'], ['storyboard', 'Storyboard'], ['belege', `Belege ${p.mit_kontext ? `${p.fakten_belegt}/${p.fakten_gesamt}` : ''}`], ['quellen', 'Quellen']];
  if (!tabs.some(([k]) => k === S.tab)) S.tab = 'skript';
  return `
    <div class="kopf"><h2>${esc(ep.titel)}</h2>
      <p>${ep.status === 'entwurf' ? '<span class="marke marke--voll">ENTWURF</span>' : ''}${ep.audio && ep.audio.simuliert ? '<span class="marke marke--voll">SIMULIERTE STIMMEN</span>' : ''}${esc(ep.beschreibung || ep.kernfrage || '')}</p>
      <p class="klein">${esc(ep.format_label)}${ep.besetzung ? `, mit ${Object.values(ep.besetzung).map((b) => esc(b.name)).join(' und ')}` : ''}, erstellt ${wann(ep.erstellt)}${!lesung && p.mit_kontext === false ? ', ohne Quellenmaterial' : ''}</p></div>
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
    ${ep.status === 'entwurf' ? `<div class="reihe"><button class="knopf" data-act="speichern" data-id="${ep.id}">Im Archiv speichern</button></div>` : ''}
    <details class="klappe" id="mehr" ${S.mehr ? 'open' : ''}><summary>${lesung ? 'Text und Angaben' : 'Skript, Storyboard und Belege'}</summary>
      <div class="reiter" role="tablist">${tabs.map(([k, l]) => `<button role="tab" aria-selected="${S.tab === k}" data-tab="${k}">${esc(l)}</button>`).join('')}</div>
      <div id="reiter-inhalt">${vReiter()}</div>
      ${hat ? `<div class="reihe" style="margin-top:18px"><button class="knopf knopf--klein knopf--still" data-act="finder" data-id="${ep.id}">Audiodatei im Finder zeigen</button>
        <button class="knopf knopf--klein knopf--still" data-act="vertonen" data-id="${ep.id}">${lesung ? 'Neu vertonen' : 'Mit den aktuellen Stimmen neu vertonen'}</button></div>` : ''}
    </details>`;
}

function vReiter() {
  const ep = S.ep;
  if (S.tab === 'storyboard') {
    const pos = ep.positionen ? `<p><b>Rollen in dieser Folge.</b> Mara: ${esc(ep.positionen.MARA)} Jonas: ${esc(ep.positionen.JONAS)}</p>` : '';
    const bg = ep.begegnung || {};
    const begegnung = ep.besetzung ? `<p><b>Es sprechen:</b> ${Object.values(ep.besetzung).map((b) => `${esc(b.name)} („${esc(b.titel)}“)`).join(' und ')}.${ep.gespraechsziel ? ` <b>Gesprächsziel:</b> ${esc(ep.gespraechsziel)}` : ''}</p>
      ${Object.values(bg).some(Boolean) ? `<ul class="begegnung">${[['reibung', 'Reibung'], ['einig', 'Einig'], ['wendung', 'Wendung'], ['offen', 'Bleibt offen']].filter(([k]) => bg[k]).map(([k, t]) => `<li><b>${t}:</b> ${esc(bg[k])}</li>`).join('')}</ul>` : ''}` : '';
    return `${ep.kernfrage ? `<p style="margin-top:12px"><b>Kernfrage:</b> ${esc(ep.kernfrage)}</p>` : ''}${pos}${begegnung}<ol class="beats">${(ep.beats || []).map((b) => {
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
  if (S.tab === 'quellen' && ep.art === 'vorlesen') {
    const v = ep.vorleser || {}, a = ep.audio;
    return `<p class="leise klein" style="margin-top:12px">${a ? `Stimme: ${a.simuliert ? 'Testtöne (simuliert)' : a.ort === 'cloud' ? `Qwen-Cloud, ${esc(a.sprecher.LESER || '')}` : `Qwen3-TTS lokal, ${esc(a.sprecher.LESER || '')}`}, Rechenzeit ${dauer(a.rechenzeit_s)}.<br>` : ''}
      Vortragsart: ${esc(v.persona_de || '')}<br>Den Text im Wortlaut legt die App als text.txt in den Ordner der Lesung.<br>Ordner: ${esc(ep.ordner || '')}</p>`;
  }
  if (S.tab === 'quellen') {
    const l = ep.llm || {};
    return `<ul class="fakten">${(ep.kontext || []).map((c, i) => `<li><span class="marke">K${i + 1} ${ARTEN[c.kind] || esc(c.kind)}</span>${esc(c.title)}<q>${esc(c.origin || '')}</q></li>`).join('') || '<li>Kein Kontext.</li>'}</ul>
      <p class="leise klein" style="margin-top:14px">Skript: ${esc(l.model || '')} (${esc(l.name || (l.backend === 'cli' ? 'Claude-Abo' : 'Claude'))})${l.cost_usd ? `, rund ${String(l.cost_usd.toFixed(2)).replace('.', ',')} US-Dollar` : ''}.
      ${ep.audio ? `Stimmen: ${ep.audio.simuliert ? 'Testtöne (simuliert)' : ep.audio.ort === 'cloud' ? 'Qwen-Cloud' : 'Qwen3-TTS lokal'}, ${esc(sprecherName(ep, 'MARA'))} ${esc((ep.audio.sprecher || {}).MARA)}, ${esc(sprecherName(ep, 'JONAS'))} ${esc((ep.audio.sprecher || {}).JONAS)}, Rechenzeit ${dauer(ep.audio.rechenzeit_s)}.` : ''}<br>Ordner: ${esc(ep.ordner || '')}</p>`;
  }
  if (ep.art === 'vorlesen') return `<ol class="skript skript--text" id="skript">${(ep.turns || []).map((t, i) => `<li data-act="zeile" data-i="${i}" class="${t.abschnitt === 'ueberschrift' ? 'ist-titel' : ''}"><span>${esc(t.text)}</span></li>`).join('')}</ol>`;
  return `<ol class="skript" id="skript">${(ep.turns || []).map((t, i) => `<li data-act="zeile" data-i="${i}"><b>${esc(sprecherName(ep, t.sprecher))}</b><span>${esc(t.text)}${(t.fakten || []).map((f) => `<sup>${esc(f)}</sup>`).join('')}</span></li>`).join('')}</ol>`;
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
    if (i < 0) lb.innerHTML = `<span class="leise">${S.ep.art === 'vorlesen' ? 'START drücken. Hier läuft dann der Abschnitt mit, der gerade gelesen wird.' : 'START drücken. Hier läuft dann mit, wer gerade spricht.'}</span>`;
    else {
      const n = turns[i + 1];
      const lesung = S.ep.art === 'vorlesen';
      lb.innerHTML = `${lesung ? '' : `<b>${esc(sprecherName(S.ep, turns[i].sprecher))}:</b> `}${esc(turns[i].text)}${n ? `<span class="leise klein">${lesung ? 'Danach' : `Gleich ${esc(sprecherName(S.ep, n.sprecher))}`}: ${esc(n.text.slice(0, 90))}${n.text.length > 90 ? ' …' : ''}</span>` : ''}`;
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
function schluesselFeld(dienst, titel, da) {
  return `<form data-form="zugang" data-dienst="${dienst}" class="reihe reihe--feld">
      <input type="password" autocomplete="off" spellcheck="false" aria-label="${titel}" placeholder="${da ? 'Hinterlegt. Zum Ersetzen neuen Schlüssel einfügen' : titel + ' einfügen'}" required>
      <button class="knopf" type="submit">${da ? 'Ersetzen' : 'Hinterlegen'}</button>
    </form>`;
}

function modellFeld(feld, wert) {
  return `<label class="feld"><span>Modellname, wie ihn der Anbieter nennt</span><input type="text" data-modell="${feld}" value="${esc(wert || '')}" spellcheck="false"></label>`;
}

function vSystem() {
  const st = S.status, se = S.settings, vo = S.voices;
  if (!st || !se || !vo) return '<div class="kopf"><h2>Einstellungen</h2><p>Die App antwortet nicht.</p></div>';
  const cloud = se.tts_engine === 'dashscope';
  const k = st.llm.keys;
  const probe = (key) => `<div class="reihe"><button class="knopf knopf--klein" data-act="probe" data-id="${key}">Stimmprobe ${HOSTS[key]}</button>
        ${S.probe[key] ? `<button class="knopf knopf--klein knopf--still" data-act="probe-hoeren" data-id="${key}">Nochmal hören</button>` : ''}
        <span class="leise klein" data-probe="${key}"></span></div>`;
  const host = (key, sex) => `
    <div>
      ${cloud ? `<label class="feld"><span>${HOSTS[key]}</span>
        <select data-stimme="${key}" data-feld="cloud_voice">${vo[sex].map(([v, l]) => `<option value="${v}" ${se.hosts[key].cloud_voice === v ? 'selected' : ''}>${esc(l)}</option>`).join('')}${eigeneOptionen('cloud', se.hosts[key].cloud_voice)}</select></label>
      <label class="feld"><span>Sprechtempo</span>
        <select data-stimme="${key}" data-feld="cloud_rate">${TEMPI.map(([v, l]) => `<option value="${v}" ${+se.hosts[key].cloud_rate === v ? 'selected' : ''}>${l}</option>`).join('')}</select></label>` : ''}
      ${probe(key)}
    </div>`;
  const stimmenTeil = `
    <h3>Stimmen</h3>
    <fieldset><div class="dauer dauer--spalte">
      <label><input type="radio" class="kreuz" name="sys-tts" value="dashscope" ${cloud ? 'checked' : ''}><span>Cloud: fertig in Sekunden. Der Text jeder Zeile geht dafür an Alibaba Cloud in Singapur.</span></label>
      ${st.lokal.bereit ? `<label><input type="radio" class="kreuz" name="sys-tts" value="mlx_clone" ${se.tts_engine === 'mlx_clone' ? 'checked' : ''}><span>Lokal: der Mac rechnet die Stimmen selbst, kein Text geht an Alibaba. Zwei entworfene deutsche Stimmen, braucht etwa das ${String(st.rtf.lokal).replace('.', ',')}-Fache der Audiodauer.</span></label>` : ''}
      <label><input type="radio" class="kreuz" name="sys-tts" value="mock" ${se.tts_engine === 'mock' ? 'checked' : ''}><span>Testtöne statt Stimmen, zum Ausprobieren.</span></label>
    </div></fieldset>
    ${se.tts_engine === 'mock' ? '' : `<div class="zweispaltig">${host('MARA', 'f')}${host('JONAS', 'm')}</div>`}
${vLokal(st)}
`;
  const zugangTeil = `
    <h3>Zugänge</h3>
    ${st.einrichtung_noetig ? '<p class="marke marke--voll">EINRICHTUNG</p><p>Wähle, wer das Skript schreibt, und hinterlege den Schlüssel für die Stimmen. Danach kann es losgehen.</p>' : ''}
    <fieldset><legend>Wer schreibt das Skript?</legend><div class="dauer dauer--spalte">
      <label><input type="radio" class="kreuz" name="sys-backend" value="cli" ${se.llm_backend === 'cli' ? 'checked' : ''}><span>Claude über dein Abo. Dafür muss Claude Code auf diesem Mac angemeldet sein (${st.llm.cli_found ? 'gefunden' : 'nicht gefunden'}).</span></label>
      <label><input type="radio" class="kreuz" name="sys-backend" value="api" ${se.llm_backend === 'api' ? 'checked' : ''}><span>Claude mit eigenem Anthropic-Schlüssel (${k.anthropic ? 'hinterlegt' : 'fehlt'}).</span></label>
      <label><input type="radio" class="kreuz" name="sys-backend" value="openai" ${se.llm_backend === 'openai' ? 'checked' : ''}><span>GPT mit eigenem OpenAI-Schlüssel (${k.openai ? 'hinterlegt' : 'fehlt'}).</span></label>
      <label><input type="radio" class="kreuz" name="sys-backend" value="qwen" ${se.llm_backend === 'qwen' ? 'checked' : ''}><span>Qwen mit dem Alibaba-Schlüssel, der auch die Stimmen spricht (${k.qwen ? 'hinterlegt' : 'fehlt'}).</span></label>
    </div></fieldset>
    ${se.llm_backend === 'api' ? schluesselFeld('anthropic', 'Anthropic-Schlüssel', k.anthropic) : ''}
    ${se.llm_backend === 'openai' ? schluesselFeld('openai', 'OpenAI-Schlüssel', k.openai) + modellFeld('openai_model', se.openai_model) : ''}
    ${se.llm_backend === 'qwen' ? modellFeld('qwen_model', se.qwen_model) : ''}
    <div class="reihe"><button class="knopf knopf--klein" data-act="pruefen" data-id="skript">Zugang für das Skript prüfen</button><span class="leise klein" data-pruef="skript">${esc(S.pruef.skript || '')}</span></div>

    ${cloud || se.llm_backend === 'qwen' ? `<fieldset><legend>Schlüssel für die Cloud-Stimmen</legend>
      ${schluesselFeld('qwen', 'Alibaba-Schlüssel (Model Studio, Region Singapur)', k.qwen)}
      <div class="reihe"><button class="knopf knopf--klein" data-act="pruefen" data-id="stimmen">Stimmen prüfen</button><span class="leise klein" data-pruef="stimmen">${esc(S.pruef.stimmen || '')}</span></div>
    </fieldset>` : ''}
    <p class="leise klein">Schlüssel liegen im macOS-Schlüsselbund, nicht in einer Datei. Die App zeigt sie nie wieder an.</p>
`;
  // Solange die Einrichtung offen ist, stehen die Zugänge oben
  return `
    <div class="kopf"><h2>Einstellungen</h2></div>
    ${st.einrichtung_noetig ? zugangTeil + stimmenTeil : stimmenTeil + zugangTeil}
    <details class="klappe"><summary>Schlüsselbund und Speicherort</summary>
      <form data-form="schluessel">
        <label class="feld"><span>Schlüsselbund-Eintrag mit dem Anthropic-Schlüssel</span><input type="text" id="sys-dienst" value="${esc(se.keychain_service)}"></label>
        <label class="feld"><span>Schlüsselbund-Eintrag mit dem Alibaba-Schlüssel (Region Singapur)</span><input type="text" id="sys-dienst-cloud" value="${esc(se.dashscope_keychain_service)}"></label>
        <button class="knopf" type="submit">Übernehmen</button>
      </form>
      <p class="leise klein" style="margin-top:14px">Die Schlüssel werden nur bei Bedarf gelesen und nirgends gespeichert.<br>
        Sendungen liegen in ${esc(st.data_dir)}, je Sendung ein Ordner mit MP3 und Skript. Frei sind ${zahl(st.disk_free_gb)} GB.<br>
        Zuletzt gemessen: Rechenzeit Cloud ${String(st.rtf.cloud).replace('.', ',')}-fach, lokal ${String(st.rtf.lokal).replace('.', ',')}-fach der Audiodauer.</p>
    </details>`;
}

function lokalText() {
  const j = S.job;
  if (!j || j.kind !== 'lokal') return '';
  if (['wartet', 'laeuft'].includes(j.status)) return `${j.stage_label || 'Startet'} … ${Math.round(j.progress * 100)} Prozent, läuft seit ${dauer(j.elapsed_s)}.`;
  return j.status === 'fehler' ? `Fehlgeschlagen. ${j.error}` : j.status === 'abgebrochen' ? 'Abgebrochen. Schon Geladenes bleibt erhalten, beim nächsten Mal geht es dort weiter.' : '';
}

function vLokal(st) {
  if (st.lokal.bereit || !st.lokal.moeglich) return '';
  const laeuft = S.job && S.job.kind === 'lokal' && ['wartet', 'laeuft'].includes(S.job.status);
  const gb = String(st.lokal.download_gb).replace('.', ',');
  return `
    <h3>Lokale Stimmen</h3>
    <p>Die Stimmen lassen sich auch auf diesem Mac rechnen, ohne Schlüssel und ohne Internet. Dafür lädt die App einmal das Sprachmodell Qwen3-TTS und seine Bausteine, zusammen rund ${gb} GB.</p>
    <p class="leise klein">Lokal dauert das Vertonen etwa vier- bis sechsmal so lange wie die Sendung selbst, in der Cloud sind es Sekunden. Das Modell kommt von Hugging Face und liegt danach in ~/.cache/huggingface.</p>
    <div class="reihe">${laeuft ? '<button class="knopf knopf--klein knopf--still" data-act="lokal-abbrechen">Abbrechen</button>' : `<button class="knopf" data-act="lokal-einrichten">Lokale Stimmen laden (rund ${gb} GB)</button>`}
      <span class="leise klein" id="lokal-stand" role="status">${esc(lokalText())}</span></div>`;
}

function zeichneLokal() {
  const j = S.job;
  if (S.view !== 'system' || !j || j.kind !== 'lokal') return;
  if (!['wartet', 'laeuft'].includes(j.status)) { zeichne(); return; }
  const el = $('#lokal-stand');
  if (el) el.textContent = lokalText(); else zeichne();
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
  const v = { kontext: vKontext, generator: vGenerator, archiv: vArchiv, player: vPlayer, system: vSystem, stimmen: vStimmen, charaktere: vCharaktere }[S.view];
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
    try {
      S.resultId = null;
      const mit = S.gen.wer === 'figuren';
      const job = await api('/api/generate', { json: { context_ids: [...S.selected], topic: S.gen.topic, format: S.gen.format, minutes: S.gen.minutes, charaktere: mit ? S.gen.figuren : [], ziel: mit ? S.gen.ziel : '' } });
      if (mit && S.settings) S.settings.charaktere_zuletzt = [...S.gen.figuren];
      beobachte(job);
      zeichne();
      $('#lauf').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (e) { fehler(e); }
  },
  vorlesen: async () => {
    const l = lesenStand();
    if (!l.text.trim()) { sag('Füge zuerst den Text ein, der vorgelesen werden soll.', true); $('#lesen-text').focus(); return; }
    try {
      S.resultId = null;
      const cloud = !S.status || S.status.tts.engine !== 'mlx_clone';
      const job = await api('/api/vorlesen', { json: { titel: l.titel, text: l.text, cloud_voice: l.cloud_voice, local_voice: l.local_voice, cloud_rate: l.cloud_rate, stil: l.stil, betonung: cloud && !!l.betonung && !((S.voices || {}).ohne_regie || []).includes(l.cloud_voice) } });
      S.resultId = job.result && job.result.episode_id;
      await ladePodcasts();
      beobachte(job);
      zeichne();
      $('#lauf').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (e) { fehler(e); }
  },
  'lesen-vorschlag': async () => {
    const l = lesenStand();
    if (!l.text.trim()) { sag('Füge zuerst den Text ein, der vorgelesen werden soll.', true); $('#lesen-text').focus(); return; }
    try {
      S.resultId = null;
      const job = await api('/api/vorlesen', { json: { titel: l.titel, text: l.text, cloud_voice: l.cloud_voice, cloud_rate: l.cloud_rate, stil: l.stil, feinschnitt: true } });
      S.resultId = job.result && job.result.episode_id;
      S.fein = { id: S.resultId };
      await ladePodcasts();
      beobachte(job);
      zeichne();
      $('#lauf').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (e) { fehler(e); }
  },
  'fein-oeffnen': async (id) => { try { S.gen.art = 'vorlesen'; await feinLaden(id); } catch (e) { fehler(e); } },
  'fein-zu': () => { S.fein = null; zeichne(); },
  // klappt die starken Töne auf und zu, ohne neu zu zeichnen: die Schreibmarke im Textfeld bleibt, wo sie ist
  'fein-stark': () => {
    const f = S.fein, box = $('#fein-stark'), knopf = $('[data-act="fein-stark"]');
    if (!f || !box || !knopf) return;
    f.stark = !f.stark;
    box.hidden = !f.stark;
    knopf.textContent = f.stark ? 'ausblenden' : `${box.children.length} starke Töne zeigen`;
    knopf.setAttribute('aria-expanded', f.stark ? 'true' : 'false');
  },
  'fein-tag': (tag) => {
    const feld = feinFeld;
    if (!feld || !document.body.contains(feld)) { sag('Erst in das Textfeld eines Abschnitts klicken, dann den Tag wählen.', true); return; }
    const i = +feld.dataset.feinStimme, pos = feld.selectionStart ?? feld.value.length;
    feld.value = `${feld.value.slice(0, pos)}[${tag}]${feld.value.slice(pos)}`;
    feld.focus();
    feld.selectionStart = feld.selectionEnd = pos + tag.length + 2;
    feld.dispatchEvent(new Event('input', { bubbles: true }));
    S.fein.abschnitte[i].stimme = feld.value;
  },
  'fein-ohne': (i) => { const a = S.fein.abschnitte[+i]; a.stimme = a.text; const feld = $(`[data-fein-stimme="${i}"]`); if (feld) feld.value = a.text; $(`#fein-check-${i}`).innerHTML = feinZeile(a, +i); feinKnoepfe(); },
  'fein-speichern': async () => {
    try { const r = await feinSpeichern(); zeichne(); sag(r.hinweise.length ? `Gespeichert. Angepasst: Abschnitt ${r.hinweise.join(', ')}.` : 'Gespeichert.'); } catch (e) { fehler(e); }
  },
  'fein-vertonen': async () => {
    try {
      await feinSpeichern();
      S.resultId = S.fein.id;
      const job = await api(`/api/podcasts/${S.fein.id}/render`, { method: 'POST' });
      beobachte(job);
      zeichne();
      $('#lauf').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (e) { fehler(e); }
  },
  'werk-datei': () => $('#klon-datei').click(),
  'werk-probe-hoeren': (marke) => { const a = $('#probe'); a.src = `/api/stimmen/eingang/${marke}`; a.play().catch(() => {}); },
  'werk-vorlage': (id) => { const a = $('#probe'); a.src = `/api/stimmen/${id}/vorlage?v=${Date.now()}`; a.play().catch(() => {}); },
  'werk-entwurf-hoeren': (name) => { const a = $('#probe'); a.src = `/api/stimmen/entwurf/${name}`; a.play().catch(() => {}); },
  'werk-hoerprobe': async (id) => { try { beobachte(await api(`/api/stimmen/${id}/hoerprobe`, { method: 'POST' })); zeichneWerkLauf(); } catch (e) { fehler(e); } },
  'werk-cloud': async (id) => { try { beobachte(await api(`/api/stimmen/${id}/cloud`, { method: 'POST' })); zeichne(); } catch (e) { fehler(e); } },
  'werk-variante': (id) => { S.werk.variante = S.werk.variante && S.werk.variante.kennung === id ? null : { kennung: id, halbtoene: -1, klang: '' }; zeichne(); },
  'werk-variante-zu': () => { S.werk.variante = null; zeichne(); },
  'werk-variante-anlegen': async (id) => {
    const v = S.werk.variante;
    try {
      const r = await api(`/api/stimmen/${id}/variante`, { json: { halbtoene: +v.halbtoene, klang: v.klang } });
      S.werk.variante = null;
      sag(`Variante angelegt: ${r.stimme.name}`);
      if (r.auftrag) beobachte(r.auftrag);
      await ladeWerk();
    } catch (e) { fehler(e); }
  },
  'werk-loeschen': async (id) => {
    const e = (S.werk.daten.eigene || []).find((x) => x.kennung === id);
    if (!(await frage('Stimme löschen?', `„${e ? e.name : ''}“ wird hier und in der Cloud gelöscht. Wo sie eingestellt war, gilt wieder die Voreinstellung. Fertige Sendungen bleiben, wie sie sind.`, [{ label: 'Behalten', wert: false }, { label: 'Löschen', wert: true, haupt: true }]))) return;
    try { const r = await api(`/api/stimmen/${id}`, { method: 'DELETE' }); sag(r.hinweise.length ? r.hinweise.join(' ') : 'Stimme gelöscht.', !!r.hinweise.length); await ladeWerk(); S.lesen = null; } catch (err) { fehler(err); }
  },
  'werk-klonen': async () => {
    const k = S.werk.klon, a = S.werk.analyse;
    try {
      const r = await api('/api/stimmen/klonen', { json: { marke: a.marke, name: k.name, einwilligung: k.einwilligung, wortlaut: a.wortlaut_passt ? k.wortlaut : '', geschlecht: k.geschlecht } });
      S.werk.analyse = null; S.werk.klon = { name: '', wortlaut: S.werk.daten.lesetext, geschlecht: '', einwilligung: false };
      sag(`Stimme angelegt: ${r.stimme.name}`);
      if (r.auftrag) beobachte(r.auftrag);
      await ladeWerk();
    } catch (e) { fehler(e); }
  },
  'werk-modell': async () => { try { beobachte(await api('/api/stimmen/entwurfsmodell', { method: 'POST' })); zeichne(); } catch (e) { fehler(e); } },
  'werk-beispiel': (_, e, el) => { S.werk.entwurf.beschreibung = el.dataset.text; zeichne(); },
  'werk-entwerfen': async () => {
    const ew = S.werk.entwurf;
    try { S.werk.entwuerfe = []; beobachte(await api('/api/stimmen/entwerfen', { json: { beschreibung: ew.beschreibung, anzahl: ew.anzahl } })); zeichne(); } catch (e) { fehler(e); }
  },
  'werk-uebernehmen': async (i) => {
    const x = S.werk.entwuerfe[+i], ew = S.werk.entwurf;
    try {
      const r = await api('/api/stimmen/uebernehmen', { json: { entwurf: x.datei, name: x.name, beschreibung: ew.beschreibung, geschlecht: ew.geschlecht } });
      S.werk.entwuerfe.splice(+i, 1);
      sag(`Stimme angelegt: ${r.stimme.name}`);
      if (r.auftrag) beobachte(r.auftrag);
      await ladeWerk();
    } catch (e) { fehler(e); }
  },
  'abbrechen-werk': async () => { try { await api(`/api/jobs/${S.job.id}/cancel`, { method: 'POST' }); } catch (e) { fehler(e); } },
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
  pruefen: async (was, e, el) => {
    el.disabled = true; S.pruef[was] = 'Prüfe … das kann bis zu einer Minute dauern.'; zeichne();
    try { const r = await api('/api/zugang/pruefen', { json: { was } }); S.pruef[was] = (r.ok ? 'In Ordnung. ' : 'Fehlgeschlagen. ') + r.text; }
    catch (err) { S.pruef[was] = 'Fehlgeschlagen. ' + (err.message || err); }
    await ladeStatus(); zeichne();
  },
  'lokal-einrichten': async () => {
    try { const job = await api('/api/lokal/einrichten', { json: {} }); beobachte(job); zeichne(); } catch (e) { fehler(e); }
  },
  'lokal-abbrechen': async () => {
    try { await api(`/api/jobs/${S.job.id}/cancel`, { method: 'POST' }); } catch (e) { fehler(e); }
  },
  'char-neu': () => { S.chars.edit = { id: null, f: charLeer() }; zeichne(); $('#view').scrollTop = 0; },
  'char-bearbeiten': (id) => {
    const f = JSON.parse(JSON.stringify(figur(id)));
    f.tonproben = (f.tonproben || []).join('\n'); f.sagt_nie = (f.sagt_nie || []).join('\n');
    S.chars.edit = { id, f }; zeichne(); $('#view').scrollTop = 0;
  },
  'char-zu': () => { S.chars.edit = null; zeichne(); },
  'char-ansehen': (id) => { const f = figur(id); frage(`${f.titel}: so steht die Figur im Schreibauftrag`, f.baustein, [{ label: 'Schließen', wert: 1, haupt: true }]); $('#dialog .dialog__kasten').scrollTop = 0; },
  'char-kopie': async (id) => {
    try { const k = await api(`/api/charaktere/${id}/kopie`, { method: 'POST' }); await ladeCharaktere(); AKTION['char-bearbeiten'](k.id); sag('Kopie angelegt. Gib ihr einen eigenen Rufnamen.'); } catch (e) { fehler(e); }
  },
  'char-loeschen': async (id) => {
    const f = figur(id), start = f.herkunft === 'angepasst';
    if (!(await frage(start ? 'Auf die Startfassung zurücksetzen?' : 'Figur löschen?', start ? `Deine Änderungen an „${f.titel}“ gehen verloren. Die Startfigur bleibt.` : `„${f.titel}“ wird aus der Bibliothek entfernt. Fertige Sendungen behalten, was sie sich von der Figur gemerkt haben.`, [{ label: 'Behalten', wert: false }, { label: start ? 'Zurücksetzen' : 'Löschen', wert: true, haupt: true }]))) return;
    try { await api(`/api/charaktere/${id}`, { method: 'DELETE' }); await ladeCharaktere(); zeichne(); } catch (e) { fehler(e); }
  },
  'char-speichern': async () => {
    const e = S.chars.edit;
    try {
      await api(e.id ? `/api/charaktere/${e.id}` : '/api/charaktere', { method: e.id ? 'PUT' : 'POST', json: e.f });
      S.chars.edit = null; S.chars.besetzung = null;
      await ladeCharaktere(); zeichne(); $('#view').scrollTop = 0; sag('Figur gespeichert.');
    } catch (err) { fehler(err); }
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
  else if (t.name === 'gen-art') { S.gen.art = t.value; zeichne(); ladeBesetzung(); }
  else if (t.name === 'gen-wer') { S.gen.wer = t.value; zeichne(); ladeBesetzung(); }
  else if (t.dataset.genFigur !== undefined) { S.gen.figuren[+t.dataset.genFigur] = t.value; S.chars.besetzung = null; zeichne(); ladeBesetzung(); }
  else if (t.name && t.name.startsWith('char-regler-') && S.chars.edit) { const k = t.name.slice(12); S.chars.edit.f.regler[k] = +t.value; $(`#char-stufe-${k}`).textContent = charStufe(k, S.chars.edit.f); }
  else if (t.dataset.lesenHaken) lesenStand()[t.dataset.lesenHaken] = t.checked;
  else if (t.dataset.lesen) { lesenStand()[t.dataset.lesen] = t.dataset.lesen === 'cloud_rate' ? +t.value : t.value; if (t.dataset.lesen !== 'local_voice') zeichne(); }
  else if (t.name === 'minutes') { S.gen.minutes = +t.value; $('#stimmen-wahl').innerHTML = stimmenWahl(); }
  else if (t.name === 'gen-tts') stelleEin({ tts_engine: t.value }).then(() => { if (S.gen.art === 'vorlesen') zeichne(); else ladeBesetzung(); });
  else if (t.name === 'sys-backend') stelleEin({ llm_backend: t.value }, 'Umgestellt.').then(() => { S.pruef.skript = ''; zeichne(); });
  else if (t.dataset.modell) stelleEin({ [t.dataset.modell]: t.value.trim() }, 'Modellname übernommen.');
  else if (t.name === 'sys-tts') stelleEin({ tts_engine: t.value }, { dashscope: 'Ab jetzt sprechen die Cloud-Stimmen.', mlx_clone: 'Ab jetzt sprechen die Stimmen auf diesem Rechner.', mock: 'Ab jetzt Testtöne. Sendungen werden als simuliert markiert.' }[t.value]).then(() => { S.probe = {}; zeichne(); });
  else if (t.dataset.stimme) stelleEin({ hosts: { [t.dataset.stimme]: { [t.dataset.feld]: t.dataset.feld === 'cloud_rate' ? +t.value : t.value } } }, `${HOSTS[t.dataset.stimme]} spricht ab der nächsten Sendung so.`);
  else if (t.id === 'datei-wahl') { ladeDateien(t.files); t.value = ''; }
  else if (t.id === 'klon-datei') { pruefeAufnahmen(t.files); t.value = ''; }
  else if (t.id === 'klon-einwilligung') { S.werk.klon.einwilligung = t.checked; zeichne(); }
  else if (t.id === 'klon-geschlecht') S.werk.klon.geschlecht = t.value;
  else if (t.id === 'entwurf-geschlecht') S.werk.entwurf.geschlecht = t.value;
  else if (t.name === 'entwurf-anzahl') { S.werk.entwurf.anzahl = +t.value; zeichne(); }
  else if (t.dataset.werkVariante) S.werk.variante[t.dataset.werkVariante] = t.value;
});

document.addEventListener('input', (e) => {
  const id = e.target.id;
  if (id === 'gen-topic') S.gen.topic = e.target.value;
  else if (id === 'gen-ziel') S.gen.ziel = e.target.value;
  else if (e.target.dataset.char && S.chars.edit) {
    const pfad = e.target.dataset.char, f = S.chars.edit.f;
    charSetze(f, pfad, pfad === 'cloud_rate' ? +e.target.value : e.target.value);
    if (pfad === 'cloud_voice') $('#char-grammatik').textContent = charGrammatik(f.cloud_voice);
    if (pfad === 'humor_art') $('#char-stufe-humor').textContent = charStufe('humor', f);
  }
  else if (id === 'lesen-text') { lesenStand().text = e.target.value; const z = $('#lesen-zahl'); if (z) z.textContent = lesenSchaetzung(); }
  else if (id === 'lesen-titel') lesenStand().titel = e.target.value;
  else if (id === 'lesen-stil') lesenStand().stil = e.target.value;
  else if (id === 'klon-name') S.werk.klon.name = e.target.value;
  else if (id === 'klon-wortlaut') S.werk.klon.wortlaut = e.target.value;
  else if (id === 'entwurf-beschreibung') S.werk.entwurf.beschreibung = e.target.value;
  else if (e.target.dataset.entwurfName !== undefined) S.werk.entwuerfe[+e.target.dataset.entwurfName].name = e.target.value;
  else if (e.target.dataset.feinStimme !== undefined && S.fein) { const i = +e.target.dataset.feinStimme, a = S.fein.abschnitte[i]; a.stimme = e.target.value; $(`#fein-check-${i}`).innerHTML = feinZeile(a, i); feinKnoepfe(); }
  else if (e.target.dataset.feinRegie !== undefined && S.fein) S.fein.abschnitte[+e.target.dataset.feinRegie].regie = e.target.value;
});
// Tags landen im zuletzt benutzten Abschnitt an der Schreibmarke
let feinFeld = null;
const merkeFeinFeld = (e) => { if (e.target.dataset && e.target.dataset.feinStimme !== undefined) feinFeld = e.target; };
['focusin', 'pointerdown', 'keyup', 'select'].forEach((ev) => document.addEventListener(ev, merkeFeinFeld));
document.addEventListener('toggle', (e) => { if (e.target.id === 'mehr') S.mehr = e.target.open; }, true);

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
    } else if (f.dataset.form === 'zugang') {
      const feld = $('input', f);
      await api('/api/zugang/schluessel', { json: { dienst: f.dataset.dienst, schluessel: feld.value.trim() } });
      feld.value = '';
      await ladeStatus(); zeichne(); sag('Schlüssel im Schlüsselbund hinterlegt.');
    } else if (f.dataset.form === 'schluessel') {
      await stelleEin({ keychain_service: $('#sys-dienst').value.trim(), dashscope_keychain_service: $('#sys-dienst-cloud').value.trim() }, 'Einträge übernommen.'); zeichne();
    }
  } catch (err) { fehler(err); }
  knopf.disabled = false;
});

document.addEventListener('keydown', (e) => {
  if (e.target.matches('input, textarea, select') || e.metaKey || e.ctrlKey || e.altKey || !$('#dialog').hidden) return;
  const view = { 1: 'kontext', 2: 'generator', 3: 'archiv', 4: 'player', 5: 'system', 6: 'stimmen', 7: 'charaktere' }[e.key];
  if (view) { zeige(view); return; }
  if (e.key === ' ' && S.view === 'player' && S.ep && S.ep.audio && !e.target.closest('button')) { e.preventDefault(); const a = audio(); if (a.paused) AKTION.start(); else a.pause(); }
  if ((e.key === 'Enter' || e.key === ' ') && e.target.id === 'abwurf') { e.preventDefault(); AKTION.dateien(); }
  if ((e.key === 'Enter' || e.key === ' ') && e.target.id === 'klon-abwurf') { e.preventDefault(); AKTION['werk-datei'](); }
});

// Dateien irgendwo aufs Fenster ziehen
let zieh = 0;
const hatDateien = (e) => e.dataTransfer && [...e.dataTransfer.types].includes('Files');
// In der Stimmen-Werkstatt gehen abgelegte Dateien in die Klonprobe, sonst in die Kontexte
const abwurf = () => $('#abwurf') || $('#klon-abwurf');
document.addEventListener('dragenter', (e) => { if (!hatDateien(e)) return; e.preventDefault(); zieh++; if (S.view !== 'kontext' && S.view !== 'stimmen') zeige('kontext'); const a = abwurf(); if (a) a.classList.add('abwurf--aktiv'); });
document.addEventListener('dragover', (e) => { if (hatDateien(e)) e.preventDefault(); });
document.addEventListener('dragleave', (e) => { if (!hatDateien(e)) return; zieh = Math.max(0, zieh - 1); if (!zieh) { const a = abwurf(); if (a) a.classList.remove('abwurf--aktiv'); } });
document.addEventListener('drop', (e) => { if (!hatDateien(e)) return; e.preventDefault(); zieh = 0; const a = abwurf(); if (a) a.classList.remove('abwurf--aktiv'); if (S.view === 'stimmen') pruefeAufnahmen(e.dataTransfer.files); else ladeDateien(e.dataTransfer.files); });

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
    api('/api/formats').then((f) => { S.formats = f; }), api('/api/settings').then((s) => { S.settings = s; }), api('/api/voices').then((v) => { S.voices = v; }), ladeCharaktere(),
    api('/api/jobs/active').then((j) => { if (j) beobachte(j); })]).catch(fehler);

  if (!ruhig) for (const z of zeilen) { if (weg) break; text.textContent += z + '\n'; await new Promise((r) => setTimeout(r, 150)); }
  await daten;
  // Wer zuletzt mit zwei Figuren gearbeitet hat, findet sie im Generator wieder vor
  const zuletzt = (S.settings && S.settings.charaktere_zuletzt) || [];
  if (zuletzt.length === 2 && zuletzt[0] !== zuletzt[1] && zuletzt.every(figur)) { S.gen.figuren = [...zuletzt]; S.gen.wer = 'figuren'; }
  // Direktlink: …/#player=<id> öffnet eine Sendung, …/#archiv einen Bereich
  const ziel = decodeURIComponent(location.hash.slice(1));
  if (ziel.startsWith('player=')) await ladeEpisode(ziel.slice(7));
  else if (['kontext', 'generator', 'archiv', 'system', 'stimmen', 'charaktere'].includes(ziel)) zeige(ziel);
  else if (S.job && !nebenbei(S.job)) zeige('generator');
  else if (S.status && S.status.einrichtung_noetig) zeige('system');
  else zeige(S.contexts.length || !S.podcasts.length ? 'kontext' : 'archiv');
  setTimeout(schluss, ruhig ? 0 : 250);
}
hochfahren();
})();
