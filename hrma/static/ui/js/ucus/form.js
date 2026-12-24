/* Araç ve fırlatma girdileri. Alan düğümleri eski panelindir (kose.js): bu
   dosya yalnız yerleştirir, etiketini ve birimini yazar. Kimlik, varsayılan,
   adım ve olaylar değişmez; istek gövdesi aynı düğümlerden kurulur. */
import { $, $$, T, TF, esc, IK, nf, say, pencere } from '../cekirdek.js';
import * as K from './kose.js';

const GRUP = {
  govde: ['sd_body_d', 'sd_body_l', 'sd_nose_l', 'sd_nose_type'],
  kanat: ['sd_fin_count', 'sd_fin_root', 'sd_fin_tip', 'sd_fin_span', 'sd_fin_sweep', 'sd_fin_pos'],
  kutle: ['sd_payload_m', 'sd_payload_x', 'sd_dry_m', 'sd_prop_m'],
  parasut: ['parachute_area', 'parachute_cd', 'parachute_deploy_delay'],
  firlatma: ['sd_elev', 'sd_azimuth', 'sd_rail', 'sd_wind', 'sd_wind_dir', 'sd_cd0'],
  itki: ['sd_thrust_src', 'sd_motor_select', 'sd_thrust', 'sd_burn'],
  tank: ['sd_clk_yer', 'sd_clk_sira', 'sd_clk_x_oksitleyici', 'sd_clk_x_yakit', 'sd_clk_x_n2o'],
  yorunge: ['traj_initial_mass', 'traj_final_mass', 'initial_mass', 'final_mass', 'traj_drag_coeff', 'drag_coefficient', 'traj_ref_area', 'reference_area', 'traj_burn_time', 'launch_angle', 'traj_alt_start', 'traj_alt_end', 'traj_points', 'wind_speed', 'wind_direction']
};
const ACIK = new Set(['govde', 'kanat', 'kutle', 'firlatma']);
let kap = null, TANIM = {}, degisti = () => {};

