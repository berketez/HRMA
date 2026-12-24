/* Parametrik tarama, sunucu işiyle (/api/parametric-sweeps): katı, sıvı ve iki
   değişkenli hibrit. Her nokta tam motor hesabıdır; sınırı aşan, geçersiz ya
   da yakınsamayan nokta çizilmez, nedeni Ayrıntı'da yazar. Aralık önerisi
   motorun kendi değerinden türer ve değiştirilebilir. */
import { $, $$, T, TF, SRV, dil, nf, say, esc, hap, hapBagla, tost } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { okuma, renk, renkCss } from './alan.js';
import { isYurut } from './is.js';
import { gonder, retMetni } from './kosu.js';
import { devret, uygulamayaKoy } from './devir.js';
import * as Y from './esyukselti.js';
const UC = '/api/parametric-sweeps', HESAP = { solid: '/calculate_solid', liquid: '/calculate_liquid', hybrid: '/calculate' };
const AD = p => T('ui.az.tar.p.' + p, p), CA = c => T('ui.az.tar.c.' + c, c);
/* değişken: [birim, ondalık, motor sonucundaki yolu, öneri kipi] */
const D = {
  solid: { throat_diameter: ['mm', 2, 'throat_diameter'], grain_length: ['mm', 1, 'grain_length'], core_diameter: ['mm', 1, 'core_diameter'], outer_diameter: ['mm', 1, 'grain_design.outer_diameter_mm'], grain_count: ['', 0, 'grain_design.number_of_segments', 'tam'], expansion_ratio: ['', 2, 'expansion_ratio'], initial_temp: ['K', 0, null, 'K'], case_thickness: ['mm', 2, 'case_geometry.wall_thickness_mm'], chamber_pressure: ['bar', 1, 'chamber_pressure'], propellant_type: ['', 0, null, 'kat'] },
  liquid: { chamber_pressure: ['bar', 1, 'chamber_pressure'], thrust: ['N', 0, 'thrust'], mixture_ratio: ['', 2, 'mixture_ratio'], nozzle_expansion_ratio: ['', 2, 'expansion_ratio'] },
  hybrid: { of_ratio: ['', 2, 'motor.of_ratio'], chamber_pressure: ['bar', 1, 'motor.chamber_pressure'], expansion_ratio: ['', 2, 'motor.expansion_ratio'], thrust: ['N', 0, 'motor.thrust'] }
};
/* çıktı: [birim, ondalık] */
const C = {
  solid: { average_thrust_n: ['N', 0], peak_thrust_n: ['N', 0], total_impulse_ns: ['N·s', 0], peak_pressure_bar: ['bar', 1], case_safety_factor: ['', 2], isp_s: ['s', 1], burn_time_s: ['s', 2], kn_max: ['', 0], throat_heat_flux_mw: ['MW/m²', 2], loaded_mass_kg: ['kg', 2] },
  liquid: { isp_s: ['s', 1], isp_vacuum_s: ['s', 1], total_mass_flow_kg_s: ['kg/s', 3], throat_diameter_mm: ['mm', 1], exit_diameter_mm: ['mm', 1], engine_mass_kg: ['kg', 1], wall_temperature_k: ['K', 0], chamber_safety_factor: ['', 2] },
  hybrid: { isp_s: ['s', 1], total_impulse_ns: ['N·s', 0], burn_time_s: ['s', 2], throat_diameter_mm: ['mm', 1], exit_diameter_mm: ['mm', 1], propellant_mass_kg: ['kg', 2] }
};
const TABLO = { solid: ['average_thrust_n', 'peak_thrust_n', 'total_impulse_ns', 'impulse_class', 'peak_pressure_bar', 'kn_min', 'kn_max', 'burn_time_s', 'isp_s', 'case_safety_factor', 'throat_heat_flux_mw', 'loaded_mass_kg', 'throat_diameter_mm', 'expansion_ratio'] };
const EK = { kn_min: ['', 0], impulse_class: ['', 0], throat_diameter_mm: ['mm', 2], expansion_ratio: ['', 2] };
const yol = (o, y) => y ? y.split('.').reduce((a, k) => a && typeof a === 'object' ? a[k] : undefined, o) : undefined;
const simdi = (k, p) => { const [, , y, kip] = D[k.tur][p], v = y ? yol(k.sonuc, y) : k.govde && k.govde[p]; return say(v) ? v : null; };
/* aynı motorun sorusu: başka gün ya da aynı kasaya başka boğaz (parametric_solid.default_hold) */
const DONANIM = ['throat_diameter', 'initial_temp'];
const ayrik = e => e.kind !== 'number';
const barut = b => { const k = 'solid.prop.' + b; return window.I18N.has(k) ? T(k) : String(b).toUpperCase().replace(/_/g, ' '); };
const degerYaz = (y, e, v) => e.kind === 'catalog' ? barut(v) : nf(v, D[y.motor_type][e.field][1]);
const birimli = (y, e, v) => { const b = D[y.motor_type][e.field][0]; return degerYaz(y, e, v) + (b ? ' ' + b : ''); };
const kucuk = s => /^\p{Lu}\p{Ll}/u.test(s) ? s[0].toLocaleLowerCase(dil() === 'tr' ? 'tr-TR' : 'en-GB') + s.slice(1) : s;
/* neden kaydı → cümle: önce sözlük, sonra sunucunun kendi metni */
export function nedenMetni(r) {
  const p = Object.fromEntries(Object.entries(r.params || {}).map(([k, v]) => [k, say(v) ? nf(v, Math.abs(v) >= 100 ? 0 : 2) : k === 'field' && v ? AD(v) : v == null ? '–' : String(v)])), k = 'ui.az.tar.r.' + String(r.code || '').replace(/^sweep\./, '');
  if (window.I18N.has(k)) return TF(k, p); if (window.I18N.has(r.code)) return TF(r.code, p);
  return String(SRV(r.fallback || r.code)).replace(/\{(\w+)\}/g, (m, a) => a in p ? p[a] : m);
}
let cikti = {}, secili = null;

