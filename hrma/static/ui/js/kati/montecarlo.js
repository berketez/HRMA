/* Monte Carlo: imalat dağılımının itki, Isp, süre ve basınca etkisi.
   POST /api/solid-monte-carlo; gövde formun gövdesi + n_samples (eski sayfa
   runSolidMonteCarlo). Yalnız ekrandaki hesabın formuyla koşar. */
import { $, T, TF, nf, pct, esc, say, SRV } from '../cekirdek.js';
import * as F from './form.js';
import { barutAdi } from './veri.js';

const DURUM = { mc: null, kosu: null, not: '', hata: false, calisiyor: false, n: null };
export const mcDurumu = () => DURUM;
/* motor yeniden hesaplandı: önceki dağılım başka bir tasarımınsa silinir */
export function kosuDegisti(kayit) {
  if (!DURUM.kosu || DURUM.kosu === kayit) return;
  const d = window.FlightHandoff ? window.FlightHandoff.changedMotorFields(DURUM.kosu.form, kayit.form, DURUM.kosu.results) : null;
  if (d && !d.length) { DURUM.kosu = kayit; return; }
  Object.assign(DURUM, { mc: null, kosu: null, not: T('solid.msg.mc_stale_design'), hata: false });
}
export function mcSifirla() { Object.assign(DURUM, { mc: null, kosu: null, not: '', hata: false }); }
const yuzde = (v, d = 1) => pct(v, d).replace('+', '');

/* örneklerin sayımı: Freedman–Diaconis kutu genişliği */
function kutula(l) {
  const s = l.filter(say).sort((a, b) => a - b), n = s.length, q = f => s[Math.min(n - 1, Math.floor(f * n))], h = 2 * (q(.75) - q(.25)) / Math.cbrt(n) || (s[n - 1] - s[0]) || 1, k = Math.max(6, Math.min(24, Math.ceil((s[n - 1] - s[0]) / h))), a = s[0], g = ((s[n - 1] - a) || 1) / k, c = Array(k).fill(0);
  s.forEach(v => { c[Math.min(k - 1, Math.floor((v - a) / g))]++; });
  return { a, g, c, n };
}
function histogram(el, l, st, { ad, b, d, renk }) {
  const K = kutula(l), ciz = () => {
    const W = el.clientWidth, H = 210; if (!W) return;
    const p = { t: 28, r: 14, b: 44, l: 40 }, enb = Math.max(...K.c), son = K.a + K.g * K.c.length, X = v => p.l + (v - K.a) / (son - K.a) * (W - p.l - p.r), Y = v => H - p.b - v / enb * (H - p.t - p.b), tik = W < 380 ? 3 : 5;
    let s = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(ad)}"><text class="ad" x="${p.l}" y="13">${esc(T('ui.kt.mc.ornek'))}</text>`;
    [0, Math.round(enb / 2), enb].forEach(v => { s += `<path d="M${p.l} ${Y(v).toFixed(1)}H${W - p.r}" stroke="rgba(222,238,244,.1)"/><text x="${p.l - 8}" y="${(Y(v) + 4).toFixed(1)}" text-anchor="end">${v}</text>`; });
    K.c.forEach((v, i) => { const x = X(K.a + i * K.g), w = X(K.a + (i + 1) * K.g) - x; if (v) s += `<rect x="${(x + 1).toFixed(1)}" y="${Y(v).toFixed(1)}" width="${Math.max(1, w - 2).toFixed(1)}" height="${(Y(0) - Y(v)).toFixed(1)}" fill="${renk}" rx="1.5"/>`; });
    for (let i = 0; i < tik; i++) { const v = K.a + (son - K.a) * i / (tik - 1); s += `<text x="${X(v).toFixed(1)}" y="${H - p.b + 18}" text-anchor="${i ? i === tik - 1 ? 'end' : 'middle' : 'start'}">${nf(v, d)}</text>`; }
    if (say(st.nominal) && st.nominal >= K.a && st.nominal <= son) { const x = X(st.nominal), sg = x > W - 130; s += `<path d="M${x.toFixed(1)} ${p.t - 8}V${H - p.b}" stroke="#eef3f5" stroke-width="1.5" stroke-dasharray="6 4"/><text class="im" x="${(x + (sg ? -7 : 7)).toFixed(1)}" y="${p.t}" text-anchor="${sg ? 'end' : 'start'}">${esc(TF('ui.kt.mc.nominal', { v: nf(st.nominal, d) + ' ' + b }))}</text>`; }
    el.className = 'graf'; el.innerHTML = s + `<text class="ad" x="${W - p.r}" y="${H - 6}" text-anchor="end">${esc(ad)} (${b})</text></svg>`;
  };
  new ResizeObserver(ciz).observe(el); ciz();
}