/* "Ad (birim) — açıklama" → ad, birim, kuyruk */
const BIRIMDIR = /^(m|mm|kg|N|s|m\/s|K|%|bar|m2|m²|mm²|degrees|derece|°.*|m, .*|[^,]*, m)$/;
export function etiketBol(m) { const s = String(m || '').replace(/\s+/g, ' ').trim(), r = /^(.*?)\s*\(([^()]{1,16})\)\s*(?:[—–-]\s*(.*))?$/.exec(s); return !r ? { ad: s, birim: '', kuyruk: '' } : { ad: r[1], birim: BIRIMDIR.test(r[2]) ? r[2] : '', kuyruk: [BIRIMDIR.test(r[2]) ? '' : r[2], r[3] || ''].filter(Boolean).join('. ') }; }
const BIRIM = { 'm, from nose': 'm', 'burundan, m': 'm', 'm, burundan': 'm',  m2: 'm²', degrees: '°', derece: '°', '° from N': '°', '° kuzeyden': '°', "° N'den": '°' };
function tanimlar() {
  TANIM = {}; K.alanTanimlari().forEach(f => { TANIM[f.alan] = { etiket: f.etiket, ipucu: f.ipucu }; });
  TANIM[K.SAHA] = { etiket: { anahtar: 'ui.uc.al.uc_saha_m', metin: '' }, ipucu: { anahtar: 'ui.uc.sahaIpucu', metin: '' } };
  TANIM[GOVDE] = { etiket: { anahtar: 'arac.airframeMass', metin: 'Airframe mass (kg)' }, ipucu: { anahtar: 'arac.airframeMassTip', metin: '' } };
  $$('label[for]', K.kap()).forEach(l => { const s = $$('span[data-i18n]', l), t = s.find(e => e.classList.contains('tooltip-text')) || l.parentNode.querySelector('.tooltip-text[data-i18n],.ad-help-text[data-i18n]'), a = s.filter(e => e !== t); if (!a.length) return; TANIM[l.htmlFor] = { cok: a.map(e => ({ anahtar: e.dataset.i18n, metin: e.textContent })), ipucu: t ? { anahtar: t.dataset.i18n, metin: t.textContent } : null }; });
}
const metni = s => s ? T(s.anahtar, s.metin) : '';
/* gövde kütlesi: eski panelde yoktur, kuru kütleden motorun payı düşülerek kurulur (kose.js) */
const GOVDE = 'uc_govde_m';
function govdeSatiri() {
  const d = document.createElement('div'); d.className = 'al uc-govde'; d.dataset.alan = GOVDE; d.innerHTML = `<label for="${GOVDE}"></label><span class="k"><input type="number" id="${GOVDE}" min="0" step="0.1"><i></i></span>`; const e = $('input', d); e.addEventListener('input', () => { const v = parseFloat(e.value); K.govdeYaz(Number.isFinite(v) && v > 0 ? v : 0); }); return d;
}
/* fırlatma yerinin yüksekliği: eski panelde yoktur (kose.js istek gövdesine ekler) */
function sahaSatiri() {
  const d = document.createElement('div'); d.className = 'al'; d.dataset.alan = K.SAHA; d.innerHTML = `<label for="${K.SAHA}"></label><span class="k"><input type="number" id="${K.SAHA}" min="${K.SAHA_SINIR[0]}" max="${K.SAHA_SINIR[1]}" step="10"><i></i></span>`; $('input', d).value = String(K.sahaBasta()); return d;
}
const KD = { tank_structure: 'tank', reserve_propellant: 'yedek' };
function dokumYaz() {
  const e = $('.uc-kd', kap), g = $('#' + GOVDE, kap); if (!e) return; const D = K.kutleDokumu(), v = K.govdeKutlesi(); $('.uc-govde', kap).hidden = K.bilesenKipi(); if (g && document.activeElement !== g) g.value = v > 0 ? String(+v.toFixed(2)) : ''; g.placeholder = T('arac.notEntered');
  e.hidden = !D; if (!D) return; const kg = x => x === null ? T('arac.notEntered') : nf(x, 2) + ' kg', sat = [...D.satir.map(([k, m]) => [T('ui.uc.kd.' + (KD[k] || k)), m < 0 ? TF('ui.uc.kd.eksik', { m: nf(-m, 2) }) : kg(m), k === 'govde' && (D.yalniz || D.eksi) ? 'uy' : '']), [T('ui.uc.kd.kuru'), kg(D.kuru), 'top'], [T('ui.uc.kd.itici'), kg(D.itici), ''], [T('ui.uc.kd.kalkis'), kg(D.kalkis), 'top']];
  e.innerHTML = sat.map(([a, b, c]) => `<div${c ? ` class="${c}"` : ''}><dt>${esc(a)}</dt><dd>${esc(b)}</dd></div>`).join(''); const n = $('.uc-kn', kap); n.textContent = D.eksi ? TF('arac.belowEngine', { d: nf(D.kuru, 2), m: nf(D.motorKuru, 2) }) : D.yalniz ? T('ui.uc.kd.yalniz') : ''; n.hidden = !n.textContent;
}
export function alanAdi(id) { const t = TANIM[id]; if (!t) return id; return etiketBol(t.cok ? t.cok.map(metni).join(', ') : metni(t.etiket)); }

function satir(id) {
  const e = K.eskiOge(id); if (!e) return null; const d = document.createElement('div'), s = e.tagName === 'SELECT'; d.className = 'al' + (s ? ' gen' : ''); d.dataset.alan = id; const l = document.createElement('label'); l.htmlFor = id; const k = document.createElement('span'); k.className = 'k'; const b = document.createElement('i');
  ['style', 'data-i18n-title'].forEach(a => e.removeAttribute(a)); k.append(e, b); d.append(l, k); return d;
}
function etiketle(d) { const id = d.dataset.alan, a = alanAdi(id), l = $('label', d), b = $('.k>i', d), t = TANIM[id] || {}; l.textContent = T('ui.uc.al.' + id, a.ad) === 'ui.uc.al.' + id ? a.ad : T('ui.uc.al.' + id, a.ad); const br = id === K.SAHA ? 'm' : BIRIM[a.birim] || a.birim; b.textContent = br; b.hidden = !br; const ip = [a.kuyruk, metni(t.ipucu)].filter(Boolean).join('. '); if (ip) l.title = ip; else l.removeAttribute('title'); const e = $('input,select', d); if (e) { if (ip) e.title = ip; if (e.type === 'number' && e.disabled) d.classList.add('kilit'); } }

