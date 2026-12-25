/* 2B yapısal FEA: gövde { motor_results } (eski FeaPanel ile aynı), görünüm
   modeli FeaPanel.buildViewModel, hüküm sınıfı Merkez kiracısının. */
import { cidarEksik } from '../sivi_veri.js';
import { $, T, TF, nf, say, SRV, hap, hapBagla } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { Ag, cubuk, okuma } from './alan.js';
import { cidarSahnesi, istasyonUcu, dilim, malzeme, nozulEti } from './cidar.js';
import { retMetni } from './kosu.js';
import { isKos } from './is.js';
import { yol } from './kaynak.js';
import { nozulCidarNotu, nozulGerekNotu, birlestir } from './kiyas.js';
const KIRACI = () => window.FeaCenterTenants.structural;
let secili = 'vm';
const katman = f => { const t = f.two_layer; if (!t || !t.solved || !Array.isArray(t.layers)) return null; const k = t.layers.find(l => l.role === t.governing_layer); return k ? { rol: k.role, malzeme: k.material } : null; };
const KATMAN = { liner: 'ui.az.yap.astar', channels: 'ui.az.yap.kaburga', closeout: 'ui.az.yap.kabuk' };
/* İki katsayı, iki tanım. Ana satır motorunkiyle aynı bölme: akma / en büyük zar gerilmesi (von Mises); soğutmalı cidarın
   astarında motor zar + eğilmeye böler, orada satır da öyledir. Hüküm ASME sınırının katsayısından verilir (min_safety_factor =
   akma / büyüğü(1,5 × zar, zar + eğilme)); hangi terimin bağladığı sayının kendisinden okunur. */
export const katsayilar = f => {
  const g = katman(f), k = g && f.two_layer.layers.find(l => l.role === g.rol), p = k ? k.primary || {} : ((f.meta || {}).hukum || {}).scl_lineerlestirme || {};
  const zar = k ? p.P_m_max_pa : p.P_m_maks_pa, top = k ? p.P_L_Pb_max_pa : p.P_L_Pb_maks_pa, q = f.scalars || {}, akma = k ? k.yield_pa : q.yield_strength_pa, asme = say(q.min_safety_factor) ? q.min_safety_factor : null, egilme = !!k && k.role === 'liner', bol = egilme ? top : zar;
  return { ana: say(akma) && say(bol) && bol > 0 ? akma / bol : null, egilme, asme, baglayan: asme && say(akma) && say(top) && say(zar) ? (Math.abs(akma / asme - top) <= 1e-6 * top ? 'egilme' : 'zar') : null };
};
/* Motorun aynı cidar için yayımladığı en küçük katsayı ve istasyonu (motor_station_comparison). Motorun
   MANŞET katsayısı başka bir parçanın (kapak, nozul) olabilir; ondan ayrıysa ikisi de adıyla yazılır. */
