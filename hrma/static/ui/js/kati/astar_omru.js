/* Astarın ateşleme ömrü: POST /api/liner-life (hrma/analysis/liner_life.py).
   Hesap yalnız düğmeyle başlar, saniyeler sürer; ekranda geçen süre gerçek
   saattir, ilerleme yüzdesi ya da kalan süre tahmini yazılmaz. Sonuç hesap
   yanıtına (y) bağlıdır: yeni motor hesabında eski ömür gösterilmez. */
import { T, TF, SRV, nf, nfs, pct, say, IK, malzemeTr } from '../cekirdek.js';
import { oge, yol, nesne, liste, izgara, ayrinti, KALDI } from './parca.js';

const UC = '/api/liner-life', DURUM = new WeakMap(), O = (k, y) => T('ui.om.' + k, y);
{ const u = new URL('../../css/sivi_ek.css', import.meta.url).href; if (!document.querySelector(`link[href="${u}"]`)) { const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = u; document.head.append(l); } }
/* [istek alanı, birim, assess() varsayım adı, ekran çarpanı] */
const GIRDI = [['required_cycles', ''], ['ignition_ramp_s', 's', 'ramp_s', 1], ['shutdown_ramp_s', 's', 'shutdown_s', 1], ['coolant_run_on_s', 's', 'cooldown_s', 1], ['channel_corner_radius_mm', 'mm', 'corner_radius_m', 1000], ['cold_temperature_k', 'K', 'T_cold_K', 1]];
const astar = y => (yol(y, 'structural_analysis.chamber_structure.wall_layers') || []).find(q => q && q.role === 'liner');
export const omurVar = y => { const a = astar(y); return !!(a && nesne(a.cycle_life) && a.cycle_life.endpoint === UC); };
/* hesaplanmış ömür bloğu; yoksa null (bölüm başlığındaki "değerlendirilmedi" cümlesi buna bakar) */
export const omurSonucu = y => { const d = DURUM.get(y), c = d && d.tur === 'bitti' && d.r.cycle_life; return c && say(c.cycles_low) && say(c.cycles_high) ? c : null; };

export const malzemeAdi = (k, ad) => k && window.I18N.has('liq.mat.' + k) ? T('liq.mat.' + k) : k && window.I18N.has('solid.mat.' + k) ? T('solid.mat.' + k) : malzemeTr(ad) || k;
const alasim = a => malzemeAdi(a.material_key, a.material);
const deger = (v, c) => Array.isArray(v) ? v.map(q => nfs(q * c)).join(' – ') : nfs(v * c);
/* çözücünün İngilizce kısa adları → ekran metni; listede olmayan ad çözücünün cümlesiyle kalır */
const YOK = { 'creep and relaxation': 'yok.sunme', 'soot-free first seconds': 'yok.kurum', 'wall roughening and blistering': 'yok.kabarma', 'axial curvature at the throat': 'yok.egrilik', 'thermal ageing of the alloy': 'yok.yaslanma' };
const NEDEN = [[/^no two-layer/, 'neden.cidar'], [/^the response carries no jacket/, 'neden.ceket'], [/^no low-cycle fatigue record/, 'neden.kayit'], [/did not converge/, 'neden.yakinsamadi']];
const neden = m => { const n = NEDEN.find(q => q[0].test(m || '')); return n ? O(n[1]) : SRV(m || ''); };

/* 4xx: sunucunun cümlesi. İngilizcede aynen; Türkçede hata kodunun çevirisi, yoksa sunucu metni. */
function retMetni(g, kod) {
  const m = (g && (g.message || g.error)) || 'HTTP ' + kod, k = g && 'ui.om.ret.' + g.error, a = (g && Array.isArray(g.invalid_fields) && g.invalid_fields) || [];
  const c = /köşe yarıçapı/.test(m) ? O('ret.kose') : window.I18N.lang !== 'en' && window.I18N.has(k) ? T(k) : SRV(m);
  return { cumle: c, alan: a.filter(x => GIRDI.some(q => q[0] === x)) };
}

