/* Gereksinim formu. Eksik alan için sayı varsayılmaz: sunucu alanın adıyla
   reddeder, ret burada o alanın altında yazar. Bantlar, sınıflar ve iticiler
   /api/tasarim-uzayi/secenekler yanıtından gelir.
   k: ekran birimi × k = gövdedeki SI birimi. */
import { $, $$, T, TF, nfs, esc, IK, hap, hapBagla } from '../cekirdek.js';
import { SINIF, itici, isaret } from './adlar.js';

const DOGRUDAN = [['thrust_n', 'N', 1], ['burn_time_s', 's', 1], ['total_impulse_ns', 'N·s', 1]];
const GOREV = [['payload_kg', 'kg', 1], ['apogee_m', 'm', 1], ['airframe_dry_mass_kg', 'kg', 1], ['body_diameter_m', 'mm', 1e-3], ['drag_coefficient', '', 1], ['launch_elevation_deg', '°', 1], ['launch_altitude_m', 'm', 1], ['rail_length_m', 'm', 1], ['min_liftoff_thrust_to_weight', '', 1], ['max_liftoff_thrust_to_weight', '', 1]];
const SINIR = [['max_outer_diameter_m', 'mm', 1e-3], ['max_length_m', 'm', 1], ['max_dry_mass_kg', 'kg', 1], ['max_loaded_mass_kg', 'kg', 1]];
const ORTAK = [['ambient_pressure_bar', 'bar', 1], ['safety_factor', '', 1], ['liquid_combustion_efficiency_pct', '%', 1]];
const HEPSI = [...DOGRUDAN, ...GOREV, ...SINIR, ...ORTAK];
const DENIZ_BAR = 1.01325;   /* ISA 1976 deniz seviyesi; yalnız bu düğmenin yazdığı değer */
let S = null, D = { kip: 'dogrudan', ortam: 'deniz' };

const el = a => document.getElementById('tu-' + a);
const bant = a => { const b = { safety_factor: S.safety_factor_band, ambient_pressure_bar: S.ambient_pressure_band_bar, liquid_combustion_efficiency_pct: S.combustion_efficiency_band_pct }[a] || S.mission_bands[a]; return b || null; };
const alan = ([a, birim, k]) => { const b = bant(a), yer = b ? `${nfs(b[0] / k)} – ${nfs(b[1] / k)}` : ''; return `<div class="tal" data-al="${a}"><label for="tu-${a}">${esc(T('ui.tu.f.' + a))}</label><span class="tk"><input type="number" step="any" id="tu-${a}" autocomplete="off" placeholder="${esc(yer)}">${birim ? `<i>${esc(birim)}</i>` : ''}</span></div>`; };

export function html(s) {
  S = s; const kipler = { dogrudan: T('ui.tu.kip.dogrudan'), gorev: T('ui.tu.kip.gorev') }, ort = { deniz: T('ui.tu.ortam.deniz'), vakum: T('ui.tu.ortam.vakum'), basinc: T('ui.tu.ortam.basinc') };
  return `<form id="tuForm" novalidate><h2>${esc(T('ui.tu.gereksinim'))}</h2>
<div id="tuKip">${hap(kipler, D.kip, T('ui.tu.gereksinim'))}</div>
<div class="tgrup" data-kip="dogrudan"><p class="acikla">${esc(T('ui.tu.ikisi'))}</p>${DOGRUDAN.map(alan).join('')}</div>
<div class="tgrup" data-kip="gorev"><p class="acikla">${esc(T('ui.tu.gorevNot'))}</p>${GOREV.map(alan).join('')}</div>
<h3>${esc(T('ui.tu.kosul'))}</h3><div id="tuOrtam">${hap(ort, D.ortam, T('ui.tu.ortamAd'))}</div><div class="tgrup">${ORTAK.map(alan).join('')}</div>
<h3>${esc(T('ui.tu.siniflar'))}</h3><div class="tsec" id="tu-motor_classes" data-al="motor_classes">${s.motor_classes.map(c => `<label><input type="checkbox" name="sinif" value="${c}" checked>${isaret(c)}${esc(SINIF(c))}</label>`).join('')}</div>
<details class="tac"><summary>${IK.ac}<span>${esc(T('ui.tu.iticiler'))}</span><em id="tuItSay"></em></summary><div class="tsec ince" data-al="propellants">${Object.entries(s.propellants).map(([p, c]) => `<label data-sinif="${c}"><input type="checkbox" name="itici" value="${p}" checked>${esc(itici(p))}</label>`).join('')}</div></details>
<details class="tac"><summary>${IK.ac}<span>${esc(T('ui.tu.sinirlar'))}</span><em>${esc(T('ui.tu.istegeBagli'))}</em></summary><div class="tgrup">${SINIR.map(alan).join('')}</div></details>
<div class="tret" id="tuRet" role="alert" hidden></div>
<button type="submit" class="dug ana" id="tuAra">${esc(T('ui.tu.ara'))}</button><p class="acikla">${esc(T('ui.tu.araNot'))}</p></form>`;
}

function gorunur() {
  $$('#tuForm [data-kip]').forEach(g => { g.hidden = g.dataset.kip !== D.kip; });
  $('[data-al=ambient_pressure_bar]').hidden = D.ortam !== 'basinc';
  const sinif = seciliSinif(); $('[data-al=liquid_combustion_efficiency_pct]').hidden = !sinif.includes('liquid');
  $$('#tuForm [data-sinif]').forEach(l => { l.hidden = !sinif.includes(l.dataset.sinif); });
  const g = $$('#tuForm [data-sinif]:not([hidden]) input'); $('#tuItSay').textContent = `${g.filter(i => i.checked).length} / ${g.length}`;
}
const seciliSinif = () => $$('#tuForm [name=sinif]:checked').map(i => i.value);

