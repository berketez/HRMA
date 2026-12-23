/* Analizlerin motoru: kayıtlı proje ya da son hesap.
   Proje, motorun KENDİ form modülüyle hesaplanır: form şeması (hibritte form
   düğümleri ve kuralları) o ekranın sayfasından okunur, geçici ve görünmeyen
   bir kapta kurulur, proje alanları yazılır, gövde aynı hesap ucuna gider.
   Alan, kural ve gövde burada ikinci kez yazılmaz. Sıra motor ekranlarının
   kendi sırasıdır (sivi.js, kati/kati.js, hibrit/ekran.js: projeYukle, hesapla). */
import * as P from '../proje.js';
import { T, TF, say } from '../cekirdek.js';
import { devret, oku } from './devir.js';
import { gonder, retMetni } from './kosu.js';

const SAKIN_MS = 200, FORM_SINIR_MS = 60000;
export const sonHesap = oku;
const sayfa = async u => { const r = await fetch(u); if (!r.ok) throw new Error('HTTP ' + r.status); return new DOMParser().parseFromString(await r.text(), 'text/html'); };
/* formun kendi istekleri (itici özellikleri, kataloglar) bitene kadar bekler */
function istekSayaci() { const asil = window.fetch; let acik = 0, son = performance.now(); window.fetch = (...a) => { acik++; const p = asil.apply(window, a), bit = () => { acik--; son = performance.now(); }; p.then(bit, bit); return p; };
  return { birak: () => { window.fetch = asil; }, sakin: async () => { const t0 = performance.now(); son = t0; while (acik || performance.now() - son < SAKIN_MS) { if (performance.now() - t0 > FORM_SINIR_MS) throw new Error(TF('ui.az.motorSure', { s: FORM_SINIR_MS / 1000 })); await new Promise(b => setTimeout(b, 40)); } } }; }

async function sivi(kap, alanlar, H) { const F = await import('../sivi_form.js'), d = await sayfa(P.YOL.liquid); F.formKur(kap, JSON.parse(d.getElementById('formSemasi').textContent)); F.alanlariYaz(alanlar); await H.hesap(F, '/calculate_liquid', () => {}); }
async function kati(kap, alanlar, H) { const F = await import('../kati/form.js'), d = await sayfa(P.YOL.solid); F.formKur(kap, JSON.parse(d.getElementById('formSemasi').textContent)); F.alanlariYaz(alanlar); await H.hesap(F, '/calculate_solid', y => F.geriBesle(y)); }
async function hibrit(kap, alanlar, H) {
  const d = await sayfa(P.YOL.hybrid), eski = document.importNode(d.getElementById('eskiForm'), true), ek = []; { const m = document.importNode(d.querySelector('meta[name=hrma-hybrid-input-limits]'), true); document.head.append(m); ek.push(m); } /* sınır bantları */
  kap.after(eski); /* kural betiğinin DOMContentLoaded bağları form kurulduktan sonra koşar (hibrit/ekran.js sırası) */
  const kuyruk = [], asil = document.addEventListener; document.addEventListener = function (t, f, o) { if (t === 'DOMContentLoaded') kuyruk.push(f); else asil.call(document, t, f, o); };
  try { await new Promise((ok, no) => { const s = document.createElement('script'); s.src = '/yeni/hibrit/form_kurallari.js'; s.onload = ok; s.onerror = () => no(new Error('form_kurallari.js')); document.head.append(s); ek.push(s); }); } finally { delete document.addEventListener; }
  const F = await import('../hibrit/form.js'); F.formKur(kap); const olay = new Event('DOMContentLoaded'); kuyruk.forEach(f => f.call(document, olay)); await new Promise(b => setTimeout(b, 0)); F.dilDegisti(); window.HibritProje.yukle(Object.assign({}, alanlar.__inputs, { ui_state: Object.assign({}, alanlar.__inputs.ui_state || {}, { analysis_tab: null }) }));
  await H.hesap(F, '/calculate', (y, g) => { window.currentRequest = g; window.displayCalculationResults(y); }, y => y.motor); ek.forEach(e => e.remove());
}
const KUR = { liquid: sivi, solid: kati, hybrid: hibrit };

export async function projedenHesapla(ad, sinyal, adim) {
  const k = await P.yukle(ad), b = k.project || {}, tur = b.motor_type; if (!KUR[tur]) throw new Error(T('ui.az.turBilinmiyor'));
  const dis = document.createElement('div'); dis.className = 'sol an-form-gizli'; dis.inert = true; dis.setAttribute('aria-hidden', 'true'); const kap = document.createElement('div'); kap.id = 'form'; dis.append(kap); document.body.append(dis); const sy = istekSayaci(), dilBagi = window.I18N.onChange; let kayit = null; window.I18N.onChange = () => {}; /* geçici formun dil bağı kalmaz */
  const H = { async hesap(F, uc, sonra, gecerli = () => true) { await sy.sakin(); adim('hesap'); const g = F.govde(), metin = JSON.stringify(g), r = await gonder(uc, null, sinyal, { sinir: 0, metin }); if (!r.ok || r.y.error || !gecerli(r.y)) throw new Error(TF('ui.az.motorRet', { neden: retMetni(r.y, r.kod) })); window.currentResults = r.y; sonra(r.y, g); await sy.sakin(); kayit = { tur, ad: b.name || ad, sonuc: r.y, govde: JSON.parse(JSON.stringify(F.govde())), zaman: Date.now() }; } };
  try { adim('form'); const i = b.inputs || {}; await KUR[tur](kap, Object.defineProperty(Object.assign({}, i.fields || {}), '__inputs', { value: i }), H); devret(kayit.tur, kayit.ad, kayit.govde, kayit.sonuc).catch(() => {}); return kayit; } finally { sy.birak(); window.I18N.onChange = dilBagi; dis.remove(); }
}

/* Motorun yanıtındaki sözlük: hibritte { motor: … } sarmalı */
export const motorSozlugu = k => (k.sonuc && k.sonuc.motor) || k.sonuc;
export const yol = (o, y) => y.split('.').reduce((a, k) => (a && typeof a === 'object' && k in a) ? a[k] : null, o);
export const sayi = (o, y) => { const v = yol(o, y); return say(v) ? v : null; };