async function kos(y, d, ciz) {
  const g = { motor_data: y }; GIRDI.forEach(([k]) => { const h = d.girdi[k]; if (h != null && String(h).trim() !== '') g[k] = Number(h); });
  d.tur = 'kosuyor'; d.t0 = performance.now(); ciz();
  try {
    const r = await fetch(UC, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(g) }); let j = null; try { j = await r.json(); } catch (e) { j = null; }
    if (r.ok && nesne(j)) { d.tur = 'bitti'; d.r = j; } else { d.tur = 'ret'; d.ret = retMetni(j, r.status); }
  } catch (e) { d.tur = 'ret'; d.ret = { cumle: TF('ui.baglantiYok', { neden: e.message }), alan: [] }; }
  d.sure = (performance.now() - d.t0) / 1000; d.odak = true; d.ciz();
}

function hukumSatiri(kap, isaret, b, alt) { const r = oge('div'), i = oge('span'); i.innerHTML = isaret; r.append(i, oge('b', '', b)); if (alt) r.append(oge('span', 'a', alt)); kap.append(r); return r; }
function sonuc(kap, y, d) {
  const r = d.r, c = r.cycle_life || {}, p = r.pressure_strength || {}, a = astar(y), v = c.validation || {}, u = yol(r, 'detail.band.fatigue_fit') || {}, h = oge('div', 'om-h'), var_ = say(c.cycles_low) && say(c.cycles_high); kap.append(h);
  const ton = { pass: IK.tamam, fail: KALDI, uncertain: IK.uyari, reported: IK.bilgi }[c.verdict] || IK.bilgi;
  const s = var_ ? hukumSatiri(h, ton, TF('ui.om.bant', { a: nfs(c.cycles_low), b: nfs(c.cycles_high) }), TF('ui.om.h.' + c.verdict, { n: nfs(c.required_cycles) })) : hukumSatiri(h, IK.bilgi, O('yokBas'), neden(c.reason || r.basis)); s.dataset.omur = c.verdict || ''; s.tabIndex = -1;
  /* karar K11: basınca dayanım tek başına onay işareti almaz */
  if (say(p.safety_factor)) hukumSatiri(h, p.verdict === 'pass' ? (c.verdict === 'pass' ? IK.tamam : IK.bilgi) : p.verdict === 'fail' || p.safety_factor < p.safety_factor_target ? KALDI : IK.bilgi, TF('ui.om.basinc', { v: nf(p.safety_factor, 2) }), TF(p.safety_factor >= p.safety_factor_target ? 'ui.om.basincTamam' : 'ui.om.basincAz', { h: nf(p.safety_factor_target, 2) })).dataset.dayanim = p.verdict || '';
  if (!var_) return;
  const g = izgara(kap), [yan, kal] = String(c.location || '').split('/'), yuzde = q => pct(q, 2).replace('+', '');
  liste(g, O('yer'), [[O('yerAd'), [yan, kal].map(k => window.I18N.has('ui.om.y.' + k) ? O('y.' + k) : k).filter(Boolean).join(', ')], [O('uzaklik'), say(yol(c, 'station.x_mm')) ? nf(c.station.x_mm, 1) + ' mm' : null], [O('sicakYuz'), say(c.T_hot_max_K) ? nf(c.T_hot_max_K, 0) + ' K' : null], [O('uzama'), `${yuzde(c.strain_range_pct_low)} – ${yuzde(c.strain_range_pct_high)}`]]);
  liste(g, O('veri'), [[O('alasim'), alasim(a)], [O('deney'), say(u.n_tests) ? nf(u.n_tests) : null], [O('kimin'), O(c.fatigue_status === 'analog_only' ? 'yakinAlasim' : 'kendi')], [O('kiyas'), say(yol(v, 'raw.low')) ? `${nf(v.raw.low, 2)} – ${nf(v.raw.high, 2)}` : null]]);
  liste(g, O('varsayim'), GIRDI.slice(1).map(([k, b, ad, m]) => { const q = (r.assumptions || []).find(x => x.name === ad); return [O('g.' + k), q ? `${deger(q.value, m)} ${b}` : say(+d.girdi[k]) && d.girdi[k] ? `${nfs(+d.girdi[k])} ${b}` : null]; }));
  const n = oge('ul', 'om-n'), ek = m => n.append(oge('li', '', m));
  (r.warnings || []).forEach(w => { if (w.code === 'warn.liquid.liner_cycle_life_below_requirement') return; const q = { ...(w.params || {}) }; if ('alloy' in q) q.alloy = alasim(a); if (say(q.strain_pct)) q.strain_pct = nfs(q.strain_pct); ['low', 'high'].forEach(k => { if (say(q[k])) q[k] = nfs(q[k]); }); ek(window.I18N.has(w.code) ? TF(w.code, q) : SRV(w.fallback || w.code)); });
  if (c.extrapolated_beyond_tests) ek(O('uzatma')); if (say(yol(v, 'raw.low')) && v.own_tests === false) ek(O('kiyasNot')); kap.append(n);
  const yok = (r.not_modelled || []).map(q => YOK[q] ? O(YOK[q]) : SRV(q)); if (yok.length) ayrinti(kap, O('yok'), yok); const son = kap.lastElementChild; if (yok.length && son.tagName === 'DETAILS') son.open = true;
}

