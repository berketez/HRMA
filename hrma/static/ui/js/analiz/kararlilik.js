/* Yanma kararsızlığı (/api/stability-jobs, analysis: acoustics): oda kipleri,
   n–τ haritasında çalışma noktası, deneyim ölçütleri, sönümleyici ölçüsü.
   Sonuç ekranının "kararlılık" bölümü silindir kiplerini ve besleme (chug)
   çevrimini yazar; burada aynı silindir frekansları yanında gerçek oda hattının
   kipi ve büyüme bandı durur. Hüküm verilmez: kararlı/kararsız yazılmaz. */
import { $, T, TF, dil, nf, say, esc, hap, hapBagla } from '../cekirdek.js';
import { okuma } from './alan.js';
import { isYurut, kimlik } from './is.js';
const UC = '/api/stability-jobs', RENK = { longitudinal: '#4fdcf0', tangential: '#ffa63d', radial: '#b9a7ff', mixed: '#c2c5c9' };
let kip = null;

/* ---------- iki kartın ortak yolu ---------- */
/* adlı ret → ekran cümlesi; eksik girdiler formdaki adlarıyla */
export function ret(y, kod) {
  const K = 'ui.az.kr.ret.' + (y && y.error); if (y && Array.isArray(y.missing)) return TF('ui.az.kr.ret.missing_inputs', { l: y.missing.map(girdiAdi).join(', ') });
  if (window.I18N.has(K)) return TF(K, { a: girdiAdi(y.field || '') }); return (y && y.message) || 'HTTP ' + kod;
}
export const girdiAdi = a => T('ui.az.kr.g.' + a, a);
export async function kosu(analiz, k, girdi, h) {
  const g = { analysis: analiz, motor_type: k.tur, results: k.sonuc, inputs: girdi, source_identity: kimlik(k) }, r = await isYurut(UC, JSON.stringify(g), h);
  if (!r.ok) throw new Error(ret(r.y, r.kod)); return r.y;
}
/* işaretli tam sayı, gerçek eksi işaretiyle */
export const isa = v => say(v) ? (v > 0 ? '+' : v < 0 ? '−' : '') + nf(Math.abs(v)) : '–';
export const yuzde = (v, b = 0) => say(v) ? T('ui.az.yuzdeKalip').replace('{v}', nf(100 * v, b)) : '–';
/* yuvarlanınca aynı çıkan aralık tek sayı yazılır */
export const ikiUc = (a, b, h = 0) => !say(a) || !say(b) ? '–' : nf(a, h) === nf(b, h) ? nf(a, h) : `${nf(a, h)}–${nf(b, h)}`;
export const uyarilar = l => (l || []).map(w => T('ui.az.kr.w.' + String(w.code).replace(/^warn\./, ''), dil() === 'en' ? w.fallback : w.code));
export const modelde = o => Object.keys(o || {}).map(a => T('ui.az.kr.m.' + a, a.replace(/_/g, ' ')));
export function bolum(kok, bas) { const s = document.createElement('section'); s.className = 'an-g3t'; const h = document.createElement('h3'); h.textContent = bas; s.append(h); const ay = $('.an-ay', kok); ay.before(s); return s; }
export function cetvel(kap, ust, satir) {
  const w = document.createElement('div'), t = document.createElement('table'); w.className = 'an-tk'; t.className = 'ceat'; const sat = (l, ta) => { const r = document.createElement('tr'); l.forEach(v => { const d = document.createElement(ta); d.textContent = v == null ? '–' : v; r.append(d); }); return r; };
  const a = document.createElement('thead'), b = document.createElement('tbody'); a.append(sat(ust, 'th')); satir.forEach(l => b.append(sat(l, 'td'))); t.append(a, b); w.append(t); kap.append(w); return t;
}
export function notYaz(kap, m) { if (!m) return; const p = document.createElement('p'); p.className = 'an-not'; p.textContent = m; kap.append(p); }

