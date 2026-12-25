/* Nozul cidar ısı akısı: sınır tabakası çözülen türbülanslı 2B akış, üç ağ
   (hrma/cfd/wall_heat.py). Sayının gösterilip gösterilmeyeceğine sunucu karar
   verir (hrma/cfd/wall_heat_gate.py): sonuç (± band), yön gösterici ya da yok.
   Motorun Bartz değeri aynı istasyonlarda yanında çizilir.
   Cidar sıcaklığı: rejeneratif soğutmalı sıvıda soğutma hesabının istasyon
   eğrisi (aynı marş yeniden koşar, /api/regen-cooling), ötekilerde tek değer;
   varsayılanı motor hesabının cidar sıcaklığıdır. */
import { T, TF, nf, say } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { okuma } from './alan.js';
import { gonder, retMetni } from './kosu.js';
import { motorSozlugu, yol } from './kaynak.js';
import { isKos, kimlik } from './is.js';
import { ustel } from './bicim.js';
import cfd from './cfd.js';
import akis3b from './akis3b.js';
/* motor hesabının cidar sıcaklığı: sıvı (çözülmüş), hibrit ve katı (Bartz'ın referansı) */
const CIDAR_T = ['cooling_system.wall_temperature_solved_K', 'heat_transfer_analysis.gas_side_analysis.reference_wall_temperature', 'heat_transfer_analysis.wall_analysis.bartz_reference_wall_temperature_K'];
const cidarT = k => CIDAR_T.map(a => yol(motorSozlugu(k), a)).find(say);
const mars = k => { const m = motorSozlugu(k), g = yol(m, 'cooling_system.regen_supercritical.march_inputs') || yol(m, 'thermal_protection.station_march.march_inputs'); return g && say(g.throat_diameter) && say(g.exit_diameter) ? g : null; };
/* marş girdisi (SI) → ucun alanları (bar, mm); engine_march aynı marşı kurdurur */
const marsGovdesi = g => ({ chamber_pressure: g.chamber_pressure * 1e-5, chamber_temperature: g.chamber_temperature, throat_diameter: g.throat_diameter, expansion_ratio: (g.exit_diameter / g.throat_diameter) ** 2, gamma: g.gamma, molecular_weight: g.molecular_weight, coolant: g.coolant, coolant_mdot: g.coolant_mdot, coolant_inlet_temp: g.coolant_inlet_temp, coolant_inlet_pressure: g.coolant_inlet_pressure * 1e-5, n_channels: g.n_channels, channel_width: g.channel_width * 1e3, channel_height: g.channel_height * 1e3, wall_thickness: g.wall_thickness * 1e3, wall_material: g.wall_material, engine_march: g });
/* Gazın değdiği yüzey: T_aw − q/h_g. Kurum tabakası yoksa cidarın sıcak yüzüdür, varsa tabakanın yüzü. */
const yuzey = (c, zBogaz) => ({ z_m: c.x_mm.map(x => (x - c.x_throat_mm) * 1e-3 + zBogaz), T_K: c.T_recovery_K.map((T, i) => T - c.q_MW_m2[i] * 1e6 / c.h_gas_W_m2K[i]) });
const MW = 1e6, AYNI = ['P0_Pa', 'T0_K', 'gamma', 'R_J_per_kgK'];
const son = y => y.grids[y.grids.length - 1], olc = (y, a) => (y.validity || []).find(v => v.name === a) || {}, var_ = y => Array.isArray(y.heat_flux_W_m2);
const bogaz = y => y.r_m.indexOf(Math.min(...y.r_m)), X = y => { const b = y.z_m[bogaz(y)]; return y.z_m.map(z => (z - b) * 1e3); };
/* cidar bir yerde deneydekinden soğuk, başka yerde sıcaksa iki cümle birbirini yalanlar: tek cümle */
const SOGUK = 'wall_temperature_outside_test_range', SICAK = 'wall_hotter_than_test_range', cidarNedeni = l => l.includes(SOGUK) && l.includes(SICAK) ? l.filter(n => n !== SICAK).map(n => n === SOGUK ? 'wall_both_sides_of_test_range' : n) : l;
const cidarYazi = y => { const l = y.wall_temperature_K, a = Math.min(...l), b = Math.max(...l); return b - a < .5 ? nf(a, 0) : nf(a, 0) + '–' + nf(b, 0); };
const bartzNotu = y => { const [a, b] = y.bartz_test_deviation_percent || []; return say(a) ? [TF('ui.az.cw.bartzDeney', { a: nf(a, 0), b: nf(b, 0) })] : []; };
const kurumNotu = y => !y.kurum ? [] : [say(y.kurum) ? TF('ui.az.cw.kurum', { q: nf(y.kurum, 1) }) : T('ui.az.cw.kurumYok')];
const mw = v => nf(v / MW, v < 10 * MW ? 2 : 1), tepe = y => y.heat_flux_W_m2.indexOf(Math.max(...y.heat_flux_W_m2)), nedenler = y => { const [a, b] = y.test_deviation_percent || []; return cidarNedeni(y.wall_heat_flux_reasons || []).map(n => TF('ui.az.cw.n.' + n, { a: nf(Math.abs(a), 0), b: nf(b, 0) }, n)); };
export default {
  id: 'cidarisi', uc: () => '/api/analysis-jobs',
  uygun: k => akis3b.uygun(k),
  alanlar(k) { const o = cfd.alanlar(k), al = i => o.find(f => f.id === i), t = cidarT(k), g = mars(k); return [...(g ? [{ id: 'wall_source', ad: T('ui.az.cw.kaynak'), ipucu: T('ui.az.cw.kaynakI'), ana: true, sec: [['march', T('ui.az.cw.kaynakMars')], ['manual', T('ui.az.cw.kaynakElle')]], deger: 'march' }] : []), Object.assign({}, al('viscous_T_wall_K'), { ana: true, ipucu: T('ui.az.cw.duvarI'), deger: say(t) ? String(window.AnalysisDock.ui.sigFig(t)) : '' }), ...AYNI.map(al).filter(Boolean).map(f => Object.assign({}, f, { ana: false }))]; },
  sakla: v => ({ viscous_T_wall_K: v.wall_source === 'march' }),
  govde(k, v, egri) { const g = akis3b.govde(k, Object.assign({}, v, { model: 'inviscid', domain: 'full', level: 'coarse' })), o = {}; [...AYNI, 'nozzle_contour'].forEach(a => { o[a] = g[a]; }); o.wall_temperature_K = egri || v.viscous_T_wall_K; return o; },
  async soguma(k, h) { h.adim(T('ui.az.cw.adimMars')); const p = await gonder('/api/regen-cooling', marsGovdesi(mars(k)), h.sinyal), c = p.y && p.y.cooling; if (!p.ok || !c || !Array.isArray(c.x_mm)) throw new Error(retMetni(p.y, p.kod)); return c; },
  async kos(k, v, h) {
    const m = v.wall_source === 'march'; if (!m && !say(v.viscous_T_wall_K)) throw new Error(T('ui.az.cw.duvarT')); let egri = null, kurum = null;
    if (m) { const c = await this.soguma(k, h), q = this.govde(k, v).nozzle_contour.points; egri = yuzey(c, q.reduce((a, b) => b[1] < a[1] ? b : a)[0]); const d = c.carbon_deposit || {}; if (d.applied) kurum = yol(d, 'band.conservative.peak_heat_flux_MW_m2') || true; }
    const r = await isKos('wall_heat', this.govde(k, v, egri), h, k), y = r.y || {}; if (y.refused) throw new Error(window.I18N.has('ui.az.a3.ret.' + y.refused.code) ? TF('ui.az.a3.ret.' + y.refused.code, { alan: y.refused.field || '' }) : y.refused.message); if (!r.ok) throw new Error(retMetni(y, r.kod)); return Object.assign(y, { motor: k, kaynak: kimlik(k), cidar: m ? 'march' : 'manual', kurum });
  },
  yok: y => var_(y) ? null : { metin: T('ui.az.cw.yok'), satir: nedenler(y) },
  hukum(y) { const q = mw(y.heat_flux_W_m2[tepe(y)]); return y.wall_heat_flux_status === 'result' ? { ton: 'iyi', metin: TF('ui.az.cw.sonuc', { q, b: nf(y.wall_heat_flux_band_percent, 0) }) } : { ton: 'uyari', metin: TF('ui.az.cw.yon', { q }) }; },
  alt: y => TF('ui.az.cw.alt', { i: son(y).axial_cells, j: son(y).radial_cells, T: cidarYazi(y) }),
  ozet: y => var_(y) ? 'q ' + mw(y.heat_flux_W_m2[tepe(y)]) : '–',
  sayilar(y) { const i = tepe(y), g = olc(y, 'grid_change_percent'), p = olc(y, 'y_plus'); return [{ ad: T('ui.az.cw.tepe'), v: mw(y.heat_flux_W_m2[i]), b: 'MW/m²', alt: TF('ui.az.cw.tepeAlt', { x: nf(X(y)[i], 1) }) }, { ad: T('ui.az.cw.bartz'), v: mw(y.bartz_heat_flux_W_m2[bogaz(y)]), b: 'MW/m²', alt: T('ui.az.cw.bartzAlt') }, { ad: T('ui.az.cw.yplus'), v: say(p.value) ? 'y⁺ ' + nf(p.value, 1) : null, alt: TF('ui.az.cw.yplusAlt', { s: nf(p.high, 0) }) }, { ad: T('ui.az.cw.agFark'), v: say(g.value) ? nf(g.value, 1) : null, b: '%', alt: TF('ui.az.cw.agFarkAlt', { s: nf(g.high, 0) }) }]; },
  ciz(kap, y) {
    const x = X(y), q = y.heat_flux_W_m2.map(v => v / MW), b = y.bartz_heat_flux_W_m2.map(v => v / MW), e = document.createElement('div'); kap.ust.textContent = T('ui.az.cidarisi'); kap.sahne.replaceWith(e); kap.sahne = e;
    grafik(e, { x, y: q, xl: T('ui.az.cw.x'), yl: T('ui.az.cw.eksen'), renk: '#ffa63d', h: 340, okuEl: kap.oku, ekY: [0, ...b], cizgi2: { y: b, renk: '#9fd9d6', ad: 'Bartz' }, ref: [{ x: 0, ad: T('ui.p.bogaz') }], oku: i => okuma([['x', nf(x[i], 1), 'mm'], [T('ui.az.cw.akis'), nf(q[i], 2), 'MW/m²'], ['Bartz', nf(b[i], 2), 'MW/m²']]) });
    kap.not([...kurumNotu(y), ...nedenler(y), ...bartzNotu(y), T('ui.az.cw.dayanak')].join(' '));
  },
  ayrinti(y, ek) { ek.tablo(T('ui.az.ay.ag'), [T('ui.az.ay.eleman'), 'y⁺', T('ui.az.cw.tepe'), T('ui.az.cfd.kalinti')], y.grids.map(g => [`${g.axial_cells} × ${g.radial_cells}`, nf(g.y_plus_throat_max, 1), nf(g.peak_heat_flux_W_m2 / MW, 2) + ' MW/m²', ustel(Math.max(g.residual, g.turbulence_residual))])); }
};