/* kap: bölüm; bitince yenile() bölümü baştan kurar (başlıktaki "ömür değerlendirilmedi" cümlesi de güncellenir) */
export function omurKur(kap, y, m, yenile) {
  if (!omurVar(y)) return; let d = DURUM.get(y);
  if (!d) { const n = m && m.govde ? m.govde.engine_life_cycles : null; DURUM.set(y, d = { tur: 'bos', girdi: { required_cycles: say(n) ? String(n) : '' } }); }
  const k = oge('section', 'om'); kap.append(k);
  const ciz = () => {
    k.replaceChildren(oge('h3', 'om-b', O('bas')), oge('p', '', O('acikla'))); const kosuyor = d.tur === 'kosuyor', g = oge('div', 'om-g'), v = oge('details', 'om-v'), vg = oge('div', 'om-g'), hata = d.tur === 'ret' ? d.ret.alan : [];
    GIRDI.forEach(([ad, b, vad, c], i) => { const l = oge('label', 'om-a' + (hata.includes(ad) ? ' hatali' : '')), q = oge('span', 'k'), e = oge('input'), s = d.tur === 'bitti' && vad && (d.r.assumptions || []).find(x => x.name === vad); e.type = 'number'; e.step = 'any'; e.min = '0'; e.dataset.om = ad; e.value = d.girdi[ad] || ''; e.disabled = kosuyor; if (s) e.placeholder = deger(s.value, c); if (hata.includes(ad)) e.setAttribute('aria-invalid', 'true'); e.oninput = () => { d.girdi[ad] = e.value; }; q.append(e); if (b) q.append(oge('i', '', b)); l.append(oge('span', '', O('g.' + ad)), q); (i ? vg : g).append(l); });
    const dg = oge('button', 'dug ana', O(d.tur === 'bitti' ? 'yeniden' : 'dugme')), su = oge('span', 'om-s'); dg.type = 'button'; dg.dataset.omurHesapla = ''; dg.disabled = kosuyor; dg.onclick = () => kos(y, d, ciz); su.dataset.omurSure = ''; g.append(dg, su);
    v.open = !!d.acik || hata.some(x => x !== 'required_cycles'); v.ontoggle = () => { d.acik = v.open; }; v.append(oge('summary', '', O('cevrimBas')), oge('p', 'acikla', O('cevrimNot')), vg); k.append(g, v);
    k.setAttribute('aria-busy', kosuyor);
    if (kosuyor) { const yaz = () => { if (!su.isConnected || d.tur !== 'kosuyor') { clearInterval(z); return; } su.textContent = TF('ui.om.kosuyor', { s: nf(Math.floor((performance.now() - d.t0) / 1000)) }); }, z = setInterval(yaz, 250); su.textContent = TF('ui.om.kosuyor', { s: nf(Math.floor((performance.now() - d.t0) / 1000)) }); return; }
    if (d.tur === 'bitti') { su.textContent = TF('ui.om.surdu', { s: nf(d.sure, 1) }); sonuc(k, y, d); }
    if (d.tur === 'ret') { const r = oge('div', 'om-r'); r.setAttribute('role', 'alert'); r.append(oge('b', '', O('ret'))); r.append(oge('span', '', d.ret.cumle)); if (hata.length) r.append(oge('span', '', TF('ui.om.retAlan', { l: hata.map(x => O('g.' + x)).join(', ') }))); k.append(r); }
  };
  d.ciz = () => { if (!k.isConnected) return; if (d.tur === 'bitti' && yenile) yenile(); else ciz(); };
  ciz(); if (d.odak) { d.odak = false; const f = k.querySelector('[data-omur]'); if (f && k.checkVisibility && k.checkVisibility()) f.focus({ preventScroll: true }); }
}
