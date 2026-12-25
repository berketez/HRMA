/* Zaman serileri: itki, oda basıncı, yanma alanı, Kn, debi (yanıtın thrust_curve bloğu). */
import { T, nf, esc } from '../cekirdek.js';
import { grafik } from '../grafik.js';

export const SERI = {
  F: { ad: 'ui.kt.g.itki', y: 'ui.kt.y.itki', renk: '#ffa63d', d: 0, b: 'N', son: 'F' }, p: { ad: 'ui.kt.g.basinc', y: 'ui.kt.y.basinc', renk: '#eef3f5', d: 1, b: 'bar', son: 'p' },
  A: { ad: 'ui.kt.g.alan', y: 'ui.kt.y.alan', renk: '#ffa63d', d: 1, b: 'cm²' }, Kn: { ad: 'ui.kt.g.kn', y: 'ui.kt.y.kn', renk: '#4fdcf0', d: 1, b: '' }, mdot: { ad: 'ui.kt.g.debi', y: 'ui.kt.y.debi', renk: '#eef3f5', d: 3, b: 'kg/s' }
};
/* tükeniş noktası yalnız çözücünün beyan ettiği iki seriye eklenir (burnout_end) */
export function noktalar(m, k) {
  const E = m.E, S = SERI[k], y = E && E[k];
  if (!y) return null;
  const v = S.son && E.son && E.son[S.son] != null && E.son.t >= E.t[E.t.length - 1] ? E.son[S.son] : null;
  return v == null ? { x: E.t, y } : { x: [...E.t, E.son.t], y: [...y, v] };
}
export function seri(el, m, k, ek = {}) {
  const S = SERI[k], n = noktalar(m, k);
  if (!n) { if (el._ro) { el._ro.disconnect(); el._ro = null; } el.className = 'gbos'; el.style.height = (ek.h || 200) + 'px'; el.textContent = T(k === 'Kn' ? 'ui.kt.knYok' : 'ui.seriYok'); return null; }
  grafik(el, Object.assign({ x: n.x, y: n.y, xl: T('ui.kt.zamanEks'), yl: T(S.y), renk: S.renk, xd: [0, Math.max(m.E.tb, n.x[n.x.length - 1])], oku: i => `${nf(n.x[i], 2)} <span>s</span>  ${n.y[i] == null ? esc(T('ui.verilmedi')) : nf(n.y[i], S.d) + (S.b ? ` <span>${S.b}</span>` : '')}` }, ek));
  return n;
}