export function mcKur(kap, sema, yenile) {
  const D = DURUM, mc = D.mc, a = sema.monte_carlo.nitelik, h = document.createElement('div');
  h.innerHTML = `<header class="pbas"><div><h2></h2><p></p></div><div class="mcf"><label for="mc_n_samples">${esc(T('ui.kt.mc.sayi'))}</label><span class="k"><input id="mc_n_samples" type="number" step="1" min="${esc(a.min)}" max="${esc(a.max)}" value="${esc(D.n == null ? a.value : D.n)}"></span><button class="dug ana" data-kos></button></div></header><p class="mcn" role="status" hidden></p><div class="mcg"></div>`;
  kap.replaceChildren(...h.childNodes);
  const b = $('[data-kos]', kap), n = $('.mcn', kap), sr = mc && mc.success_rate_percent;
  $('h2', kap).textContent = mc ? TF('ui.kt.mc.bas', { v: yuzde(sr), n: mc.n_samples }) : T('ui.kt.mc.once');
  $('.pbas p', kap).textContent = mc ? olcut(mc) : T('ui.kt.mc.ne');
  b.textContent = T(D.calisiyor ? 'ui.kt.mc.kosuyor' : 'ui.kt.mc.kos'); b.disabled = D.calisiyor;
  n.hidden = !D.not; n.textContent = D.not; n.classList.toggle('hata', D.hata);
  b.onclick = () => kos(+a.min, +a.max, $('#mc_n_samples', kap).value, yenile);
  if (!mc) return;
  const g = $('.mcg', kap); g.innerHTML = `<div class="ikili"><figure><h3>${esc(T('ui.kt.mc.itki'))}</h3><div data-hi></div></figure><figure><h3>${esc(T('ui.kt.mc.isp'))}</h3><div data-hs></div></figure></div><table class="ceat"><thead><tr><th></th>${['nominal', 'ort', 'cv', 'aralik'].map(k => `<th>${esc(T('ui.kt.mc.t.' + k))}</th>`).join('')}</tr></thead><tbody>${[['ui.kt.mc.itki', mc.thrust, 0, 'N'], ['ui.kt.mc.isp', mc.isp, 1, 's'], ['ui.k.yanma', mc.burn_time, 2, 's'], ['ui.kt.tepeBasinc', mc.max_pressure, 1, 'bar']].map(([k, s, d, u]) => s && say(s.mean) ? `<tr><td>${esc(T(k))}</td><td>${nf(s.nominal, d)} ${u}</td><td>${nf(s.mean, d)} ± ${nf(s.std, d)}</td><td>${yuzde(s.cv_percent)}</td><td>${nf(s.p5, d)}–${nf(s.p95, d)}</td></tr>` : '').join('')}</tbody></table>`;
  const H = mc.histograms || {};
  if (Array.isArray(H.thrust) && H.thrust.length) histogram($('[data-hi]', g), H.thrust, mc.thrust || {}, { ad: T('ui.kt.mc.itki'), b: 'N', d: 0, renk: '#ffa63d' });
  if (Array.isArray(H.isp) && H.isp.length) histogram($('[data-hs]', g), H.isp, mc.isp || {}, { ad: T('ui.kt.mc.isp'), b: 's', d: 1, renk: '#4fdcf0' });
  [[mc.n_failed_runs, 'solid.js.mc_failed_runs', { n: mc.n_failed_runs }], [mc.n_safety_limit_runs, 'solid.js.mc_safety_limit_runs', { n: mc.n_safety_limit_runs, total: mc.n_failed_runs }]].forEach(([v, k, p]) => { if (v > 0) { const e = document.createElement('p'); e.className = 'mcn'; e.textContent = TF(k, p); g.append(e); } });
}
/* kabul ölçütü: sayılar ucun makine alanından, cümle sözlükten */
function olcut(mc) {
  const k = mc.criteria_detail || {}, s = v => { const x = Number(Number(v).toPrecision(6)); return nf(x, (String(x).split('.')[1] || '').length); }, y = v => s(v * 100);
  if (!['thrust_band_rel', 'isp_band_rel', 'max_pressure_factor', 'burn_rate_a_rel_sigma', 'burn_rate_n_abs_sigma', 'density_rel_sigma', 'c_star_rel_sigma'].every(a => say(k[a]))) return mc.criteria ? String(SRV(mc.criteria)) : '';
  return TF('solid.msg.mc_criteria', { thrust: y(k.thrust_band_rel), isp: y(k.isp_band_rel), pmax: s(k.max_pressure_factor), a: y(k.burn_rate_a_rel_sigma), n: s(k.burn_rate_n_abs_sigma), rho: y(k.density_rel_sigma), cstar: y(k.c_star_rel_sigma), law: k.burn_rate_law ? TF('solid.msg.mc_criteria_law', { law: barutAdi(k.burn_rate_law) }) : '' });
}

