/* Nozul cidar ısı akısı: sınır tabakası çözülen türbülanslı 2B akış, üç ağ
   (hrma/cfd/wall_heat.py). Sayının gösterilip gösterilmeyeceğine sunucu karar
   verir (hrma/cfd/wall_heat_gate.py): sonuç (± band), yön gösterici ya da yok.
   Motorun Bartz değeri aynı istasyonlarda yanında çizilir. */
import { T, TF, nf, say } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { okuma } from './alan.js';
import { retMetni } from './kosu.js';
import { isKos, kimlik } from './is.js';
import { ustel } from './bicim.js';
import cfd from './cfd.js';
import akis3b from './akis3b.js';
const MW = 1e6, AYNI = ['P0_Pa', 'T0_K', 'gamma', 'R_J_per_kgK'];
const son = y => y.grids[y.grids.length - 1], olc = (y, a) => (y.validity || []).find(v => v.name === a) || {}, var_ = y => Array.isArray(y.heat_flux_W_m2);
const bogaz = y => y.r_m.indexOf(Math.min(...y.r_m)), X = y => { const b = y.z_m[bogaz(y)]; return y.z_m.map(z => (z - b) * 1e3); };
const mw = v => nf(v / MW, v < 10 * MW ? 2 : 1), tepe = y => y.heat_flux_W_m2.indexOf(Math.max(...y.heat_flux_W_m2)), nedenler = y => { const [a, b] = y.test_deviation_percent || []; return (y.wall_heat_flux_reasons || []).map(n => TF('ui.az.cw.n.' + n, { a: nf(Math.abs(a), 0), b: nf(b, 0) }, n)); };
export default {
  id: 'cidarisi', uc: () => '/api/analysis-jobs',
  uygun: k => akis3b.uygun(k),
  alanlar(k) { const o = cfd.alanlar(k), al = i => o.find(f => f.id === i); return [Object.assign({}, al('viscous_T_wall_K'), { ana: true }), ...AYNI.map(al).filter(Boolean).map(f => Object.assign({}, f, { ana: false }))]; },
  govde(k, v) { const g = akis3b.govde(k, Object.assign({}, v, { model: 'inviscid', domain: 'full', level: 'coarse' })), o = {}; [...AYNI, 'nozzle_contour'].forEach(a => { o[a] = g[a]; }); o.wall_temperature_K = v.viscous_T_wall_K; return o; },
  async kos(k, v, h) { if (!say(v.viscous_T_wall_K)) throw new Error(T('ui.az.cw.duvarT')); const r = await isKos('wall_heat', this.govde(k, v), h, k), y = r.y || {}; if (y.refused) throw new Error(window.I18N.has('ui.az.a3.ret.' + y.refused.code) ? TF('ui.az.a3.ret.' + y.refused.code, { alan: y.refused.field || '' }) : y.refused.message); if (!r.ok) throw new Error(retMetni(y, r.kod)); return Object.assign(y, { motor: k, kaynak: kimlik(k) }); },
  yok: y => var_(y) ? null : { metin: T('ui.az.cw.yok'), satir: nedenler(y) },
  hukum(y) { const q = mw(y.heat_flux_W_m2[tepe(y)]); return y.wall_heat_flux_status === 'result' ? { ton: 'iyi', metin: TF('ui.az.cw.sonuc', { q, b: nf(y.wall_heat_flux_band_percent, 0) }) } : { ton: 'uyari', metin: TF('ui.az.cw.yon', { q }) }; },
  alt: y => TF('ui.az.cw.alt', { i: son(y).axial_cells, j: son(y).radial_cells, T: nf(y.wall_temperature_K, 0) }),
  ozet: y => var_(y) ? 'q ' + mw(y.heat_flux_W_m2[tepe(y)]) : '–',
  sayilar(y) { const i = tepe(y), g = olc(y, 'grid_change_percent'), p = olc(y, 'y_plus'); return [{ ad: T('ui.az.cw.tepe'), v: mw(y.heat_flux_W_m2[i]), b: 'MW/m²', alt: TF('ui.az.cw.tepeAlt', { x: nf(X(y)[i], 1) }) }, { ad: T('ui.az.cw.bartz'), v: mw(y.bartz_heat_flux_W_m2[bogaz(y)]), b: 'MW/m²', alt: T('ui.az.cw.bartzAlt') }, { ad: T('ui.az.cw.yplus'), v: say(p.value) ? 'y⁺ ' + nf(p.value, 1) : null, alt: TF('ui.az.cw.yplusAlt', { s: nf(p.high, 0) }) }, { ad: T('ui.az.cw.agFark'), v: say(g.value) ? nf(g.value, 1) : null, b: '%', alt: TF('ui.az.cw.agFarkAlt', { s: nf(g.high, 0) }) }]; },
  ciz(kap, y) {
    const x = X(y), q = y.heat_flux_W_m2.map(v => v / MW), b = y.bartz_heat_flux_W_m2.map(v => v / MW), e = document.createElement('div'); kap.ust.textContent = T('ui.az.cidarisi'); kap.sahne.replaceWith(e); kap.sahne = e;
    grafik(e, { x, y: q, xl: T('ui.az.cw.x'), yl: T('ui.az.cw.eksen'), renk: '#ffa63d', h: 340, okuEl: kap.oku, ekY: [0, ...b], cizgi2: { y: b, renk: '#9fd9d6', ad: 'Bartz' }, ref: [{ x: 0, ad: T('ui.p.bogaz') }], oku: i => okuma([['x', nf(x[i], 1), 'mm'], [T('ui.az.cw.akis'), nf(q[i], 2), 'MW/m²'], ['Bartz', nf(b[i], 2), 'MW/m²']]) });
    kap.not([...nedenler(y), T('ui.az.cw.dayanak')].join(' '));
  },
  ayrinti(y, ek) { ek.tablo(T('ui.az.ay.ag'), [T('ui.az.ay.eleman'), 'y⁺', T('ui.az.cw.tepe'), T('ui.az.cfd.kalinti')], y.grids.map(g => [`${g.axial_cells} × ${g.radial_cells}`, nf(g.y_plus_throat_max, 1), nf(g.peak_heat_flux_W_m2 / MW, 2) + ' MW/m²', ustel(Math.max(g.residual, g.turbulence_residual))])); }
};