const OZET = {
  govde: () => { const d = K.alan('sd_body_d'), l = K.alan('sd_body_l'); return say(d) && say(l) ? `Ø${nf(d * 1000)} × ${nf(l * 1000)}` : ''; },
  kanat: () => { const n = K.eskiOge('sd_fin_count').value, s = K.alan('sd_fin_span'); return say(s) ? `${n} × ${nf(s * 1000)} mm` : `${n}, ${T('ui.uc.kural')}`; },
  kutle: () => { const d = K.alan('sd_dry_m'), p = K.alan('sd_prop_m'); return say(d) && say(p) ? nf(d + p + K.kalanItici() + (K.bilesenKipi() ? 0 : K.alan('sd_payload_m') || 0), 1) + ' kg' : ''; },
  parasut: () => { const a = K.alan('parachute_area'); return say(a) ? nf(a, a % 1 ? 2 : 0) + ' m²' : T('ui.uc.yok'); },
  firlatma: () => { const e = K.alan('sd_elev'), w = K.alan('sd_wind'); return say(e) && say(w) ? `${nf(e, e % 1 ? 1 : 0)}°, ${nf(w, w % 1 ? 1 : 0)} m/s` + (K.saha() > 0 ? `, ${nf(K.saha())} m` : '') : ''; },
  itki: () => { const s = K.eskiOge('sd_thrust_src').value, c = K.eskiOge('sd_use_curve'); return s === 'imported' ? T('ui.uc.dosya') : c && !c.checked ? T('ui.uc.elle') : T('ui.uc.motor'); },
  tank: () => { const y = K.eskiOge('sd_clk_yer'); if (!y) return ''; const s = K.eskiOge('sd_clk_sira'); return y.value === 'istasyon' ? T('ui.uc.istasyon') : s && s.value ? T('ui.uc.dizili') : T('ui.uc.yok'); },
  yorunge: () => K.duzlemselFark().length ? T('ui.uc.farkli') : T('ui.uc.ayniArac')
};
export function ozetle() { if (!kap) return; dokumYaz(); $$('.gr', kap).forEach(g => { let m = ''; try { m = OZET[g.dataset.g](); } catch (e) { m = ''; } const e = $('button em', g); e.textContent = m; e.title = m; }); gorunur(); const fm = farkMetni(), fe = $('.uc-fark', kap); if (fe) { fe.textContent = fm; fe.hidden = !fm; $('.uc-esle', kap).hidden = !fm; } const h = $('.uc-ret', kap), m = K.eskiOge('sd_errors'), t = m && m.style.display !== 'none' ? m.textContent.trim() : ''; h.hidden = !t; h.textContent = t; }
/* düzlemsel uçuşun aracı ekrandakinden ayrıldıysa iki değer yan yana */
const FB = { ilk: v => nf(v, 1) + ' kg', cd: v => nf(v, 2), alan: v => nf(v, 4) + ' m²' };
export const farkMetni = () => { const l = K.duzlemselFark(); return l.length ? TF('ui.uc.farkMetin', { liste: l.map(q => TF('ui.uc.fark.' + q.k, { a: FB[q.k](q.duz), b: FB[q.k](q.arac) })).join(', ') }) : ''; };
/* eski panelin görünürlük kuralları: kaynak ve kip seçimine bağlı alanlar */
function gorunur() {
  GRUP.yorunge.forEach(i => { const e = K.eskiOge(i), d = e && e.closest('.al'); if (d && !e.disabled) { const kl = K.eslikVar() && ['traj_initial_mass', 'traj_final_mass', 'initial_mass', 'final_mass', 'traj_drag_coeff', 'drag_coefficient', 'traj_ref_area', 'reference_area', 'launch_angle', 'wind_speed', 'traj_alt_start'].includes(i) && !(i === 'wind_speed' && e.dataset.kati); d.classList.toggle('kilit', kl); if (i !== 'initial_mass') e.readOnly = kl; } });
  const G = (id, v) => { const d = $(`[data-alan="${id}"]`, kap); if (d) d.hidden = !v; }, src = K.eskiOge('sd_thrust_src').value, c = K.eskiOge('sd_use_curve'), elle = src !== 'imported' && c && !c.checked, ms = K.eskiOge('sd_motor_select'), ist = (K.eskiOge('sd_clk_yer') || {}).value === 'istasyon';
  G('sd_motor_select', src === 'imported' && ms.options.length > 1); G('sd_thrust', src !== 'imported'); G('sd_burn', src !== 'imported'); ['sd_thrust', 'sd_burn'].forEach(i => { const e = K.eskiOge(i); e.closest('.al').classList.toggle('kilit', !elle); }); G('sd_clk_sira', !ist); ['oksitleyici', 'yakit', 'n2o'].forEach(t => G('sd_clk_x_' + t, ist));
  const b = K.bilesenKipi(); $$('.uc-kip button', kap).forEach(x => x.setAttribute('aria-pressed', String((x.dataset.kip === 'component') === b))); const tb = $('.uc-tablo', kap); if (tb) tb.hidden = !b; const dm = $('.uc-dosya', kap); if (dm) dm.hidden = src !== 'imported'; const st = $('.uc-dosya-ad', kap), sm = K.eskiOge('sd_motor_status'); if (st && sm) { st.textContent = sm.textContent; st.hidden = src !== 'imported' || !sm.textContent; }
}
/* bileşen tablosu: eski panelin tablosu pencerede; kapanınca evine döner */
function bilesenler() { const w = K.eskiOge('sd_comp_wrap'), ev = w.parentNode; const g = document.createElement('div'); g.className = 'uc-bil'; g.append(w); window.I18N.applyTo && window.I18N.applyTo(g); g.addEventListener('input', () => { ozetle(); degisti(); }); pencere({ baslik: T('ui.uc.bilesenler'), metin: T('ui.uc.bilesenAlt'), govde: g, dugmeler: [{ ad: T('ui.uc.tamam'), deger: true, ana: true }] }).then(() => { ev.append(w); ozetle(); degisti(); }); const d = g.closest('dialog'); if (d) d.classList.add('uc-genis'); }