const ISTASYON = { nozzle: 'app.sfst.nozzle', end_cap: 'app.sfst.endCap', chamber_hoop: 'app.sfst.chamberHoop', chamber_von_mises: 'app.sfst.chamberVonMises', buckling_axial: 'app.sfst.bucklingAxial' };
const istAd = l => (l || []).map(k => T(ISTASYON[k] || k, k)).join(', ');
/* iki katmanlı cidarda FEA'nın yöneten katmanı motorun AYNI katmanıyla kıyaslanır (astar astarla) */
const katmanKiyasi = f => { const g = katman(f), L = yol(window.currentResults || {}, 'structural_analysis.chamber_structure.wall_layers'), q = g && Array.isArray(L) && L.find(l => l.role === g.rol && say(l.safety_factor)); if (!q) return null; const e = L.filter(l => say(l.safety_factor)).reduce((a, l) => l.safety_factor < a.safety_factor ? l : a), ad = r => T(KATMAN[r] || r); return { v: q.safety_factor, ad: ad(q.role), manset: e !== q ? { v: e.safety_factor, ad: ad(e.role) } : null, katman: true }; };
export const motorKiyasi = (vm, f) => { const k = katmanKiyasi(f); if (k) return k; const ik = vm.istasyon_kiyasi, mk = vm.motor_karsilastirma; if (ik && say(ik.motor_min)) return { v: ik.motor_min, ad: istAd(ik.governing), manset: say(ik.headline) && !ik.headline_same && Math.abs(ik.headline - ik.motor_min) > 5e-3 ? { v: ik.headline, ad: istAd(ik.headline_stations) } : null }; return mk && say(mk.motor_safety_factor) ? { v: mk.motor_safety_factor, ad: '', manset: null } : null; };
/* çizilen nozul gövdesinin ağı: iç yüz gaz konturu değildir; gövdeyle hazne arasındaki birleşim hükme girmez */
const govde = f => { const n = ((f.meta || {}).girdiler || {}).nozul_cidari || {}; return n.part ? n : null; };
const bant = f => { const b = (govde(f) || {}).joint_band_m; return Array.isArray(b) && b.length === 2 && b.every(say) ? b : null; };
const tepeBantta = (f, vm) => { const b = bant(f), z = vm.grid.x[0]; if (!b) return false; let e = -1, k = 0; vm.von_mises_mpa.forEach(s => s.forEach((v, i) => { if (say(v) && v > e) { e = v; k = i; } })); return z[k] >= b[0] && z[k] <= b[1]; };
const asmeMetni = (f, sf) => { const q = katsayilar(f); return TF(sf < 1 ? 'ui.az.yap.asmeAsildi' : 'ui.az.yap.asmeTutar', { v: nf(sf, 2) }) + (q.ana == null ? '' : TF(q.egilme ? 'ui.az.yap.anaEgilmeEk' : 'ui.az.yap.anaZarEk', { v: nf(q.ana, 2) })); };
const motorMetni = q => !q ? '' : TF(q.katman ? 'ui.az.yap.motorSfKat' : 'ui.az.yap.motorSf', { v: nf(q.v, 2) }) + (q.ad ? ` (${q.ad})` : '') + (q.manset ? TF('ui.az.yap.motorEnDusuk', { v: nf(q.manset.v, 2), ad: q.manset.ad }) : '');
const yalnizKabuk = f => !!f.two_layer && f.two_layer.solved === false, astarBilinmiyor = () => cidarEksik(window.currentResults || {}) != null;
export default {
  id: 'yapisal', uc: () => KIRACI().endpoint,
  uygun: k => { const u = KIRACI().applicability(k.sonuc); return u.ok ? null : TF(u.reason.key, u.reason.params || {}, u.reason.fallback); },
  alanlar: () => [], govde: k => KIRACI().body({}, k.sonuc),
  async kos(k, v, h) { const r = await isKos('fea_structural', this.govde(k), h, k); if (!r.ok || r.y.status !== 'success' || !r.y.fea) throw new Error(retMetni(r.y, r.kod)); return { fea: r.y.fea }; },
  /* köprü modeli kuramadıysa alan yoktur: eksik girdiler adıyla */
  yok(y) { const f = y.fea, vm = window.FeaPanel.buildViewModel(f); if (vm.mode === 'ok' && vm.grid_consistent) return null; return { metin: vm.mode === 'not_modelled' ? T('ui.az.modelYok') : T('ui.az.alanYok'), satir: [].concat((vm.missing || []).map(String), vm.reason ? [SRV(vm.reason)] : []) }; },
  hukum(y) {
    const f = y.fea, vm = window.FeaPanel.buildViewModel(f), v = KIRACI().verdict({ fea: f }), h = (f.meta || {}).hukum || {}, sf = vm.scalars.min_safety_factor, k = katman(f);
    if (h.verildi === false) { const c = f.convergence || {}, d = (c.history || []).map(q => q.rel_change).filter(say).slice(-2), neden = c.converged === false && d.length === 2 && say(c.tol) ? TF('ui.az.yap.geriAg', { a: nf(100 * d[0], 2), b: nf(100 * d[1], 2), t: nf(100 * c.tol, 1) }) : v && v.params && v.params.reasons ? ': ' + v.params.reasons : ''; return { ton: 'uyari', metin: T('ui.az.yap.geriCekildi') + neden }; }
    if (vm.convergence && vm.convergence.converged === false) return { ton: 'uyari', metin: TF('ui.az.yap.yakinsamadi', { p: nf(vm.convergence.final_rel_change_pct, 1) }) };
    if (!say(sf)) return { ton: 'uyari', metin: T('ui.az.yap.sfYok') };
    const ton = { ok: 'iyi', warn: 'uyari', err: 'kotu' }[v && v.kind] || 'bilgi', ek = k ? TF('ui.az.yap.katman', { ad: T(KATMAN[k.rol] || k.rol) }) : '', asan = ((f.two_layer || {}).layers || []).filter(l => l.judged && say((l.primary_plus_secondary || {}).shakedown_factor) && l.primary_plus_secondary.shakedown_factor < 1).map(l => T(KATMAN[l.role] || l.role));
    /* katmanlı çözüm kurulamadıysa alan yalnız dış kabuğundur: cidarın hükmü gibi yazılmaz. Astarı motor hesabı da bilmiyorsa uyarıdır */
    if (yalnizKabuk(f)) return { ton: ton === 'kotu' ? ton : astarBilinmiyor() ? 'uyari' : 'bilgi', metin: T(astarBilinmiyor() ? 'ui.az.yap.kabukAstarsiz' : 'ui.az.yap.kabukYalniz') + ' ' + asmeMetni(f, sf) };
    /* iki katmanlı cidar: motor sayfasıyla TEK hüküm (küçük katsayı, motorun hedefi) */
    const tek = (f.two_layer || {}).single_verdict;
    if (tek && say(tek.safety_factor)) return { ton: tek.verdict === 'fail' ? 'kotu' : tek.verdict !== 'pass' || asan.length ? 'uyari' : 'iyi', metin: TF(tek.verdict === 'pass' ? 'ui.az.yap.tekTutar' : 'ui.az.yap.tekAlti', { ad: T(KATMAN[tek.role] || tek.role), v: nf(tek.safety_factor, 2), h: nf(tek.target, 2), m: nf(tek.engine_safety_factor, 2), f: nf(tek.fea_safety_factor, 2) }) + (asan.length ? TF('ui.az.yap.uyumAsildi', { ad: asan.join(', ') }) : '') };
    return { ton: asan.length && ton === 'iyi' ? 'uyari' : ton, metin: asmeMetni(f, sf) + ek + (asan.length ? TF('ui.az.yap.uyumAsildi', { ad: asan.join(', ') }) : '') };
  },
  alt: y => T((y.fea.two_layer || {}).solved ? 'ui.az.yap.altKatman' : 'ui.az.yap.alt'),
  /* katmanlı cidarda sol sütun da başlıktaki tek hükmün katsayısını yazar */
  ozet: y => { const q = katsayilar(y.fea), tek = (y.fea.two_layer || {}).single_verdict, s = tek && say(tek.safety_factor) ? tek.safety_factor : q.ana == null ? q.asme : q.ana, h = (y.fea.meta || {}).hukum || {}; return h.verildi === false ? '–' : say(s) ? yalnizKabuk(y.fea) ? TF('ui.az.yap.kabukOzet', { v: nf(s, 2) }) : nf(s, 2) : '–'; },
  sayilar(y) {
    const f = y.fea, vm = window.FeaPanel.buildViewModel(f), s = vm.scalars, m = motorKiyasi(vm, f), c = vm.convergence, geri = ((f.meta || {}).hukum || {}).verildi === false, scl = ((f.meta || {}).hukum || {}).scl_lineerlestirme || {};
    const q = katsayilar(f), sf = v => geri || v == null ? null : nf(v, 2);
    return [...(q.ana == null ? [] : [{ ad: T(q.egilme ? 'ui.az.yap.emniyetEgilme' : 'ui.az.yap.emniyetZar'), v: sf(q.ana), yok: T('ui.az.yap.verilmedi'), alt: birlestir(motorMetni(m), q.egilme ? T('ui.az.yap.motorSerit') : '') }]),
      { ad: T('ui.az.yap.asme'), v: sf(q.asme), yok: T('ui.az.yap.verilmedi'), alt: birlestir(geri || !q.asme ? '' : T('ui.az.yap.asmeHukum'), q.baglayan ? T('ui.az.yap.asme_' + q.baglayan) : '', q.ana == null ? motorMetni(m) : '') }, { ad: T('ui.az.yap.tepe'), v: nf(s.von_mises_max_mpa, 0), b: 'MPa', alt: birlestir(T((f.two_layer || {}).solved ? 'ui.az.yap.tepeAlt2' : 'ui.az.yap.tepeAlt'), tepeBantta(f, vm) ? T('ui.az.yap.tepeBirlesim') : '') }, { ad: T('ui.az.yap.akma'), v: nf(s.yield_mpa, 0), b: 'MPa', alt: malzeme(s.material_key) }, { ad: T('ui.az.yap.cidar'), v: nf(s.wall_thickness_m * 1e3, 2), b: 'mm', alt: birlestir(TF('ui.az.yap.basinc', { p: nf(s.inner_pressure_pa / 1e5, 1) }), nozulEti(f) || nozulCidarNotu(s.wall_thickness_m * 1e3), govde(f) ? nozulGerekNotu() : '') }];
  },
  ciz(kap, y) {
    const f = y.fea, vm = window.FeaPanel.buildViewModel(f), ag = new Ag(vm.grid), D = { vm: vm.von_mises_mpa, sf: vm.safety_factor }, sfAn = { min: 0, max: 3, rampa: 'emniyet', tam: T('ui.az.yap.emniyetTam'), doyum: true }; if (!D.sf) secili = 'vm'; const enb = Math.max(...D.vm.flat().filter(say)), ust = dilim(D.vm, .995), vmAn = { min: Math.min(...D.vm.flat().filter(say)), max: ust, rampa: 'sicak', tam: T('ui.az.yap.gerilmeTam'), doyum: ust < enb * .999 }, A = () => secili === 'sf' ? sfAn : vmAn;
    kap.ust.innerHTML = (D.sf ? hap({ vm: T('ui.az.yap.gerilme'), sf: T('ui.az.yap.emniyetKisa') }, secili, T('ui.alanSec')) : '') + cubuk(A(), secili === 'sf' ? 1 : 0); const odak = () => ag.enBuyuk(D[secili], secili === 'sf');
    const S = cidarSahnesi(kap.sahne, { ag, deger: () => D[secili], A, odak, okuEl: kap.oku, govde: !!govde(f), ad: T('ui.az.yap.gorselAd'), satir: (i, j) => [[T('ui.az.yap.gerilme'), nf(D.vm[j][i], 1), 'MPa'], [T('ui.az.yap.emniyetKisa'), D.sf ? nf(D.sf[j][i], 2) : null]] }); if ($('.hap', kap.ust)) hapBagla($('.hap', kap.ust), a => { secili = a; $('.an-cub', kap.ust).outerHTML = cubuk(A(), a === 'sf' ? 1 : 0); S.ciz(); }); kap.birak(() => S.birak());
    const u = istasyonUcu(D.vm), z = vm.grid.x[0], ak = vm.scalars.yield_mpa, tek = !(f.two_layer || {}).solved; kap.altBaslik(T('ui.az.yap.boyunca')); grafik(kap.graf(), { x: z.map(v => v * 1e3), y: u, xl: T('ui.az.nozulKonumu'), yl: T('ui.az.yap.boyuncaEksen'), renk: '#ffa63d', h: 168, okuEl: kap.oku2, ekY: tek && say(ak) ? [ak] : [], duz: tek && say(ak) ? { a: z[0] * 1e3, b: z[z.length - 1] * 1e3, y: ak, ad: TF('ui.az.yap.akmaCizgi', { v: nf(ak, 0) }), kisa: T('ui.az.yap.akma') } : null, oku: i => okuma([['z', nf(z[i] * 1e3, 1), 'mm'], [T('ui.az.yap.gerilme'), nf(u[i], 1), 'MPa']]) });
  },
  ayrinti(y, ek) {
    const f = y.fea, vm = window.FeaPanel.buildViewModel(f), t = document.createElement('div'); window.FeaPanel._renderBadges(t, vm); ek.rozetler(T('ui.az.ay.cozucu'), t); ek.metinler(T('ui.az.ay.uyari'), vm.warnings.map(w => window.AnalysisDock.ui.warnText(w)));
    const L = (f.two_layer || {}).layers; if (Array.isArray(L)) ek.tablo(T('ui.az.yap.katmanlar'), [T('ui.az.yap.katmanAdi'), T('ui.az.yap.malzeme'), T('ui.az.yap.sicaklik'), T('ui.az.yap.akma'), T('ui.az.yap.emniyetKisa')], L.map(l => [T(KATMAN[l.role] || l.role), malzeme(l.material) || '–', say(l.T_inner_K) ? `${nf(l.T_inner_K)}–${nf(l.T_outer_K)} K` : '–', say(l.yield_pa) ? nf(l.yield_pa / 1e6) + ' MPa' : '–', l.primary && say(l.primary.safety_factor) ? nf(l.primary.safety_factor, 2) : '–']));
    const c = f.convergence || {}; if (Array.isArray(c.history)) ek.tablo(T('ui.az.ay.ag'), [T('ui.az.ay.eleman'), T('ui.az.yap.hukumGer'), T('ui.az.ay.degisim')], c.history.map(q => [nf(q.n_elems), say(q.max_von_mises) ? nf(q.max_von_mises / 1e6, 1) + ' MPa' : '–', say(q.rel_change) ? '%' + nf(100 * q.rel_change, 2) : '–']));
    ek.metinler(T('ui.az.ay.modelde'), (govde(f) ? [T('ui.az.yap.govdeNot')] : []).concat(bant(f) ? [TF('ui.az.yap.birlesimNot', { a: nf(-1e3 * bant(f)[0], 0) })] : [], vm.not_modelled || [])); ek.metinler(T('ui.az.ay.yontem'), [yol(f, 'load_model.scope'), yol(f, 'scalars._basis')].filter(Boolean));
  }
};