/* ---------- kip bilgisi ---------- */
const tur = m => m.azimuthal_m ? m.axial_j ? 'mixed' : 'tangential' : m.radial_nodes ? 'radial' : 'longitudinal', turAdi = m => T('ui.az.kr.t.' + tur(m)), frekans = m => say(m.contour_frequency_hz) ? m.contour_frequency_hz : m.cylinder_frequency_hz;
const aralik = (a, b) => !say(a) || !say(b) ? null : isa(a) === isa(b) ? isa(a) : `${isa(a)} … ${isa(b)}`, dolu = y => y.modes.filter(m => say(m.growth_rate_nominal_max_1_s)), bul = (y, a) => y.modes.find(m => m.label === a);
/* en düşük n taramanın ucundaysa gerçek en düşük değer daha aşağıda olabilir: ≤ */
const notr = m => say(m.neutral_n_min) ? `${m.neutral_at_scan_edge ? '≤ ' : ''}${ikiUc(m.neutral_n_min, m.neutral_n_max, 2)}` : '–';
const enCok = y => bul(y, y.advice.mode) || bul(y, '1T') || y.modes[0];

/* n–τ haritası: her uç durumun nötr eğrisi (üstü büyür), çalışma noktası ve
   yayımlanmış saçılım kutusu. Eğriler çözücünün kendi noktalarıdır. */