/* ---------- girdiler ---------- */
export const alanlar = (k, ek = []) => {
  const tur = k.tur, s = Object.keys(D[tur]).map(p => [p, AD(p)]), s2 = [['', T('ui.az.tar.tekli')], ...Object.keys(D[tur]).filter(p => D[tur][p][3] !== 'kat').map(p => [p, AD(p)])], o = [
    { id: 'param_type', ad: T('ui.az.tar.degisken'), ana: true, deger: s[0][0], sec: s },
    { id: 'param_start', ad: T('ui.az.tar.ilk'), ana: true, deger: '' }, { id: 'param_end', ad: T('ui.az.tar.son'), ana: true, deger: '' }, { id: 'param_steps', ad: T('ui.az.tar.adim'), ana: true, deger: '21', tam: true },
    { id: 'param2_type', ad: T('ui.az.tar.degisken2'), ana: true, deger: '', sec: s2 },
    { id: 'param2_start', ad: T('ui.az.tar.ilk2'), ana: true, deger: '' }, { id: 'param2_end', ad: T('ui.az.tar.son2'), ana: true, deger: '' }, { id: 'param2_steps', ad: T('ui.az.tar.adim2'), ana: true, deger: '9', tam: true }];
  if (tur === 'solid') o.push({ id: 'hold', ad: T('ui.az.tar.sabit'), ana: true, deger: 'hardware', ipucu: T('ui.az.tar.sabitIp'), sec: [['design_pressure', T('ui.az.tar.sabit.basinc')], ['hardware', T('ui.az.tar.sabit.donanim')]] });
  const g = k.govde || {}; o.push({ id: 'max_pressure_bar', ad: T('ui.az.tar.ustBasinc'), birim: 'bar', ipucu: T('ui.az.tar.ustBasincIp'), deger: '', yer: T('ui.az.tar.sinirYok') }, { id: 'min_safety_factor', ad: T('ui.az.tar.enAzSf'), ipucu: T('ui.az.tar.enAzSfIp'), deger: '', yer: say(g.safety_factor) ? nf(g.safety_factor, 2) : '' });
  return o.concat(ek);
};
const oner = (k, p) => { if (!p) return ['', '']; const [, d, , kip] = D[k.tur][p], v = simdi(k, p); if (kip === 'kat' || v == null) return ['', '']; const r = q => String(+q.toFixed(Math.max(d, v < 10 ? 2 : 1))); return kip === 'tam' ? ['1', String(v + 2)] : kip === 'K' ? [r(v - 20), r(v + 20)] : [r(v * .85), r(v * 1.15)]; };
export function onerilen(k, v, hangi) {
  const o = {}; if (hangi !== 'param2_type') { [o.param_start, o.param_end] = oner(k, v.param_type); if (k.tur === 'solid') o.hold = DONANIM.includes(v.param_type) ? 'hardware' : 'design_pressure'; if (v.param2_type === v.param_type || D[k.tur][v.param_type][3] === 'kat') o.param2_type = ''; }
  if (hangi === 'param2_type') { [o.param2_start, o.param2_end] = oner(k, v.param2_type); o.param_steps = v.param2_type ? '9' : '21'; if (k.tur === 'solid' && DONANIM.includes(v.param2_type)) o.hold = 'hardware'; } return o;
}
export const sakla = (k, v) => { const kat = D[k.tur][v.param_type] && D[k.tur][v.param_type][3] === 'kat', iki = !!v.param2_type; return { param_start: kat, param_end: kat, param_steps: kat, param2_type: kat, param2_start: !iki, param2_end: !iki, param2_steps: !iki, hold: v.param_type === 'chamber_pressure' || v.param2_type === 'chamber_pressure' }; };
export function govde(k, v) {
  const e = (p, a, b, n) => D[k.tur][p][3] === 'kat' ? { field: p } : { field: p, start: v[a], end: v[b], steps: Math.trunc(v[n]) }, g = { motor_type: k.tur, request: k.govde, axes: [e(v.param_type, 'param_start', 'param_end', 'param_steps')], limits: { max_pressure_bar: say(v.max_pressure_bar) ? v.max_pressure_bar : null, min_safety_factor: say(v.min_safety_factor) ? v.min_safety_factor : null } };
  if (v.param2_type) g.axes.push(e(v.param2_type, 'param2_start', 'param2_end', 'param2_steps')); if (k.tur === 'solid' && !g.axes.some(a => a.field === 'chamber_pressure')) g.hold = v.hold; return g;
}
export async function kos(k, v, h) {
  const r = await isYurut(UC, JSON.stringify(govde(k, v)), h); if (!r.ok) throw new Error(retMetni(r.y, r.kod)); const y = r.y; y.yeni = true; y.motorKaydi = k; secili = null;
  y.points.forEach(p => { if (p.outputs && say(p.outputs.throat_heat_flux_w_m2)) p.outputs.throat_heat_flux_mw = p.outputs.throat_heat_flux_w_m2 / 1e6; }); return y;
}

