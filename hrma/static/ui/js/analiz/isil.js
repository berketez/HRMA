/* 2B geçici ısıl FEA: iki adım. Önce /api/analysis/wall-profile (h(z)), sonra
   /api/fea/thermal; gövdeler ThermalFeaPanel'in kurucusundan. */
import { $, T, TF, nf, say, SRV } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { Ag, cubuk, okuma } from './alan.js';
import { cidarSahnesi, malzeme } from './cidar.js';
import { gonder, retMetni } from './kosu.js';
import { isKos } from './is.js';
import { motorSozlugu, yol } from './kaynak.js';
import { nozulCidarNotu, nozulParcaNotu, bogazSicaklikNotu, birlestir } from './kiyas.js';
const TP = () => window.ThermalFeaPanel;
const PASIF = /^(natural|none|uncooled|radiation|radiative|heat_sink)$/i;
export default {
  id: 'isil', uc: () => '/api/fea/thermal',
  /* çözücü dış yüzü ısı geçirmez alır: soğutucu taşıyan cidar bu modelle çözülmez */
  uygun: k => { const m = motorSozlugu(k), s = k.tur === 'liquid' ? m.cooling_type : null; if (s === 'ablative') { /* model astarsız çıplak cidarı çözerdi: "cidar eriyor" derdi */ const t = yol(m, 'thermal_protection.passive_thermal_protection.chamber_liner.thickness'); return T('ui.az.isi.ablatif') + (say(t) ? ' ' + TF('ui.az.isi.ablatifAstar', { v: nf(t, 2) }) : ''); } if (s && !PASIF.test(String(s))) { const t = yol(m, 'structural_analysis.chamber_structure.wall_layers') || [], a = Array.isArray(t) ? t.find(l => l && l.role === 'liner') : null; return T('ui.az.isi.sogutmali') + (a && say(a.max_temperature_K) ? ' ' + TF('ui.az.isi.astar', { v: nf(a.max_temperature_K, 0) }) : ''); } window.AnalysisDock._setMotorType(k.tur); const b = TP()._buildWallProfileBody(k.sonuc); return b.missing.length ? TF('ui.az.eksikAlan', { alan: b.missing.map(a => (window.HRMAReject && window.HRMAReject.etiket(a)) || a).join(', ') }) : null; },
  alanlar: () => [{ id: 'ortam', ad: T('ui.az.isi.ortam'), ipucu: T('panel.feaT.help.ambient', ''), birim: 'K', ana: true, deger: '293.15' }],
  profilGovdesi(k) { window.AnalysisDock._setMotorType(k.tur); return TP()._buildWallProfileBody(k.sonuc).body; },
  govde(k, v, profil) { const g = { motor_results: motorSozlugu(k), axial_profile: profil }; if (say(v.ortam)) g.ambient_temperature_K = v.ortam; return g; },
  async kos(k, v, h) {
    h.adim(T('ui.az.isi.adim1')); const p = await gonder('/api/analysis/wall-profile', this.profilGovdesi(k), h.sinyal), w = p.y.wall_profile; if (!p.ok || p.y.status !== 'success') throw new Error(retMetni(p.y, p.kod)); if (!w || !Array.isArray(w.x_mm) || !w.x_mm.length) throw new Error(T('feaT.profileEmpty'));
    h.adim(T('ui.az.isi.adim2')); let r = await isKos('fea_thermal', this.govde(k, v, w), h, k); const z = ((r.y || {}).fea || {}).spatial_convergence || {}, l = (z.levels || [])[0]; /* merdiven yakınsamadıysa hüküm verilmez; bir kez, yalnız daha sık ağla */ if (z.converged === false && l) { h.adim(T('ui.az.isi.adimSik')); r = await isKos('fea_thermal', Object.assign(this.govde(k, v, w), { n_axial: Math.round(1.5 * l.n_axial), n_radial: Math.round(1.5 * l.n_radial) }), h, k); } if (!r.y.fea) throw new Error(retMetni(r.y, r.kod)); return { fea: r.y.fea, profil: w };
  },
  yok(y) { const vm = TP().buildViewModel(y.fea); if (vm.mode === 'ok' && vm.grid_consistent) return null; return { metin: vm.mode === 'not_modelled' ? T('ui.az.modelYok') : T('ui.az.alanYok'), satir: [].concat((vm.missing || []).map(String), vm.reason ? [SRV(vm.reason)] : []) }; },
  hukum(y) {
    const f = y.fea, L = f.material_limits || {}, t = (f.scalars || {}).peak_wall_T_K, p = { T: nf(t), A: nf(L.allowable_temperature_K), E: nf(L.melting_point_K) };
    if (L.exceeds_melting === true) return { ton: 'kotu', metin: TF('ui.az.isi.erir', p) }; const m = yol(motorSozlugu({ sonuc: window.currentResults || {} }), 'nozzle_material_analysis.throat_thermal.throat_wall_temperature_K'); /* motorun kararlı değeri sınırın altındaysa iki ekran ayrı hüküm vermez */ if (L.exceeds_allowable === true && say(m) && m < L.allowable_temperature_K) return { ton: 'uyari', metin: TF('ui.az.isi.sinirda', Object.assign(p, { m: nf(m) })) }; if (L.exceeds_allowable === true) return { ton: 'kotu', metin: TF('ui.az.isi.asar', p) };
    if (L.verdict_withheld === true || L.exceeds_allowable !== false) return { ton: 'uyari', metin: TF('ui.az.isi.hukumYok', p) };
    return { ton: 'iyi', metin: TF('ui.az.isi.altinda', p) };
  },
  alt: y => TF('ui.az.isi.alt', { t: nf(y.fea.scalars.burn_time_s, 1) }), ozet: y => say((y.fea.scalars || {}).peak_wall_T_K) ? nf(y.fea.scalars.peak_wall_T_K) + ' K' : '–',
  sayilar(y) { const f = y.fea, s = f.scalars || {}, L = f.material_limits || {}, z = f.spatial_convergence || {}; return [{ ad: T('ui.az.isi.tepe'), v: nf(s.peak_wall_T_K), b: 'K', alt: birlestir(TF('ui.az.isi.tepeAlt', { t: nf(s.peak_time_s, 1), z: nf(s.inner_surface_peak_z_m * 1e3) }), bogazSicaklikNotu()) }, { ad: T('ui.az.isi.izin'), v: nf(L.allowable_temperature_K), b: 'K', alt: TF('ui.az.isi.erime', { v: nf(L.melting_point_K) }) }, { ad: T('ui.az.isi.isi'), v: say(yol(f, 'energy.Q_inner_J')) ? nf(f.energy.Q_inner_J / 1e3) : null, b: 'kJ', alt: T('ui.az.isi.isiAlt') }, { ad: T('ui.az.yap.cidar'), v: nf(s.wall_thickness_m * 1e3, 2), b: 'mm', alt: birlestir(malzeme(s.material_key), nozulCidarNotu(s.wall_thickness_m * 1e3), f.engine_layout === 'liquid' ? '' : nozulParcaNotu(s.wall_thickness_m * 1e3) || T('ui.az.isi.tekParca')) }]; },
  ciz(kap, y) {
    const f = y.fea, vm = TP().buildViewModel(f), ag = new Ag(vm.grid), D = vm.temperature_K, l = D.flat().filter(say), A = { min: Math.min(...l), max: Math.max(...l), rampa: 'sicak', tam: T('ui.az.isi.alanTam') }; kap.ust.innerHTML = cubuk(A, 0); const S = cidarSahnesi(kap.sahne, { ag, deger: () => D, A: () => A, odak: () => ag.enBuyuk(D), okuEl: kap.oku, ad: T('ui.az.isi.gorselAd'), satir: (i, j) => [[T('ui.sicaklik'), nf(D[j][i]), 'K']] }); kap.birak(() => S.birak()); kap.not(T('ui.az.isi.bartzSinir'));
    const h = vm.history, izin = (f.material_limits || {}).allowable_temperature_K; if (h) { const n = h.times_s.length, a = Math.max(1, Math.floor(n / 600)), q = h.times_s.map((_, i) => i).filter(i => i % a === 0 || i === n - 1), x = q.map(i => h.times_s[i]), t = q.map(i => h.peak_T_K[i]); kap.altBaslik(T('ui.az.isi.gecmis')); grafik(kap.graf(), { x, y: t, xl: T('ui.az.zaman'), yl: T('ui.az.isi.gecmisEksen'), renk: '#ffa63d', h: 168, okuEl: kap.oku2, ekY: say(izin) ? [izin] : [], duz: say(izin) ? { a: 0, b: x[x.length - 1], y: izin, ad: TF('ui.az.isi.izinCizgi', { v: nf(izin) }), kisa: T('ui.az.isi.izin') } : null, oku: i => okuma([['t', nf(x[i], 2), 's'], [T('ui.sicaklik'), nf(t[i]), 'K']]) }); }
  },
  ayrinti(y, ek) {
    const f = y.fea, vm = TP().buildViewModel(f), U = window.AnalysisDock.ui, z = f.spatial_convergence || {}, I = vm.inner; ek.metinler(T('ui.az.ay.uyari'), vm.warnings.map(w => U.warnText(w)));
    if (I) ek.grafik(T('ui.az.isi.icYuz'), { x: I.z_m.map(v => v * 1e3), y: I.T_K, xl: T('ui.az.nozulKonumu'), yl: T('ui.az.isi.icYuzEksen'), h: 200, oku: i => okuma([['z', nf(I.z_m[i] * 1e3, 1), 'mm'], [T('ui.sicaklik'), nf(I.T_K[i]), 'K']]) });
    if (Array.isArray(z.levels)) ek.tablo(T('ui.az.ay.ag'), [T('ui.az.ay.eleman'), T('ui.az.isi.tepe')], z.levels.map(l => [`${l.n_axial} × ${l.n_radial}`, nf(l.peak_wall_T_K, 1) + ' K'])); ek.metinler(T('ui.az.ay.cozucu'), [z.declaration, yol(f, 'time_step.beyan'), vm.bc.outer, vm.bc.inner].filter(Boolean)); ek.metinler(T('ui.az.ay.modelde'), vm.not_modelled);
  }
};