function harita(el, y, m, oku) {
  const c = y.correlation, sp = c.relative_spread_wide, E = m.neutral_curves.filter(e => e.n.length > 1), W = el.clientWidth, H = el.clientHeight; if (W < 120 || H < 120) return;   /* sahne henüz yerleşmedi: kırpma kutusu eksiye düşer */
  const X1 = c.tau_s * 1e6 * 2.6, Y1 = Math.max(c.n * (1 + sp) * 1.35, (m.neutral_n_max || 0) * 1.6), p = { l: 52, r: 18, t: 26, b: 44 }, X = v => p.l + v / X1 * (W - p.l - p.r), Y = v => H - p.b - v / Y1 * (H - p.t - p.b), adim = v => { const u = Math.pow(10, Math.floor(Math.log10(v / 5))); return [1, 2, 5, 10].map(q => q * u).find(q => v / q <= 7); };
  let s = `<defs><clipPath id="kr-kes"><rect x="${p.l}" y="${p.t}" width="${W - p.l - p.r}" height="${H - p.t - p.b}"/></clipPath></defs>`; const ax = adim(X1), ay = adim(Y1);
  for (let v = 0; v <= X1 + 1e-9; v += ax) s += `<path d="M${X(v).toFixed(1)} ${H - p.b}v5" stroke="rgba(222,238,244,.4)"/><text x="${X(v).toFixed(1)}" y="${H - p.b + 19}" text-anchor="middle">${nf(v, ax < 1 ? 1 : 0)}</text>`;
  for (let v = 0; v <= Y1 + 1e-9; v += ay) s += `<path d="M${p.l} ${Y(v).toFixed(1)}H${W - p.r}" stroke="rgba(222,238,244,.1)"/><text x="${p.l - 10}" y="${(Y(v) + 4).toFixed(1)}" text-anchor="end">${nf(v, ay < 1 ? 1 : 0)}</text>`;
  s += `<g clip-path="url(#kr-kes)">`; E.forEach(e => { let k = 'M', d = ''; e.tau_s.forEach((t, i) => { d += k + X(t * 1e6).toFixed(1) + ' ' + Y(Math.min(e.n[i], Y1 * 3)).toFixed(1); k = 'L'; }); s += `<path d="${d}" fill="none" stroke="${RENK[tur(m)]}" stroke-width="1.8" stroke-linejoin="round" opacity=".85"/>`; });
  s += `<rect x="${X(c.tau_s * 1e6 * (1 - sp)).toFixed(1)}" y="${Y(c.n * (1 + sp)).toFixed(1)}" width="${(X(c.tau_s * 1e6 * (1 + sp)) - X(c.tau_s * 1e6 * (1 - sp))).toFixed(1)}" height="${(Y(c.n * (1 - sp)) - Y(c.n * (1 + sp))).toFixed(1)}" fill="rgba(238,243,245,.1)" stroke="#c2c5c9" stroke-dasharray="5 4"/></g><circle cx="${X(c.tau_s * 1e6).toFixed(1)}" cy="${Y(c.n).toFixed(1)}" r="5.5" fill="#eef3f5" stroke="#000" stroke-width="2"/>`;
  const sag = X(c.tau_s * 1e6 * (1 + sp)) + 10; s += `<text class="b" x="${sag.toFixed(1)}" y="${(Y(c.n) + 5).toFixed(1)}">${esc(T('ui.az.kr.calisma'))}</text><path d="M${p.l} ${H - p.b}H${W - p.r}" stroke="rgba(222,238,244,.4)"/><text x="${W - p.r}" y="${H - 5}" text-anchor="end">${esc(T('ui.az.kr.tauEksen'))}</text><text x="${p.l}" y="14">${esc(T('ui.az.kr.nEksen'))}</text>`;
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(TF('ui.az.kr.haritaAd', { k: m.label }))}">${s}</svg>`; oku.innerHTML = okuma([['n', nf(c.n, 2)], ['τ', nf(c.tau_s * 1e6, 0), 'µs'], [T('ui.az.kr.notrN'), notr(m)]]);
}
/* kip çizgisi (yanma tepkisi yoksa): gerçek hat dolu, silindir ince kesikli */
function tayf(el, y, oku) {
  const W = el.clientWidth, H = el.clientHeight; if (W < 120 || H < 120) return; const L = y.modes.map(m => ({ m, f: frekans(m) })).sort((a, b) => a.f - b.f), son = 1.06 * Math.max(...L.flatMap(q => [q.f, q.m.cylinder_frequency_hz])), p = { l: 14, r: 14 }, X = f => p.l + f / son * (W - p.l - p.r), alt = H - 48, u = Math.pow(10, Math.floor(Math.log10(son / 5))), ad = [1, 2, 5, 10].map(k => k * u).find(k => son / k <= (W < 520 ? 5 : 9));
  let s = `<path d="M${p.l} ${alt}H${W - p.r}" stroke="rgba(222,238,244,.4)"/>`; for (let f = 0; f <= son; f += ad) s += `<path d="M${X(f).toFixed(1)} ${alt}v5" stroke="rgba(222,238,244,.4)"/><text x="${X(f).toFixed(1)}" y="${alt + 19}" text-anchor="${f ? 'middle' : 'start'}">${nf(f)}</text>`;
  const kat = [-99, -99, -99, -99]; L.forEach(({ m, f }) => { const x = X(f), xs = X(m.cylinder_frequency_hz); let r = kat.findIndex(q => x - q > 46); if (r < 0) r = 3; kat[r] = x; const ust = 34 + r * 20; if (say(m.contour_frequency_hz)) s += `<path d="M${xs.toFixed(1)} ${alt}V${(alt - 46).toFixed(1)}" stroke="${RENK[tur(m)]}" stroke-width="1.5" stroke-dasharray="3 4" opacity=".8"/>`; s += `<path d="M${x.toFixed(1)} ${alt}V${ust + 8}" stroke="${RENK[tur(m)]}" stroke-width="3" stroke-linecap="round"/><text class="b" x="${x.toFixed(1)}" y="${ust}" text-anchor="middle">${esc(m.label)}</text>`; });
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(T('ui.az.kr.tayf'))}">${s}<text x="${W - p.r}" y="${H - 6}" text-anchor="end">${esc(T('ui.az.kr.frekansEksen'))}</text></svg>`; oku.textContent = T(y.chamber.contour_solved ? 'ui.az.kr.tayfOku' : 'ui.az.kr.tayfOkuSil');
}
/* büyüme hızı bandı: ince çizgi saçılımın tamamı, kalın çizgi anma değerleri */
function bantlar(el, y, sec) {
  const L = dolu(y), ciz = () => { const W = el.clientWidth; if (!W) return; const a = Math.min(0, ...L.map(m => m.growth_rate_min_1_s)), b = Math.max(0, ...L.map(m => m.growth_rate_max_1_s)), X = q => 54 + (q - a) / (b - a) * (W - 70), S = 26, H = L.length * S + 42, son = L.length * S + 6; let s = '';
    L.forEach((m, i) => { const q = 18 + i * S, h = (v0, v1, r, w) => `<path d="M${X(v0).toFixed(1)} ${q}H${X(v1).toFixed(1)}" stroke="${r}" stroke-width="${w}" stroke-linecap="round"/>`; s += `<text class="${m.label === sec ? 'im' : ''}" x="0" y="${q + 5}">${esc(m.label)}</text>` + h(m.growth_rate_min_1_s, m.growth_rate_max_1_s, '#6d7277', 4) + h(m.growth_rate_nominal_min_1_s, m.growth_rate_nominal_max_1_s, RENK[tur(m)], 8); });
    el.style.height = H + 'px'; el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(T('ui.az.kr.bant'))}">${s}<path d="M${X(0).toFixed(1)} 4V${son}" stroke="rgba(222,238,244,.55)" stroke-dasharray="5 4"/><text x="${X(0).toFixed(1)}" y="${son + 15}" text-anchor="middle">0</text><text class="ad" x="${(X(0) - 14).toFixed(1)}" y="${son + 30}" text-anchor="end">${esc(T('ui.az.kr.soner'))}</text><text class="ad" x="${(X(0) + 14).toFixed(1)}" y="${son + 30}">${esc(T('ui.az.kr.buyur'))}</text></svg>`; };
  el.className = 'graf'; const ro = new ResizeObserver(ciz); ro.observe(el); ciz(); return () => ro.disconnect();
}