export function kur(el, onDegisti) {
  kap = el; degisti = onDegisti; tanimlar(); el.innerHTML = '';
  Object.entries(GRUP).forEach(([g, l]) => {
    const s = l.map(satir).filter(Boolean); if (!s.length) return; const d = document.createElement('section'); d.className = 'gr'; d.dataset.g = g; const a = ACIK.has(g); d.innerHTML = `<button type="button" aria-expanded="${a}">${IK.ac}<span></span><em></em></button><div class="ic" ${a ? '' : 'hidden'}></div>`; const ic = $('.ic', d);
    if (g === 'kutle') { const h = document.createElement('div'); h.className = 'hap uc-kip'; h.setAttribute('role', 'group'); h.innerHTML = '<button type="button" data-kip="simple"></button><button type="button" data-kip="component"></button>'; h.onclick = e => { const b = e.target.closest('button'); if (!b) return; const r = document.querySelector(`input[name=sd_mass_mode][value=${b.dataset.kip}]`); r.checked = true; r.dispatchEvent(new Event('change', { bubbles: true })); ozetle(); degisti(); }; const t = document.createElement('button'); t.type = 'button'; t.className = 'dug uc-tablo'; t.onclick = bilesenler; const o = document.createElement('dl'), n = document.createElement('p'); o.className = 'uc-kd'; n.className = 'acikla uc-kn'; n.hidden = true; $('input', s[2]).readOnly = true; s[2].classList.add('kilit'); ic.append(h, govdeSatiri(), ...s, o, n, t); }
    else if (g === 'itki') { const c = K.eskiOge('sd_use_curve'), y = []; if (c) { const w = document.createElement('label'); w.className = 'uc-kut'; const p = document.createElement('span'); c.removeAttribute('style'); w.append(c, p); y.push(w); } const f = document.createElement('label'); f.className = 'dug uc-dosya'; const fe = K.eskiOge('sd_motor_file'); fe.removeAttribute('style'); fe.className = 'gizli'; const fs = document.createElement('span'); f.append(fe, fs); const n = document.createElement('p'); n.className = 'acikla uc-dosya-ad'; ic.append(s[0], ...y, f, n, ...s.slice(1)); }
    else ic.append(...(g === 'firlatma' ? [sahaSatiri()] : []), ...s);
    if (g === 'yorunge' || g === 'tank') { const p = document.createElement('p'); p.className = 'acikla'; p.dataset.m = 'ui.uc.g.' + g + 'Not'; ic.append(p); if (g === 'yorunge') { const f = document.createElement('p'), b = document.createElement('button'); f.className = 'acikla uc-fark'; b.type = 'button'; b.className = 'dug uc-esle'; b.onclick = () => { K.duzlemseliEsle(); ozetle(); degisti(); }; const w = document.createElement('label'), c = document.createElement('input'), t = document.createElement('span'); w.className = 'uc-kut uc-ayni'; c.type = 'checkbox'; c.checked = K.eslikVar(); c.onchange = () => K.eslik(c.checked); w.append(c, t); ic.prepend(w); ic.append(f, b); } } el.append(d);
  });
  const r = document.createElement('p'); r.className = 'uc-ret'; r.hidden = true; r.setAttribute('role', 'alert'); el.append(r); yaz();
  el.addEventListener('click', e => { const b = e.target.closest('.gr>button'); if (!b) return; const a = b.getAttribute('aria-expanded') !== 'true'; b.setAttribute('aria-expanded', a); b.nextElementSibling.hidden = !a; });
  ['input', 'change'].forEach(t => el.addEventListener(t, e => { if (!e.target.closest('[data-g=yorunge]')) K.esliGuncelle(); setTimeout(() => { ozetle(); degisti(); }, 0); }));
}
export function yaz() {
  if (!kap) return; tanimlarYenile(); $$('.gr', kap).forEach(g => { $('button span', g).textContent = T('ui.uc.g.' + g.dataset.g); }); $$('.al', kap).forEach(etiketle); $$('[data-m]', kap).forEach(e => { e.textContent = T(e.dataset.m); });
  const m = (s, k) => { const e = $(s, kap); if (e) e.textContent = T(k); }; $$('option', kap).forEach(o => { const e = o.parentNode, k = 'ui.uc.op.' + e.id + '.' + (o.value.replace(/\W/g, '_') || 'yok'); if (window.I18N.has(k)) { o.removeAttribute('data-i18n'); o.textContent = T(k); } });
  m('.uc-kip [data-kip=simple]', 'ui.uc.kipBasit'); m('.uc-kip [data-kip=component]', 'ui.uc.kipBilesen'); m('.uc-tablo', 'ui.uc.tabloAc'); m('.uc-kut span', 'ui.uc.motorItkisi'); m('.uc-dosya span', 'ui.uc.dosyaSec'); m('.uc-esle', 'ui.uc.esle'); m('.uc-ayni span', 'ui.uc.ayniUcsun'); const fp = K.eskiOge('sd_fin_pos'); if (fp) fp.placeholder = T('ui.uc.kuyrukta'); ['sd_fin_root', 'sd_fin_tip', 'sd_fin_span', 'sd_fin_sweep'].forEach(i => { const e = K.eskiOge(i); if (e) e.placeholder = T('ui.uc.kural'); }); $$('select', kap).forEach(s => $$('option[data-i18n]', s).forEach(o => { o.textContent = T(o.dataset.i18n, o.textContent); })); ozetle();
}
const tanimlarYenile = () => { const e = Object.assign({}, TANIM); tanimlar(); TANIM = Object.assign(e, TANIM); };
export function odakla(id) { const e = K.eskiOge(id); if (!e) return; const g = e.closest('.gr'); if (g) { const b = $('button', g); if (b.getAttribute('aria-expanded') !== 'true') b.click(); } e.focus(); e.scrollIntoView({ block: 'center' }); }
export { esc, TF };