/* ---------- hüküm ve sayılar ---------- */
const cizilen = y => y.points.filter(p => p.drawable), Ct = y => C[y.motor_type], ck = y => { const v = Object.keys(Ct(y)).filter(c => y.points.some(p => p.drawable && say(p.outputs[c]))); if (!v.includes(cikti[y.motor_type])) cikti[y.motor_type] = v[0]; return v; };
export const yok = y => cizilen(y).length ? null : { metin: T('ui.az.tar.hicYok'), satir: [...new Set(y.points.flatMap(p => p.reasons.map(nedenMetni)))].slice(0, 6) };
const enIyi = (y, c) => cizilen(y).reduce((a, p) => say(p.outputs[c]) && (!a || p.outputs[c] > a.outputs[c]) ? p : a, null);
export function hukum(y) {
  ck(y); const c = cikti[y.motor_type], e = enIyi(y, c), [b, d] = Ct(y)[c], n = y.points.length - y.points_drawable, yer_ = y.axes.map(a => TF('ui.az.tar.deger', { p: kucuk(AD(a.field)), x: birimli(y, a, e.values[a.field]) })).join(', ');
  return { ton: n ? 'uyari' : 'bilgi', metin: TF('ui.az.tar.enYuksek', { ad: CA(c), v: nf(e.outputs[c], d) + (b ? ' ' + b : ''), yer: yer_ }) + (n ? ' ' + TF('ui.az.tar.disarida', { n: nf(n), t: nf(y.points.length) }) : '') };
}
export const alt = y => TF('ui.az.tar.alt', { n: nf(y.points.length) }) + (y.hold ? '; ' + T(y.axes.some(a => a.field === 'throat_diameter') ? y.hold === 'hardware' ? 'ui.az.tar.altKasa' : 'ui.az.tar.altKasaYeni' : y.hold === 'hardware' ? 'ui.az.tar.altDonanim' : 'ui.az.tar.altBasinc') : '');
export const ozet = y => `${y.points_drawable}/${y.points.length}`;
const sec_ = y => secili != null ? y.points[secili] : null;
export function sayilar(y) {
  const p = sec_(y) || { outputs: y.base.outputs, taban: true }, o = p.outputs; if (!o) return []; const L = y.limits, q = (c, alt, ad) => { const [b, d] = Ct(y)[c]; return { ad: ad || CA(c), v: say(o[c]) ? nf(o[c], d) : null, b, alt }; }, bas = p.taban ? T('ui.az.tar.tabanMotor') : y.axes.map(a => birimli(y, a, p.values[a.field])).join(' × ');
  if (y.motor_type === 'solid') return [q('average_thrust_n', bas), q('peak_pressure_bar', say(o.allowable_pressure_bar) ? TF('ui.az.tar.izinliBasinc', { v: nf(o.allowable_pressure_bar, 1) }) : ''), q('case_safety_factor', say(L.min_safety_factor) ? TF('ui.az.tar.enAz', { v: nf(L.min_safety_factor, 2) }) : ''), q('total_impulse_ns', o.impulse_class ? TF('ui.az.tar.sinif', { s: o.impulse_class }) : '')];
  if (y.motor_type === 'liquid') return [q('isp_s', bas), q('isp_vacuum_s'), q('throat_diameter_mm'), q('engine_mass_kg')];
  return [q('isp_s', bas), q('total_impulse_ns'), q('throat_diameter_mm'), q('propellant_mass_kg')];
}