async function kos(lo, hi, ham, yenile) {
  const D = DURUM, kimlik = window.ucusHesapFormu || null, form = F.govde(), yaz = (m, hata = false) => { D.not = m; D.hata = hata; yenile(); };
  if (D.calisiyor) return;
  if (!kimlik || kimlik.results !== window.currentResults) return yaz(T('solid.msg.mc_needs_calc'));
  const degisen = window.FlightHandoff.changedMotorFields(kimlik.form, form, kimlik.results) || [];
  if (degisen.length) return yaz(TF('solid.msg.mc_stale_motor', { fields: degisen.map(F.alanAdi).join(', ') }));
  /* Boğaz girdisi: Monte Carlo ucu tasarım basıncını ister; motorun çözdüğü basınç gider (aynı boğaz). */
  if (form.fixed_throat_diameter_mm !== undefined) { form.chamber_pressure = kimlik.results.chamber_pressure; delete form.fixed_throat_diameter_mm; }
  const t = String(ham).trim(), n = t === '' ? null : Number(t);
  if (n !== null && (!Number.isInteger(n) || n < lo || n > hi)) return yaz(TF('solid.msg.mc_sample_count_range', { min: lo, max: hi }), true);
  D.n = n; D.not = ''; D.calisiyor = true; yenile();
  try {
    if (n !== null) form.n_samples = n;
    const r = await fetch('/api/solid-monte-carlo', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(form) }), mc = await r.json();
    if (!r.ok || mc.status !== 'success') throw new Error(hataMetni(mc, r.status));
    const simdi = window.ucusHesapFormu;
    if (simdi !== kimlik && (window.FlightHandoff.changedMotorFields(kimlik.form, simdi && simdi.form, kimlik.results) || ['?']).length) { Object.assign(D, { mc: null, kosu: null, not: T('solid.msg.mc_stale_design'), hata: false }); return; }
    Object.assign(D, { mc, kosu: simdi, not: '', hata: false });
  } catch (e) { Object.assign(D, { mc: null, kosu: null, not: T('solid.msg.monte_carlo_error') + e.message, hata: true }); } finally { D.calisiyor = false; yenile(); }
}
function hataMetni(mc, durum) {
  if (mc.error === 'solid_monte_carlo_time_budget_exceeded') return say(mc.seconds_per_sample) && say(mc.samples_fitting_budget) ? TF('solid.msg.mc_budget_exceeded', { n: mc.n_samples, budget: nf(mc.budget_s), done: mc.n_samples_completed, per: nf(mc.seconds_per_sample, 2), fit: mc.samples_fitting_budget }) : TF('solid.msg.mc_budget_exceeded_unmeasured', { n: mc.n_samples, budget: nf(mc.budget_s), done: mc.n_samples_completed });
  const g = Object.assign({}, mc);
  if (mc.error === 'solid_monte_carlo_missing_inputs' && Array.isArray(mc.missing_fields)) { g.message = TF('solid.msg.monte_carlo_missing_inputs', { fields: mc.missing_fields.map(F.alanAdi).join(', ') }); delete g.missing_fields; }
  return window.HRMAReject ? window.HRMAReject.metni(g, durum) : g.message || mc.error || 'HTTP ' + durum;
}