/* ---------- ölçüt ve sönümleyici tabloları ---------- */
const mm = v => nf(v * 1e3, v < .02 ? 1 : 0);
function olcutSatiri(r) {
  const u = { hz: v => nf(v) + ' Hz', m: v => mm(v) + ' mm', in: v => nf(v, 2) + ' in' }[r.value_unit] || (v => nf(v, 2)), e = r.threshold, ad = T('ui.az.kr.o.' + r.criterion, r.criterion);
  if (r.status !== 'ok') return [ad, r.status === 'withheld' ? T('ui.az.kr.gizli') : T('ui.az.kr.degerlendirilmedi'), '–', '–', kaynak(r)];
  return [ad, u(r.value), Array.isArray(e) ? `${mm(e[0])}–${mm(e[1])} mm` : (r.criterion === 'baffle_diameter_rule' ? '≤ ' : r.criterion === 'injector_drop_ratio' ? '≥ ' : '> ') + u(e), T(r.satisfied ? 'ui.az.kr.tutuyor' : 'ui.az.kr.tutmuyor'), kaynak(r)];
}
const kaynak = r => r.source_status === 'motor_result' ? T('ui.az.kr.motordan') : r.source;
function sonumSatirlari(y) {
  const d = y.dampers, b = d.baffle, a = d.open_area, L = [[T('ui.az.kr.s.oyuk'), `${mm(Math.min(...d.cavity_depth_m))}–${mm(Math.max(...d.cavity_depth_m))} mm`]];
  if (a.status === 'ok') { const q = o => { const [l, h] = o.open_area_over_face; return h === 0 ? T('ui.az.kr.s.gerekmez') : T('ui.az.yuzdeKalip').replace('{v}', ikiUc(100 * l, 100 * h, 1)); }; L.push([T('ui.az.kr.s.alanAnma'), q(a.nominal)], [T('ui.az.kr.s.alanBant'), q(a.scatter)]); } else L.push([T('ui.az.kr.s.alan'), T('ui.az.kr.s.alanYok')]);
  if (b.status === 'ok' && y.motor_type === 'liquid') L.push([T('ui.az.kr.s.bolme'), nf(b.radial_blades)], [T('ui.az.kr.s.bolmeBoy'), `${mm(b.baffle_length_band_m[0])}–${mm(b.baffle_length_band_m[1])} mm`], [T('ui.az.kr.s.bolmeSonum'), T('ui.az.kr.s.bolmeYok')]);
  return L;
}