/* ---------- çizim ---------- */
const SINIR = y => { const L = y.limits, o = [], sf = y.motor_type === 'solid' ? 'case_safety_factor' : 'chamber_safety_factor'; if (say(L.min_safety_factor)) o.push({ c: sf, en: L.min_safety_factor, ad: TF('ui.az.tar.sfSiniri', { v: nf(L.min_safety_factor, 2) }) }); if (say(L.max_pressure_bar) && y.motor_type === 'solid') o.push({ c: 'peak_pressure_bar', en: L.max_pressure_bar, ust: true, ad: TF('ui.az.tar.basincSiniri', { v: nf(L.max_pressure_bar, 1) }) }); return o; };
/* yalnız sınır aşımıyla düşen nokta: geçiş eğriden bulunur. Başka nedenle düşende (soğutma modeli dışı, ret) büyüklük sıçrar; bölge son çizilen noktada biter */
const SINIR_KODU = ['sweep.safety_factor_below_limit', 'sweep.pressure_above_limit'], yalnizSinir = p => p.outputs && p.reasons.every(r => SINIR_KODU.includes(r.code));
/* tek eksende izinli aralıklar; geçiş, sınırlanan büyüklüğün kendi eğrisinden */
export function bolgeler(y) {
  const X = y.axes[0].values, S = SINIR(y), P = y.points, gec = (i, j) => { const a = P[i], b = P[j]; let en = null; if (a.outputs && yalnizSinir(b)) S.forEach(s => { const u = a.outputs[s.c], v = b.outputs[s.c]; if (!say(u) || !say(v) || (u - s.en) * (v - s.en) >= 0) return; const t = (s.en - u) / (v - u); if (!en || t < en.t) en = { t, ad: s.ad }; }); return en ? { x: X[i] + (X[j] - X[i]) * en.t, ad: en.ad } : { x: X[i], ad: '' }; }, o = [];
  P.forEach((p, i) => { if (!p.drawable) return; const u = o[o.length - 1]; if (u && u.son === i - 1) { u.son = i; return; } o.push({ ilk: i, son: i }); }); return o.map(b => { const a = b.ilk ? gec(b.ilk, b.ilk - 1) : { x: X[0], ad: '' }, c = b.son < P.length - 1 ? gec(b.son, b.son + 1) : { x: X[X.length - 1], ad: '' }; return { a: a.x, b: c.x, aAd: a.ad, bAd: c.ad }; });
}
const oku1 = (y, i) => { const p = y.points[i], c = cikti[y.motor_type], [b, d] = Ct(y)[c]; return okuma([...y.axes.map(a => [AD(a.field), degerYaz(y, a, p.values[a.field]), D[y.motor_type][a.field][0]]), ...(p.outputs ? [[CA(c), nf(p.outputs[c], d), b]] : [])]) + (p.drawable ? '' : `  <span class="an-dis">${esc(T('ui.az.tar.cizilmedi'))}</span>`); };
function cubuk(kap, y) {
  let s = $('.an-uyg', kap.kok); if (!s) { s = document.createElement('div'); s.className = 'an-uyg'; $('.an-gor', kap.kok).append(s); } const p = sec_(y); s.replaceChildren(); const m = document.createElement('span'), b = document.createElement('button'); b.className = 'dug'; b.textContent = T('ui.az.tar.uygula');
  m.textContent = p ? p.drawable ? TF('ui.az.tar.secilen', { d: y.axes.map(a => `${AD(a.field)} ${birimli(y, a, p.values[a.field])}`).join(', ') }) : p.reasons.map(nedenMetni).join(' ') : T('ui.az.tar.secIpucu'); b.disabled = !p || !p.drawable; b.dataset.uygula = ''; b.onclick = () => uygula(y, p, b); s.append(m, b);
}
const secimYap = (kap, y, i) => { secili = i; kap.sayilar(); cubuk(kap, y); };
export function ciz(kap, y) {
  const v = ck(y), c = cikti[y.motor_type]; kap.sahne.className = 'an-sahne an-ciz' + (y.axes.length === 1 && ayrik(y.axes[0]) && y.axes[0].kind === 'catalog' ? ' an-uz' : ''); const g = document.createElement('div'); kap.sahne.replaceChildren(g);
  kap.ust.innerHTML = v.length > 6 ? `<label class="an-csec"><span></span><select></select></label>` : hap(Object.fromEntries(v.map(k => [k, CA(k)])), c, T('ui.az.tar.cikti'));
  if (v.length > 6) { const s = $('select', kap.ust); $('span', kap.ust).textContent = T('ui.az.tar.cikti'); v.forEach(k => { const o = document.createElement('option'); o.value = k; o.textContent = CA(k); o.selected = k === c; s.append(o); }); s.onchange = () => { cikti[y.motor_type] = s.value; kap.yenile(); }; } else hapBagla($('.hap', kap.ust), k => { cikti[y.motor_type] = k; kap.yenile(); });
  let son = 0; const h = () => Math.max(264, kap.sahne.clientHeight - 6), yaz = () => { son = h(); y.axes.length === 2 ? harita(kap, g, y, son) : y.axes[0].kind === 'catalog' ? cubuklar(kap, g, y) : egri(kap, g, y, son); }, ro = new ResizeObserver(() => { if (h() !== son || g._w !== g.clientWidth) yaz(); }); g._w = 0; yaz(); g._w = g.clientWidth; ro.observe(kap.sahne); kap.birak(() => ro.disconnect()); cubuk(kap, y);
}
function egri(kap, g, y, h) {
  g._w = g.clientWidth; const e = y.axes[0], c = cikti[y.motor_type], [b, d] = Ct(y)[c], X = e.values, V = y.points.map(p => p.drawable && say(p.outputs[c]) ? p.outputs[c] : null), S = SINIR(y).find(s => s.c === c), br = D[y.motor_type][e.field][0], tb = y.base.values[e.field], i = V.indexOf(Math.max(...V.filter(say))), ic = i > V.findIndex(say) && i < V.findLastIndex(say), B = bolgeler(y), sinirli = B.length !== 1 || B[0].a !== X[0] || B[0].b !== X[X.length - 1];
  const izin = c === 'peak_pressure_bar' && y.points.some(p => p.outputs && say(p.outputs.allowable_pressure_bar)) ? y.points.map(p => p.outputs ? p.outputs.allowable_pressure_bar : null) : null, ust = Math.max(...V.filter(say)) * 1.6;
  grafik(g, { x: X, y: V, h, okuEl: kap.oku, renk: '#ffa63d', xl: AD(e.field) + (br ? ` (${br})` : ''), yl: CA(c) + (b ? ` (${b})` : ''), xd: [Math.min(...X), Math.max(...X)], ref: say(tb) ? [{ x: tb, ad: TF('ui.az.tar.tasarim', { v: birimli(y, e, tb) }) }] : [], isaret: ic ? [{ x: X[i], y: V[i], tip: 'yildiz', ad: nf(V[i], d) + (b ? ' ' + b : ''), yer: [0, -16, 'middle'] }] : [],
    bolge: sinirli ? B : [], izinAd: T('ui.az.tar.izinli'), yatay: S ? [{ y: S.en, ad: S.ad }] : [], cizgi2: izin ? { y: izin.map(q => say(q) && q <= ust ? q : null), renk: '#c3c7cb', ad: T('ui.az.tar.izinliCizgi') } : null, ekY: izin ? izin.filter(q => say(q) && q <= ust) : S ? [S.en] : [], sec: secili == null ? -1 : secili, oku: q => oku1(y, q), onSec: q => secimYap(kap, y, q) });
}
function cubuklar(kap, g, y) {
  g._w = g.clientWidth; const e = y.axes[0], c = cikti[y.motor_type], [b, d] = Ct(y)[c], en = Math.max(...cizilen(y).map(p => p.outputs[c]).filter(say)); g.className = 'an-tor an-bar'; g.innerHTML = y.points.map((p, i) => `<button type="button" data-i="${i}" class="${p.drawable ? '' : 'sol0'}" aria-pressed="${i === secili}"><span></span><i><b style="left:0;width:${p.drawable && say(p.outputs[c]) ? (100 * p.outputs[c] / en).toFixed(2) : 0}%;background:#ffa63d"></b></i><em></em></button>`).join('');
  $$('button', g).forEach((k, i) => { const p = y.points[i]; $('span', k).textContent = degerYaz(y, e, e.values[i]); $('em', k).textContent = p.drawable ? nf(p.outputs[c], d) + (b ? ' ' + b : '') : T('ui.az.tar.cizilmedi'); k.title = p.drawable ? '' : p.reasons.map(nedenMetni).join(' '); k.onclick = () => { $$('button', g).forEach(q => q.setAttribute('aria-pressed', q === k)); secimYap(kap, y, i); kap.oku.innerHTML = oku1(y, i); }; });
}
/* iki eksen: renk alanı + eş yükselti + sınır çizgileri; ayrık eksende şerit */
function harita(kap, g, y, H) {
  const W = g.clientWidth; g._w = W; if (!W) return; const [ex, ey] = y.axes, m = ey.values.length, c = cikti[y.motor_type], [b, d] = Ct(y)[c], dx = ayrik(ex), dy = ayrik(ey), X = dx ? ex.values.map((_, i) => i) : ex.values, Yv = dy ? ey.values.map((_, i) => i) : ey.values, al = k => X.map((_, i) => Yv.map((_, j) => { const o = y.points[i * m + j].outputs; return o && say(o[k]) ? o[k] : null; })), Z = al(c), S = SINIR(y).map(s => Object.assign({ D: al(s.c) }, s)).filter(s => s.D.flat().some(say)), izinli = X.map((_, i) => Yv.map((_, j) => y.points[i * m + j].drawable ? 1 : null));
  const l = Z.flat().filter((v, q) => say(v) && y.points[q].drawable), a0 = Math.min(...l), a1 = Math.max(...l), p = { l: 62, r: 20, t: 40, b: 48 }, px = dx ? .5 : 0, py = dy ? .5 : 0, x0 = Math.min(...X) - px, x1 = Math.max(...X) + px, y0 = Math.min(...Yv) - py, y1 = Math.max(...Yv) + py, PX = v => p.l + (v - x0) / (x1 - x0) * (W - p.l - p.r), PY = v => H - p.b - (v - y0) / (y1 - y0) * (H - p.t - p.b);
  /* hesabı geçersiz köşesi olan hücre boş kalır; emniyetsiz köşede sınır alanı belirler */
  const tamam = (x, z) => { const q = dx ? Math.round(x) : null, w = dy ? Math.round(z) : null; if (dx && dy) return izinli[q] && izinli[q][w] ? Z[q][w] : null; const u = dx ? q : x, t = dy ? w : z; if (S.length ? !Y.icinde(S, X, Yv, u, t) : false) return null; const hucre = y.points[Y.yakin(X, u) * m + Y.yakin(Yv, t)]; if (!hucre.drawable && !yalnizSinir(hucre)) return null; return Y.ara(Z, X, Yv, u, t); };
  const dpr = Math.min(2, devicePixelRatio || 1), tv = document.createElement('canvas'); tv.width = W * dpr; tv.height = H * dpr; const ct = tv.getContext('2d'), im = ct.createImageData(tv.width, tv.height), LUT = Array.from({ length: 256 }, (_, q) => renk('hiz', q / 255));
  for (let q = Math.round(p.t * dpr); q < Math.round((H - p.b) * dpr); q++) for (let r = Math.round(p.l * dpr); r < Math.round((W - p.r) * dpr); r++) { const v = tamam(x0 + ((r + .5) / dpr - p.l) / (W - p.l - p.r) * (x1 - x0), y0 + (H - p.b - (q + .5) / dpr) / (H - p.t - p.b) * (y1 - y0)), k = 4 * (q * tv.width + r); if (v == null) { const cz = (r + q) % Math.round(9 * dpr) < dpr; im.data[k] = im.data[k + 1] = im.data[k + 2] = cz ? 74 : 20; im.data[k + 3] = 255; continue; } const u = LUT[Math.max(0, Math.min(255, Math.round((v - a0) / ((a1 - a0) || 1) * 255)))]; im.data[k] = u[0]; im.data[k + 1] = u[1]; im.data[k + 2] = u[2]; im.data[k + 3] = 255; }
  ct.putImageData(im, 0, 0);
  const cz = l => 'M' + l.map(q => PX(q[0]).toFixed(1) + ' ' + PY(q[1]).toFixed(1)).join('L'), tik = (e, V, n) => { const s = Math.max(1, Math.ceil(V.length / n)); return V.map((v, i) => [v, degerYaz(y, e, e.values[i])]).filter((_, i) => i % s === 0); }, bx = D[y.motor_type][ex.field][0], bY = D[y.motor_type][ey.field][0], yaziX = [];
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(TF('ui.az.tar.haritaAd', { c: CA(c), x: AD(ex.field), y: AD(ey.field) }))}">`; tik(ex, X, W < 520 ? 4 : 9).forEach(([v, t]) => { s += `<path d="M${PX(v).toFixed(1)} ${H - p.b}v5" stroke="rgba(222,238,244,.4)"/><text x="${PX(v).toFixed(1)}" y="${H - p.b + 19}" text-anchor="middle">${esc(t)}</text>`; }); tik(ey, Yv, 9).forEach(([v, t]) => { s += `<text x="${p.l - 10}" y="${(PY(v) + 4).toFixed(1)}" text-anchor="end">${esc(t)}</text>`; });
  s += `<text class="ad" x="${W - p.r}" y="${H - 6}" text-anchor="end">${esc(AD(ex.field) + (bx ? ` (${bx})` : ''))}</text><text class="ad" x="${p.l}" y="14">${esc(AD(ey.field) + (bY ? ` (${bY})` : ''))}</text>`;
  const bos = (tx, ty, w) => tx - w > p.l && tx + w < W - p.r && ty > p.t + 12 && ty < H - p.b - 4 && !yaziX.some(z => Math.abs(z[0] - tx) < z[2] + w + 6 && Math.abs(z[1] - ty) < 19), koy = (tx, ty, w, m, k = 'im') => { yaziX.push([tx, ty, w]); return `<text class="${k}" x="${tx.toFixed(1)}" y="${ty.toFixed(1)}" text-anchor="middle">${esc(m)}</text>`; }, en = m => m.length * 3.7;
  const im2 = (n, o) => `<circle cx="${PX(n[0]).toFixed(1)}" cy="${PY(n[1]).toFixed(1)}" r="${o}" fill="none" stroke="#000" stroke-width="4"/><circle cx="${PX(n[0]).toFixed(1)}" cy="${PY(n[1]).toFixed(1)}" r="${o}" fill="none" stroke="#fff" stroke-width="2"/>`, tb = [ex, ey].map(a => y.base.values[a.field]);
  if (!dx && !dy) {
    let ust = ''; S.forEach(q => { const Zc = Y.zincir(Y.duzey(q.D, X, Yv, q.en)).sort((a, b) => b.length - a.length); Zc.forEach(n => { ust += `<path data-sinir="${q.c}" d="${cz(n)}" fill="none" stroke="#fff" stroke-width="2.4"/>`; }); const w = en(q.ad), n = (Zc[0] || []).flatMap(r => [[0, -12], [0, 22], [w + 10, 4], [-w - 10, 4]].map(d => [PX(r[0]) + d[0], PY(r[1]) + d[1]])).find(r => bos(...r, w)); if (n) ust += koy(...n, w, q.ad); });
    if (tb.every(say) && tb[0] >= x0 && tb[0] <= x1 && tb[1] >= y0 && tb[1] <= y1) { const a = PX(tb[0]), b_ = PY(tb[1]), m = T('ui.az.tar.tasarimKisa'), w = en(m), n = [[0, 22], [0, -14], [w + 14, 4], [-w - 14, 4]].map(q => [a + q[0], b_ + q[1]]).find(q => bos(...q, w)); ust += `<path d="M${a - 7} ${b_}h14M${a} ${b_ - 7}v14" stroke="#000" stroke-width="5"/><path d="M${a - 7} ${b_}h14M${a} ${b_ - 7}v14" stroke="#fff" stroke-width="2"/>` + (n ? koy(...n, w, m) : ''); }
    Y.duzeyler(a0, a1).forEach(v => { const Zc = Y.zincir(Y.duzey(Z, X, Yv, v, { S }).filter(q => tamam((q[0][0] + q[1][0]) / 2, (q[0][1] + q[1][1]) / 2) != null)).sort((a, b) => b.length - a.length); Zc.forEach(q => { s += `<path data-duzey="${v}" d="${cz(q)}" fill="none" stroke="rgba(0,0,0,.55)" stroke-width="1.2"/>`; }); const u = Zc[0], m = nf(v, v % 1 ? d : 0), w = en(m); if (!u || u.length < 6) return; const sira = u.map((_, i) => i).sort((a, b) => Math.abs(a - u.length / 2) - Math.abs(b - u.length / 2)), n = sira.map(i => [PX(u[i][0]), PY(u[i][1]) + 4]).find(q => bos(...q, w)); if (n) ust += koy(...n, w, m, 'es'); }); s += ust;
  }
  s += '<g class="secn"></g></svg>'; g.className = 'graf an-har'; g.style.height = H + 'px'; g.innerHTML = s; g.prepend(tv); g.tabIndex = 0; g.setAttribute('aria-label', T('ui.az.tar.haritaTus'));
  const lj = document.createElement('div'); lj.className = 'an-lej'; lj.innerHTML = `<span></span><i style="background:${renkCss('hiz')}"></i><span></span>`; const ls = $$('span', lj); ls[0].textContent = nf(a0, d); ls[1].textContent = nf(a1, d) + (b ? ' ' + b : ''); g.append(lj);
  let ij = secili == null ? null : [Math.floor(secili / m), secili % m]; const git = (i, j) => { ij = [i, j]; $('.secn', g).innerHTML = im2([X[i], Yv[j]], 7); kap.oku.innerHTML = oku1(y, i * m + j); }; if (ij) git(...ij);
  const dug = e => { const r = g.getBoundingClientRect(); return [Y.yakin(X, x0 + (e.clientX - r.left - p.l) / (W - p.l - p.r) * (x1 - x0)), Y.yakin(Yv, y0 + (H - p.b - (e.clientY - r.top)) / (H - p.t - p.b) * (y1 - y0))]; };
  g.onpointermove = e => { const [i, j] = dug(e); kap.oku.innerHTML = oku1(y, i * m + j); }; g.onpointerleave = () => { kap.oku.innerHTML = secili == null ? '' : oku1(y, secili); }; g.onclick = e => { const n = dug(e); git(...n); secimYap(kap, y, n[0] * m + n[1]); };
  g.onkeydown = e => { const q = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key]; if (!q) return; e.preventDefault(); const n = ij ? [Math.max(0, Math.min(X.length - 1, ij[0] + q[0])), Math.max(0, Math.min(m - 1, ij[1] + q[1]))] : [0, 0]; git(...n); secimYap(kap, y, n[0] * m + n[1]); };
}

