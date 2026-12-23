/* Çalışma alanı ve Sonuç ekranının ortak grafikleri (sivi_veri.js modelinden) */
import { T, TF, nf, esc } from './cekirdek.js';
import { grafik, enb } from './grafik.js';
/* O/F taramasında yalnız tasarım noktası motorun, öbürleri ana odanın Isp'sidir (yanıtın iki ayrı tanımı) */
const ofNotu = m => m.anaIspV != null && m.ispV != null && Math.abs(m.anaIspV - m.ispV) > .05 ? TF('ui.s.ofNot', { motor: nf(m.ispV, 1), oda: nf(m.anaIspV, 1) }) : '';
/* çözücünün iki ayrı en iyi O/F'si: en yüksek vakum Isp'si ve (sabit oda basıncı, sabit boğaz) en yüksek itki katsayısı */
const enIyiNotu = m => { const a = m.y.optimal_mixture_ratio, b = m.y.optimal_mixture_ratio_thrust; return typeof a !== 'number' ? '' : TF(typeof b === 'number' && Math.abs(a - b) > .005 ? 'ui.s.enIyiOf2' : 'ui.s.enIyiOf', { a: nf(a, 2), b: nf(b, 2) }); };
const oku = l => l.filter(a => a[1] != null).map(([a, v, b]) => `${a ? `<span>${esc(a)}</span> ` : ''}${esc(v)}${b ? ` <span>${esc(b)}</span>` : ''}`).join('  ');
/* taramalar: eksen adları, imleç okuması, tasarım çizgisi, tepe işareti */
export const seriGrafikleri = m => { const s = m.SERI, o = {}, d = nf(m.pc, m.pc % 1 ? 1 : 0), rp = [{ x: m.pc, ad: TF('ui.s.tasarimPc', { v: d }) }], ro = [{ x: m.of, ad: TF('ui.s.tasarimOf', { v: nf(m.of, 2) }) }];
  const ek = (k, a, ad, g) => { if (g.x && g.y && g.y.length === g.x.length) (o[k] = o[k] || {})[a] = Object.assign({ hapAd: ad }, g); };
  const tepe = (x, y) => { if (!x || !y) return []; const i = enb(y); return i > 0 && i < x.length - 1 ? [{ x: x[i], y: y[i], tip: 'yildiz', ad: TF('ui.s.tepe', { v: nf(x[i], 1) }), yer: [0, -16, 'middle'] }] : []; };
  const I = s.irtifa, ir = (y, d, b) => ({ x: I.x, y, xl: T('ui.s.irtifa'), oku: i => oku([['', nf(I.x[i], 1), 'km'], ['', y[i] == null ? T('ui.verilmedi') : nf(y[i], d), y[i] == null ? '' : b]]) }); if (I.isp) ek('irtifa', 'isp', 'Isp', Object.assign(ir(I.isp, 1, 's'), { yl: T('ui.s.isp') })); if (I.itki) ek('irtifa', 'itki', T('ui.itki'), Object.assign(ir(I.itki, 2, 'kN'), { yl: T('ui.s.itki') }));
  const O = s.of, of = (y, d, b) => ({ x: O.x, y, xl: T('ui.s.of'), ref: ro, isaret: tepe(O.x, y), oku: i => oku([['O/F', nf(O.x[i], 2)], ['', nf(y[i], d), b]]) }); if (O.isp) ek('of', 'isp', 'Isp', Object.assign(of(O.isp, 1, 's'), { yl: T('ui.s.vakumIsp'), not: [ofNotu(m), enIyiNotu(m)].filter(Boolean).join(' ') })); if (O.c) ek('of', 'c', 'c*', Object.assign(of(O.c, 0, 'm/s'), { yl: T('ui.s.cstar') }));
  const C = s.pc, pc = (y, d, b) => ({ x: C.x, y, xl: T('ui.s.pc'), ref: rp, oku: i => oku([['', nf(C.x[i], C.x[i] % 1 ? 1 : 0), 'bar'], ['', nf(y[i], d), b]]) }); if (C.isp) ek('pc', 'isp', 'Isp', Object.assign(pc(C.isp, 2, 's'), { yl: T(m.anaIspV != null ? 'ui.s.anaIsp' : 'ui.s.vakumIsp') })); if (C.dt) ek('pc', 'dt', T('ui.s.bogazCapKisa'), Object.assign(pc(C.dt, 1, 'mm'), { yl: T('ui.s.bogazCap') })); if (C.f) ek('pc', 'f', T('ui.s.itkiBogazKisa'), Object.assign(pc(C.f, 1, 'kN'), { yl: T('ui.s.itkiBogaz') })); return o; };
const istOku = m => i => { const s = m.M.ist[i]; return oku([[T('ui.istasyon'), `${i + 1}/${m.M.ist.length}`], ['x', nf(s.x), 'mm'], ['A/A*', s.A == null ? null : nf(s.A, 2)], ['Mach', s.M == null ? null : nf(s.M, 2)], ['T', s.T == null ? null : nf(s.T), 'K'], ['q', s.q == null ? T('ui.verilmedi') : nf(s.q), s.q == null ? '' : 'kW/m²']]); };
/* istasyon serisi: gaz tarafı alanı, oda için tek değer, boğaz tepesi */
export function istGrafigi(el, m, alan, ek) {
  const M = m.M, A = m.ALAN[alan], q = alan === 'q' && m.tepeQ != null;
  grafik(el, Object.assign({ x: M.ist.map(s => s.x), y: M.ist.map(s => s[alan]), xl: T('ui.eksenelKonum'), yl: A.tam + (A.birim ? ` (${A.birim})` : ''), renk: alan === 'M' ? '#eef3f5' : '#ffa63d', xd: [0, M.L], ekY: [q ? m.tepeQ : null, A.oda].filter(v => v != null), duz: A.oda != null ? { a: 0, b: M.Lc, y: A.oda, ad: `${A.odaNot}, ${nf(A.oda)} ${A.birim}`, kisa: `${T('ui.p.oda')} ${nf(A.oda)}` } : null, isaret: q ? [{ x: M.xT, y: m.tepeQ, tip: 'gunes', ad: `${T('ui.p.bogaz')} ${nf(m.tepeQ)} kW/m²`, yer: [14, 1, 'start'] }] : [], oku: istOku(m) }, ek));
}