export default {
  id: 'kararlilik', uc: () => UC, uygun: () => null, etiket: () => T('ui.az.kr.etiket'),
  alanlar: k => k.tur === 'liquid' ? [{ id: 'genlik', ad: T('ui.az.kr.genlik'), ipucu: T('ui.az.kr.genlikIpucu'), birim: '%', deger: '10' }] : [],
  basla: (v, k) => [T('ui.az.kr.basla1'), T(k.tur === 'liquid' ? 'ui.az.kr.baslaSivi' : 'ui.az.kr.baslaDiger')],
  async kos(k, v, h) { kip = null; return kosu('acoustics', k, k.tur === 'liquid' && say(v.genlik) ? { pressure_amplitude_fraction: v.genlik / 100 } : {}, h); },
  hukum(y) { const m = enCok(y); if (y.confidence === 'none') return { ton: 'bilgi', metin: TF('ui.az.kr.hukumYok', { k: bul(y, '1L').label, f: nf(frekans(bul(y, '1L'))) }) }; return { ton: m.growth_rate_nominal_max_1_s > 0 ? 'uyari' : 'bilgi', metin: TF(m.growth_rate_nominal_max_1_s > 0 ? 'ui.az.kr.hukumBuyur' : 'ui.az.kr.hukumSoner', { k: m.label, f: nf(frekans(m)) }) }; },
  alt: y => y.advice['text_' + (dil() === 'tr' ? 'tr' : 'en')], ozet: y => y.confidence === 'none' ? '1L' : enCok(y).label,
  sayilar(y) {
    const m = bul(y, kip) || enCok(y), t = bul(y, '1T'), l = bul(y, '1L'), sil = q => say(q.contour_frequency_hz) ? TF('ui.az.kr.silindir', { f: nf(q.cylinder_frequency_hz) }) : T('ui.az.kr.yalnizSilindir'), c = y.correlation, d = y.dampers, oy = { ad: TF('ui.az.kr.n.oyuk', { k: d.target_mode }), v: `${mm(Math.min(...d.cavity_depth_m))}–${mm(Math.max(...d.cavity_depth_m))}`, b: 'mm', alt: T('ui.az.kr.n.oyukAlt') };
    if (y.confidence !== 'none') return [{ ad: TF('ui.az.kr.n.kip', { k: m.label }), v: nf(frekans(m)), b: 'Hz', alt: sil(m) }, { ad: T('ui.az.kr.n.buyume'), v: aralik(m.growth_rate_nominal_min_1_s, m.growth_rate_nominal_max_1_s), b: '1/s', dar: true, alt: TF('ui.az.kr.n.buyumeAlt', { a: aralik(m.growth_rate_min_1_s, m.growth_rate_max_1_s) }) }, { ad: T('ui.az.kr.n.n'), v: nf(c.n, 2), alt: TF('ui.az.kr.n.nAlt', { t: nf(c.tau_s * 1e6, 0), s: nf(100 * c.relative_spread_wide) }) }, oy];
    const p = y.particle_damping, r = p && p.rows.find(q => q.label === '1L'), L = [l, t].map(q => ({ ad: TF('ui.az.kr.n.kip', { k: q.label }), v: nf(frekans(q)), b: 'Hz', alt: sil(q) })); L.push({ ad: T('ui.az.kr.n.buyume'), v: null, yok: T('ui.az.kr.hesaplanmadi'), alt: T('ui.az.kr.n.tepkiYok.' + y.motor_type, T('ui.az.kr.n.tepkiYok.liquid')) });
    if (r) L.push({ ad: T('ui.az.kr.n.parcacik'), v: aralik(r.growth_min_1_s, r.growth_max_1_s), b: '1/s', dar: true, alt: T('ui.az.kr.n.parcacikAlt') }); else if (y.motor_type !== 'solid') L.push(oy); return L;
  },
  ciz(kap, y) {
    const var_ = y.confidence !== 'none'; if (!bul(y, kip)) kip = enCok(y).label; kap.sahne.classList.add('kr-sahne');
    const kipNotu = () => kap.not(T('ui.az.kr.haritaNot') + (bul(y, kip).neutral_at_scan_edge ? ' ' + T('ui.az.kr.haritaUc') : '')), cizim = () => var_ ? harita(kap.sahne, y, bul(y, kip), kap.oku) : tayf(kap.sahne, y, kap.oku);
    if (var_) { kap.ust.innerHTML = hap(Object.fromEntries(y.modes.map(m => [m.label, m.label])), kip, T('ui.az.kr.kipSec')); hapBagla($('.hap', kap.ust), k => { kip = k; cizim(); kipNotu(); kap.sayilar(); alt(); }); kipNotu(); }
    const ro = new ResizeObserver(cizim); ro.observe(kap.sahne); kap.birak(() => ro.disconnect()); cizim(); let birak = null; const alt = () => { if (birak) birak(); birak = bantlar(kap.graf(), y, kip); };
    if (var_) { kap.altBaslik(T('ui.az.kr.bant')); alt(); kap.birak(() => birak && birak()); }
    const u = uyarilar(y.warnings); const s1 = bolum(kap.kok, T('ui.az.kr.olcutler')); if (y.criteria.length) cetvel(s1, ['olcut', 'deger', 'sinir', 'durum', 'kaynak'].map(a => T('ui.az.kr.c.' + a)), y.criteria.map(olcutSatiri)); notYaz(s1, y.criteria.length ? T('ui.az.kr.olcutNot') + (y.motor_type === 'liquid' ? ' ' + T('ui.az.kr.olcutBolme') : '') : T('ui.az.kr.olcutYok'));
    if (y.low_frequency.length) { const s4 = bolum(kap.kok, T('ui.az.kr.dusuk')); cetvel(s4, ['mekanizma', 'frekans', 'buyume', 'hukum'].map(a => T('ui.az.kr.d.' + a)), y.low_frequency.map(q => [T('ui.az.kr.d.' + q.mechanism), say(q.frequency_hz) ? nf(q.frequency_hz, 1) + ' Hz' : '–', say(q.growth_rate_1_s) ? isa(q.growth_rate_1_s) + ' 1/s' : '–', q.verdict ? T('ui.az.kr.d.v.' + q.verdict, q.verdict) : '–'])); notYaz(s4, T('ui.az.kr.dusukNot')); }
    if (y.motor_type !== 'solid') { const s2 = bolum(kap.kok, TF('ui.az.kr.sonumleyici', { k: y.dampers.target_mode, f: nf(y.dampers.target_frequency_hz) })); cetvel(s2, [T('ui.az.kr.c.buyukluk'), T('ui.az.kr.c.deger')], sonumSatirlari(y)); notYaz(s2, T(y.dampers.open_area.status === 'ok' ? 'ui.az.kr.sonumNot' : 'ui.az.kr.sonumNotYok')); }
    if (u.length) { const s3 = bolum(kap.kok, T('ui.az.ay.uyari')); u.forEach(m => notYaz(s3, m)); }
  },
  ayrinti(y, ek) {
    ek.tablo(T('ui.az.kr.a.kipler'), ['kip', 'tur', 'silindir', 'hat', 'yuklu', 'notr', 'anma', 'bant', 'tepkisiz', 'damla'].map(a => T('ui.az.kr.k.' + a)), y.modes.map(m => [m.label, turAdi(m), nf(m.cylinder_frequency_hz), say(m.contour_frequency_hz) ? nf(m.contour_frequency_hz) : '–', ikiUc(m.loaded_frequency_min_hz, m.loaded_frequency_max_hz), notr(m), aralik(m.growth_rate_nominal_min_1_s, m.growth_rate_nominal_max_1_s) || '–', aralik(m.growth_rate_min_1_s, m.growth_rate_max_1_s) || '–', aralik(m.growth_without_response_min_1_s, m.growth_without_response_max_1_s) || '–', aralik(m.droplet_damping_min_1_s, m.droplet_damping_max_1_s) || '–']));
    const p = y.particle_damping; if (p && p.rows.length) ek.tablo(T('ui.az.kr.a.parcacik'), [T('ui.az.kr.k.kip'), T('ui.az.kr.k.frekans'), T('ui.az.kr.k.sonum')], p.rows.map(r => [r.label, nf(r.frequency_hz), aralik(r.growth_min_1_s, r.growth_max_1_s)]));
    if (p && p.rows.length) ek.metinler(T('ui.az.ay.varsayim'), [TF('ui.az.kr.a.parcacikNot', { d: nf(p.particle_diameter_um, 2), r: nf(p.density_kg_m3) })]);
    if (y.droplets) ek.metinler(T('ui.az.kr.a.damla'), ['fuel', 'ox'].map(s => TF('ui.az.kr.a.damlaBoy.' + s, { a: nf(y.droplets.drop_diameter_m[s][0] * 1e6), b: nf(y.droplets.drop_diameter_m[s][1] * 1e6) })).concat(TF('ui.az.kr.a.damlaSon', { a: nf(100 * Math.min(...y.droplets.evaporated_at_chamber_end), 1), b: nf(100 * Math.max(...y.droplets.evaporated_at_chamber_end), 1) })));
    ek.metinler(T('ui.az.kr.a.dogrulama'), [T('ui.az.kr.a.dogrulamaNtau'), T('ui.az.kr.a.guven')]); ek.metinler(T('ui.az.ay.modelde'), modelde(Object.assign({}, y.not_modelled, y.motor_type === 'solid' ? {} : y.dampers.not_modelled)).filter(q => y.motor_type !== 'solid' || ![T('ui.az.kr.m.droplet_drag'), T('ui.az.kr.m.injection_coupling')].includes(q))); ek.metinler(T('ui.az.ay.yontem'), [T('ui.az.kr.a.yontem'), T('ui.az.kr.a.kaynak')]);
  }
};
