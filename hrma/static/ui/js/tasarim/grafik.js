/* Kütle ⟷ özgül itki. Dolu işaret: seçilen ölçütlerin hepsinde birden onu geçen
   başka tasarım yok (yanıtın kendi 'pareto' kümesi; burada yeniden hesaplanmaz). */
import { $, $$, T, nf, esc } from '../cekirdek.js';
import { mimari, sekil, RENK, isaret, SINIF } from './adlar.js';

const PAY = { sol: 46, sag: 14, ust: 12, alt: 46 };
function adimlar(a, b, n) {
  const h = (b - a) / n, u = 10 ** Math.floor(Math.log10(h)), s = [1, 2, 5, 10].map(k => k * u).find(x => x >= h), o = [];
  for (let v = Math.ceil(a / s - 1e-9) * s; v <= b + 1e-9; v += s) o.push(+v.toFixed(9));
  return o;
}
const aralik = l => { const a = Math.min(...l), b = Math.max(...l), p = (b - a || Math.abs(a) * .1 || 1) * .06; return [a - p, b + p]; };

export function ciz(kap, R, secili, sec) {
  const P = R.feasible, W = Math.max(280, kap.clientWidth), H = Math.max(260, kap.clientHeight - 22), cephe = new Set(R.pareto.map(p => p.id));
  const [x0, x1] = aralik(P.map(p => p.metrics.loaded_mass_kg)), [y0, y1] = aralik(P.map(p => p.metrics.isp_s));
  const X = v => PAY.sol + (v - x0) / (x1 - x0) * (W - PAY.sol - PAY.sag), Y = v => H - PAY.alt - (v - y0) / (y1 - y0) * (H - PAY.alt - PAY.ust); let s = '';
  adimlar(y0, y1, 5).forEach(v => { s += `<line x1="${PAY.sol}" x2="${W - PAY.sag}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="kil"/><text x="${PAY.sol - 8}" y="${(Y(v) + 4).toFixed(1)}" text-anchor="end">${nf(v, v % 1 ? 1 : 0)}</text>`; });
  adimlar(x0, x1, Math.max(3, Math.min(7, Math.floor(W / 95)))).forEach(v => { s += `<text x="${X(v).toFixed(1)}" y="${H - PAY.alt + 19}" text-anchor="middle">${nf(v, v % 1 ? 1 : 0)}</text>`; });
  s += `<line x1="${PAY.sol}" x2="${W - PAY.sag}" y1="${H - PAY.alt}" y2="${H - PAY.alt}" class="eks"/><text class="ad" x="${W - PAY.sag}" y="${H - 6}" text-anchor="end">${esc(T('ui.tu.eksenKutle'))}</text>`;
  [...P].sort((a, b) => (cephe.has(a.id) - cephe.has(b.id)) || ((a.id === secili) - (b.id === secili))).forEach(p => {
    const on = cephe.has(p.id), r = RENK[p.motor_class], a = mimari(p.architecture), m = p.metrics;
    s += `<g class="nokta" data-id="${esc(p.id)}" tabindex="0" role="button" aria-label="${esc(`${a.itici}, ${a.duzen}: ${nf(m.loaded_mass_kg, 1)} kg, ${nf(m.isp_s, 1)} s`)}" transform="translate(${X(m.loaded_mass_kg).toFixed(1)} ${Y(m.isp_s).toFixed(1)})"><circle class="hedef" r="12"/><g ${on ? `fill="${r}" stroke="var(--zemin)" stroke-width="1.5"` : `fill="none" stroke="${r}" stroke-width="1.5" opacity=".65"`}>${sekil(p.motor_class, on ? 6 : 4.5)}</g>${p.id === secili ? '<circle r="11" class="halka"/>' : ''}</g>`; });
  kap.innerHTML = `<p class="teks">${esc(T('ui.tu.eksenIsp'))}</p><svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="group" aria-label="${esc(T('ui.tu.grafik'))}">${s}</svg><div class="tipucu" role="status" hidden></div>`;
  const ip = $('.tipucu', kap), goster = g => { const p = P.find(q => q.id === g.dataset.id), a = mimari(p.architecture), b = g.getBoundingClientRect(), k = kap.getBoundingClientRect(); ip.replaceChildren(...[`${nf(p.metrics.loaded_mass_kg, 1)} kg · ${nf(p.metrics.isp_s, 1)} s`, a.itici, a.duzen].map((t, i) => { const e = document.createElement(i ? 'span' : 'b'); e.textContent = t; return e; })); ip.hidden = false; ip.style.left = Math.max(0, Math.min(k.width - ip.offsetWidth, b.left - k.left + b.width / 2 - ip.offsetWidth / 2)) + 'px'; const u = b.top - k.top - ip.offsetHeight - 6; ip.style.top = (u < 0 ? b.bottom - k.top + 6 : u) + 'px'; };
  $$('.nokta', kap).forEach(g => { g.onclick = () => sec(g.dataset.id); g.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); sec(g.dataset.id, true); } }; g.onpointerenter = g.onfocus = () => goster(g); g.onpointerleave = g.onblur = () => { ip.hidden = true; }; });
}
export function lejant(R) {
  const k = [...new Set(R.feasible.map(p => p.motor_class))], d = f => `<svg class="tis" viewBox="-7 -7 14 14" aria-hidden="true"><circle r="4.8" ${f ? 'fill="var(--kul)"' : 'fill="none" stroke="var(--kul)" stroke-width="1.5"'}/></svg>`;
  return `<div class="tlej">${k.map(c => `<span>${isaret(c)}${esc(SINIF(c))}</span>`).join('')}<span>${d(1)}${esc(T('ui.tu.cephe'))}</span><span>${d(0)}${esc(T('ui.tu.oteki'))}</span></div>`;
}