export function bagla(gonder) {
  $$('#tuForm .hap button').forEach(b => { b.type = 'button'; });   /* form içindeki türsüz düğme gönderir: seçim aramayı başlatırdı */
  hapBagla($('#tuKip'), k => { D.kip = k; gorunur(); temizle(); }); hapBagla($('#tuOrtam'), k => { D.ortam = k; gorunur(); temizle(); });
  /* emniyet katsayısı üç motor formundaki değerle açılır; kullanıcı görür ve değiştirir */
  if (S.safety_factor_default && !el('safety_factor').value) el('safety_factor').value = String(S.safety_factor_default);
  $('#tuForm').addEventListener('change', gorunur); $('#tuForm').addEventListener('submit', e => { e.preventDefault(); temizle(); gonder(govde()); });
  gorunur();
}
/* Gövde: yalnız doldurulan alanlar. Boş alan gönderilmez, yerine sayı konmaz. */
export function govde() {
  const o = {}, yaz = (h, l) => l.forEach(([a, , k]) => { const e = el(a), t = e.value.trim(); if (t !== '' && !e.closest('[hidden]')) h[a] = +(+t * k).toPrecision(12); });
  if (D.kip === 'gorev') { o.mission = {}; yaz(o.mission, GOREV); } else yaz(o, DOGRUDAN);
  yaz(o, SINIR); yaz(o, ORTAK); if (D.ortam === 'deniz') o.ambient_pressure_bar = DENIZ_BAR; if (D.ortam === 'vakum') o.ambient_pressure_bar = 0;
  o.motor_classes = seciliSinif(); const g = $$('#tuForm [data-sinif]:not([hidden]) input'), s = g.filter(i => i.checked); o.propellants = s.length && s.length === g.length ? 'any' : s.map(i => i.value);
  return o;
}
/* Biten işin gereksinimi forma geri yazılır (sayfa yenilenince) */
export function yaz(q) {
  D.kip = q.mission ? 'gorev' : 'dogrudan'; const p = q.ambient_pressure_bar; D.ortam = p === undefined || Math.abs(p - DENIZ_BAR) < 5e-5 ? 'deniz' : p === 0 ? 'vakum' : 'basinc';
  const kaynak = Object.assign({}, q, q.mission || {}); HEPSI.forEach(([a, , k]) => { const v = kaynak[a]; el(a).value = typeof v === 'number' ? String(+(v / k).toPrecision(12)) : ''; });
  $$('#tuForm [name=sinif]').forEach(i => { i.checked = q.motor_classes.includes(i.value); }); $$('#tuForm [name=itici]').forEach(i => { i.checked = q.propellants === 'any' || q.propellants.includes(i.value); });
  $$('#tuKip button').forEach(b => b.setAttribute('aria-pressed', b.dataset.k === D.kip)); $$('#tuOrtam button').forEach(b => b.setAttribute('aria-pressed', b.dataset.k === D.ortam)); gorunur();
}
export function temizle() { $$('#tuForm .tht').forEach(e => e.remove()); $$('#tuForm .hatali').forEach(e => e.classList.remove('hatali')); $$('#tuForm [aria-invalid]').forEach(e => e.removeAttribute('aria-invalid')); $('#tuRet').hidden = true; }

const alanAdi = a => window.I18N.has('ui.tu.f.' + a) ? T('ui.tu.f.' + a) : a;
function neden(p) {
  const a = p.field.replace(/^mission\./, ''), k = (HEPSI.find(x => x[0] === a) || [0, 0, 1])[2];
  if (p.band && p.motor_class) return TF('ui.tu.r.sinifBandi', { sinif: T({ hybrid: 'ui.hibrit', solid: 'ui.kati', liquid: 'ui.sivi' }[p.motor_class]), alt: nfs(p.band[0] / k), ust: nfs(p.band[1] / k) });
  if (p.band) return TF('ui.tu.r.out_of_band', { alt: nfs(p.band[0] / k), ust: nfs(p.band[1] / k) });
  if (p.conflicts_with) return TF('ui.tu.r.contradicts', { ad: p.conflicts_with.map(x => alanAdi(x.replace(/^mission\./, ''))).join(', ') });
  if (['thrust_n', 'burn_time_s', 'total_impulse_ns'].includes(a) && p.reason === 'missing_required') return T('ui.tu.r.ikisi');
  return window.I18N.has('ui.tu.r.' + p.reason) ? T('ui.tu.r.' + p.reason) : p.reason;
}
export function ret(sorunlar) {
  let ilk = null; const yersiz = [];
  sorunlar.forEach(p => { const a = p.field.replace(/^mission\./, ''), g = $(`#tuForm [data-al="${a}"]`); if (!g || g.closest('[hidden]')) { yersiz.push(`${alanAdi(a)}: ${neden(p)}`); return; } const d = g.closest('details'); if (d) d.open = true; g.classList.add('hatali'); const i = $('input', g); i.setAttribute('aria-invalid', 'true'); const s = document.createElement('small'); s.className = 'tht'; s.textContent = neden(p); g.append(s); ilk = ilk || i; });
  if (yersiz.length) genelRet(yersiz.join(' ')); if (ilk) ilk.focus();
}
export function genelRet(m) { const r = $('#tuRet'); r.textContent = m; r.hidden = false; }
export function kilitle(v) { $('#tuAra').disabled = v; $('#tuAra').textContent = v ? T('ui.tu.araniyor') : T('ui.tu.ara'); }
