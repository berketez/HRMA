/* Denge dışı N2O tankı (/api/n2o-tank-check): "Tank boşalması" bölümünün
   altında, düğmeyle çalışan danışma hesabı. Her hesaba dört ayrı çözüm
   eklediği için ana hesapta koşmaz; manşet sayıları değiştirmez. Gövde son
   hesabın gövdesidir; sunucu aynı motoru çözdüğünü ekrandaki boşalma
   sayılarıyla sınar, ayrışırsa sayı vermez. Koşarken yalnız geçen süre
   yazılır (uç ilerleme yayımlamıyor), bitince sunucunun ölçtüğü süre. */
import { $, T, TF, SRV, nf, say, pct } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { formSeridi, kos, retMetni, satirlar, uyariListesi, oge, n } from './ek.js';
const SON = new WeakMap(); /* yanıt → son koşu: bölüm ya da dil değişince sonuç kalır */
const KIMLIK = ['tank_volume_m3', 'burn_duration_s', 'total_impulse_Ns'];
const yuzde = v => say(v) ? pct(v * 100, 1).replace('+', '') : null;

async function gonder(govde) {
  let r, y = null;
  try { r = await fetch('/api/n2o-tank-check', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(govde) }); } catch (e) { throw new Error(TF('ui.baglantiYok', { neden: e.message })); }
  try { y = await r.json(); } catch (e) { y = null; }
  if (r.ok && y && y.status === 'ok') return y;
  const f = y && Array.isArray(y.invalid_fields) && y.invalid_fields[0] || {}, k = ['ui.h.n2.r.' + (y && y.error), 'ui.h.n2.r.' + f.reason, 'ui.h.n2.r.' + (y && y.reason_code)].find(a => window.I18N.has(a));
  throw new Error(k ? T(k) : y && y.basis ? SRV(y.basis) : retMetni(y || {}, r.status));
}
export function kur(kap, m, B) {
  const b = m.m.tank_blowdown; if (!b || b.status !== 'modelled') return;
  const kutu = oge('section', 'n2tank'), { f, d, s } = formSeridi([{ id: 'n2_agiz', ad: T('ui.h.n2.agiz'), birim: 'mm', deger: '0', ipucu: T('ui.h.n2.agizIpucu') }], T('ui.h.n2.kos')), c = oge('div', 'esonuc');
  d.id = 'n2_kos'; f.style.marginTop = '12px'; kutu.append(oge('h3', '', T('ui.h.n2.bas')), oge('p', 'acikla', T('ui.h.n2.alt')), f, c); kap.append(kutu);
  f.onsubmit = e => { e.preventDefault(); kos(d, s, async () => {
    const ham = $('#n2_agiz', kutu).value.trim(), v = ham === '' ? 0 : Number(ham); if (!Number.isFinite(v) || v < 0) throw new Error(T('ui.h.n2.r.must_not_be_negative'));
    const y = await gonder(Object.assign({}, m.govde, { outlet_height_m: v / 1000, published_tank_blowdown: Object.fromEntries(KIMLIK.map(k => [k, b[k]])) }));
    if (window.currentResults !== m.y) throw new Error(T('ui.h.ek.motorDegisti')); SON.set(m.y, y); ciz(c, y, B); }); };
  if (SON.has(m.y)) { const y = SON.get(m.y); $('#n2_agiz', kutu).value = String(+(y.nonequilibrium.outlet_height_m * 1000).toFixed(6)); ciz(c, y, B); }
}
function ciz(c, y, B) {
  const q = y.nonequilibrium, t = q.time_s, g = oge('div', 'coklu'), z = y.timing || {};
  c.replaceChildren(oge('p', 'acikla n2sure', TF('ui.h.n2.sure', { t: nf(z.elapsed_s, 1), m: nf(z.motor_solution_s, 1), k: nf(z.tank_solution_s, 1) })), g);
  [[q.tank_pressure_bar, 'ui.h.n2.basinc', 2, 'bar'], [q.thrust_n, 'ui.h.n2.itki', 0, 'N']].forEach(([v, ad, b, u]) => { const fg = B.sekil(g, ''); grafik($('.gr1', fg), { x: t, y: v, xl: T('ui.h.sure'), yl: T(ad), h: 220, renk: '#ffa63d', sec: -1, okuEl: $('.oku', fg), oku: i => `${nf(t[i], 2)} <span>s</span>  ${nf(v[i], b)} <span>${u}</span>` }); });
  c.append(satirlar([
    [T('ui.h.n2.toplam'), n(q.total_impulse_n_s, 0, 'N·s')],
    [T('ui.h.n2.denge'), n(q.equilibrium_total_impulse_n_s, 0, 'N·s')],
    [T('ui.h.n2.bant'), say(q.total_impulse_min_n_s) && say(q.total_impulse_max_n_s) ? `${nf(q.total_impulse_min_n_s)} – ${nf(q.total_impulse_max_n_s)} N·s` : null],
    [T('ui.h.n2.ilk'), say(q.early_impulse_loss_fraction) ? pct(-q.early_impulse_loss_fraction * 100, 1) : null],
    [T('ui.h.n2.cukur'), n(q.pressure_dip_bar, 1, 'bar')],
    [T('ui.h.n2.kalan'), yuzde(q.residual_liquid_fraction)],
    [T('ui.h.n2.bitis'), n(q.liquid_exhausted_s, 2, 's')]]));
  const u = uyariListesi((y.warnings || []).map(w => ({ metin: w && w.code && window.I18N.has(w.code) ? TF(w.code, w.params || {}) : window.HibritKural.metin(w) }))); if (u) c.append(u);
}