/* ---------- ayrıntı ve uygulama ---------- */
export function ayrinti(y, ek) {
  const S = TABLO[y.motor_type] || Object.keys(Ct(y)), F = c => Ct(y)[c] || EK[c]; ek.tablo(T('ui.az.tar.noktalar'), [...y.axes.map(a => { const b = D[y.motor_type][a.field][0]; return AD(a.field) + (b ? `, ${b}` : ''); }), ...S.map(c => CA(c) + (F(c)[0] ? `, ${F(c)[0]}` : ''))], cizilen(y).map(p => [...y.axes.map(a => degerYaz(y, a, p.values[a.field])), ...S.map(c => { const v = p.outputs[c]; return typeof v === 'string' ? v : say(v) ? nf(v, F(c)[1]) : '–'; })]));
  ek.metinler(T('ui.az.tar.dusenBas2'), y.points.filter(p => !p.drawable).map(p => y.axes.map(a => birimli(y, a, p.values[a.field])).join(' × ') + ': ' + p.reasons.map(nedenMetni).join(' ')));
  const u = [...new Set(y.points.filter(p => p.drawable).flatMap(p => (p.cautions || []).map(r => nedenMetni(r))))]; if (u.length) ek.metinler(T('ui.az.tar.dikkat'), u);
  const n = [T('ui.az.tar.not.motor')]; if (y.axes.some(a => a.field === 'throat_diameter') || y.hold === 'hardware') n.push(T('ui.az.tar.not.bogaz')); if (y.axes.some(a => a.field === 'expansion_ratio') && y.motor_type === 'solid') n.push(T('ui.az.tar.not.eps')); if (y.hold === 'hardware') n.push(T('ui.az.tar.not.donanim')); if (y.axes.length === 2) n.push(T('ui.az.tar.not.ara')); ek.metinler(T('ui.az.tar.nasil'), n);
}
/* Noktanın gövdesi hesap ucuna gider; kimliği noktanınkiyle aynıysa motor olur */
async function uygula(y, p, b) {
  const k = y.motorKaydi, g = Object.assign({}, k.govde); Object.entries(p.request_changes).forEach(([a, v]) => { if (v === null) delete g[a]; else g[a] = v; }); b.disabled = true; b.textContent = T('ui.az.tar.uygulaniyor');
  try {
    const r = await gonder(HESAP[k.tur], null, new AbortController().signal, { sinir: 0, metin: JSON.stringify(g) }); if (!r.ok) throw new Error(retMetni(r.y, r.kod)); if (((r.y.identity || {}).result_id) !== p.result_id) throw new Error(T('ui.az.tar.kimlikTutmadi'));
    await devret(k.tur, k.ad, g, r.y); await uygulamayaKoy({ tur: k.tur, ad: k.ad, degisen: p.request_changes }); window.HRMAAnaliz.motorKoy({ tur: k.tur, ad: k.ad, govde: g, sonuc: r.y, zaman: Date.now() }); tost(TF('ui.az.tar.uygulandi', { d: y.axes.map(a => `${AD(a.field)} ${birimli(y, a, p.values[a.field])}`).join(', ') }) + (k.tur === 'solid' && say(p.request_changes.atm_pressure) ? ' ' + TF('ui.az.tar.uygulandiOrtam', { v: nf(p.request_changes.atm_pressure, 1) }) : ''), 9000);
  } catch (e) { b.disabled = false; b.textContent = T('ui.az.tar.uygula'); tost(TF('ui.az.tar.uygulanmadi', { neden: e.message }), 8000); }
}
