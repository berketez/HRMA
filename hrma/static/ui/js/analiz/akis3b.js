/* 3B akış: motorun nozulu HRMA'nın kendi C++ çözücüsüyle, tam çevre ya da 1/6
   dilim. Alan yalnız çözüm yakınsadı ve aynı girdiyle koşan 2B çözümle dört
   ölçü bandın içindeyse çizilir (hrma/cfd3d/gate.py). Duvar ısı akısı
   gösterilmez (karar K15). Girdiler CFD alanınınkilerdir (cfd.js). */
import { $, T, TF, nf, say } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { okuma } from './alan.js';
import { logGrafik } from './loggraf.js';
import { retMetni } from './kosu.js';
import { isKos, alanAl, kimlik, bagla } from './is.js';
import { coz, cevir } from './dilim.js';
import { gorunum3b, ALAN } from './gorunum3b.js';
import { ustel } from './bicim.js';
import cfd from './cfd.js';
import port, { vakalar } from './akis_port.js';
import { debiNotu, machNotu, itkiNotu, birlestir } from './kiyas.js';
const BAR = 1e5, AYNI = ['P0_Pa', 'T0_K', 'gamma', 'R_J_per_kgK'], SEC = { level: ['coarse', 'medium', 'fine'], domain: ['full', 'sector'], model: ['inviscid', 'viscous'], part: ['nozzle', 'ports'], stage: ['start', 'half'], plevel: ['coarse', 'medium'] };
const icPort = y => y.case === 'ports';
const GOVDE = [...AYNI, 'Pb_Pa', 'nozzle_contour'], OLCU = { mass_flow: 'debi', thrust_vacuum: 'itki', thrust_plus_friction: 'itkiSur', wall_pressure_mean: 'duvarOrt', wall_pressure_max: 'duvarMaks' };
/* yerel çekirdek var mı: sayfa açılırken bir kez sorulur; cevap yoksa koşu kendi cevabını verir */
const YET = await fetch('/api/analysis-jobs/capabilities', { signal: AbortSignal.timeout(4000) }).then(r => r.ok ? r.json() : null).catch(() => null);
/* ret cümlesinin sayıları (hrma/cfd3d/run3d.py RunRefused.values) ve geri basınçta öngörülen ayrılma */
const retSayi = d => d && { b: nf(d.back_pressure_bar, 2), s: nf(d.limit_bar, 2) };
const ayrilma = y => { const b = y.back_pressure; return b && b.separation_predicted ? TF('ui.az.a3.ayrilma', { b: nf(b.given_pa / BAR, 2), x: nf((b.separation_x_m - y.mesh.x_throat_m) * 1e3, 1) }) : null; };
const yuz = (v, d = 2) => (v > 0 ? '+' : v < 0 ? '−' : '') + TF('ui.az.a3.yuzde', { v: nf(Math.abs(100 * v), d) });
export default {
  id: 'akis3b', uc: () => '/api/analysis-jobs', bolum: 'part', /* nozul ve portların sonucu ayrı durur */
  basla: v => T(v.part === 'ports' ? 'ui.az.a3.pBasla' : 'ui.az.basla.akis3b'),
  uygun(k) { if (YET && !YET.flow3d.available) return T('ui.az.a3.cekirdekYok'); const u = cfd.uygun(k); if (u) return u; return kimlik(k) ? null : T('ui.az.kim.motorYok'); },
  alanlar(k) {
    const o = cfd.alanlar(k), al = i => o.find(f => f.id === i), s = (id, v) => ({ id, ad: T('ui.az.a3.f.' + id), ipucu: T('ui.az.a3.i.' + id), ana: true, sec: SEC[id].map(q => [q, T('ui.az.a3.o.' + q)]), deger: v });
    return [...(vakalar(k) ? [s('part', 'nozzle'), s('stage', 'start'), s('plevel', 'coarse')] : []), s('level', 'coarse'), s('domain', 'full'), s('model', 'inviscid'), Object.assign({}, al('viscous_T_wall_K'), { ana: true }), ...AYNI.map(al).filter(Boolean).map(f => Object.assign({}, f, { ana: false }))];
  },
  sakla: (v, k) => { const p = v.part === 'ports', o = { viscous_T_wall_K: p || v.model !== 'viscous', domain: p || v.model === 'viscous', level: p, model: p }; return k && vakalar(k) ? Object.assign(o, { stage: !p, plevel: !p }) : o; },
  govde(k, v) {
    const c = {}; cfd.alanlar(k).forEach(f => { const n = f.sec ? f.deger : parseFloat(f.deger); if (f.sec || isFinite(n)) c[f.id] = n; }); AYNI.forEach(a => { if (say(v[a])) c[a] = v[a]; else delete c[a]; }); Object.assign(c, { viscous_mode: '' });
    const g = cfd.govde(k, c), o = {}; GOVDE.forEach(a => { if (a in g) o[a] = g[a]; }); if (v.part === 'ports') return port.govde(k, v, o); Object.assign(o, { level: v.level, model: v.model, domain: v.model === 'viscous' ? 'sector' : v.domain }); if (v.model === 'viscous') o.viscous_T_wall_K = v.viscous_T_wall_K; return o;
  },
  async kos(k, v, h) {
    if (v.part !== 'ports' && v.model === 'viscous' && !say(v.viscous_T_wall_K)) throw new Error(T('ui.az.a3.duvarT')); const r = await isKos('flow3d', this.govde(k, v), h, k), y = r.y || {};
    if (y.refused) throw new Error(window.I18N.has('ui.az.a3.ret.' + y.refused.code) ? TF('ui.az.a3.ret.' + y.refused.code, Object.assign({ alan: y.refused.field || '' }, retSayi(y.refused.values))) : y.refused.message); if (!r.ok) throw new Error(retMetni(y, r.kod));
    if (y.field) { h.adim(T('ui.az.is.field')); let b = coz(await alanAl(r.is.field_url, h.sinyal), y.field); b.forEach(q => { for (let i = 1; i < q.v.length; i += 3) q.v[i] /= BAR; }); if (y.sector) b = cevir(b, y.sector); Object.defineProperty(y, 'bloklar', { value: b }); } return Object.assign(y, { motor: k });
  },
  hukum(y) {
    if (icPort(y)) return port.hukum(y);
    const c = y.convergence, g = y.gate || {}, s = (g.rows || []).filter(q => !q.within_band), it = (g.rows || []).find(q => /^thrust/.test(q.name));
    if (!c.converged) return { ton: 'uyari', metin: TF('ui.az.a3.yakinsamadi', { k: ustel(c.residual), h: ustel(c.residual_target) }) };
    if (ayrilma(y)) return { ton: 'uyari', metin: ayrilma(y) };
    if (g.verdict === 'within_band') return { ton: 'iyi', metin: TF('ui.az.a3.uydu', { M: nf(y.stations.mach.slice(-1)[0], 2), f: yuz(it.difference) }) };
    if (g.verdict === 'outside_band') return { ton: 'uyari', metin: TF('ui.az.a3.uymadi', { ad: s.map(q => T('ui.az.a3.' + OLCU[q.name])).join(', ').toLocaleLowerCase(window.I18N.lang) }) };
    return { ton: 'uyari', metin: T('ui.az.a3.kiyasYok') };
  },
  alt: y => icPort(y) ? port.alt(y) : TF('ui.az.a3.alt' + (y.sector ? 'Dilim' : ''), { n: nf(y.mesh.cells), d: T('ui.az.a3.o.' + y.level).toLocaleLowerCase(window.I18N.lang), m: T('ui.az.a3.o.' + y.model).toLocaleLowerCase(window.I18N.lang) }),
  ozet: y => icPort(y) ? port.ozet(y) : y.field ? 'M ' + nf(y.stations.mach.slice(-1)[0], 2) : '!',
  sayilar(y) {
    if (icPort(y)) return port.sayilar(y);
    const s = y.stations, n = s.mach.length - 1, F = y.thrust_vacuum_n, kN = F >= 1e4;
    return [{ ad: T('ui.az.a3.itkiV'), v: y.convergence.converged ? nf(kN ? F / 1e3 : F, kN ? 2 : 0) : null, b: kN ? 'kN' : 'N', alt: birlestir(say(y.friction_axial_n) ? TF('ui.az.a3.surtunmeAlt', { f: nf(y.friction_axial_n) }) : T(y.model === 'viscous' ? 'ui.az.a3.surtunmeYok' : 'ui.az.a3.itkiAlt'), itkiNotu()) }, { ad: T('ui.az.debi'), v: y.convergence.converged ? nf(y.mass_flow_kg_s, 3) : null, b: 'kg/s', alt: birlestir(debiNotu(), TF('ui.az.cfd.korunum', { k: ustel(Math.abs(y.convergence.mass_balance_rel)) })) }, { ad: T('ui.az.cfd.cikisMach'), v: y.convergence.converged ? nf(s.mach[n], 2) : null, alt: y.convergence.converged ? birlestir(TF('ui.az.cfd.cikisBasinc', { p: nf(s.pressure_pa[n] / BAR, 3) }), machNotu()) : '' }, { ad: T('ui.az.a3.deger'), v: nf(y.convergence.evaluations), alt: TF('ui.az.cfd.sure', { s: nf(y.timing_s.total, 1) }) }];
  },
  ciz(kap, y) {
    if (icPort(y)) { port.ciz(kap, y); return; }
    const xb = y.mesh.x_throat_m, st = y.stations, X = st.x_m.map(v => (v - xb) * 1e3), ham = { mach: st.mach, pressure: st.pressure_pa.map(v => v / BAR), temperature: st.temperature_k }, engel = y.field_reason ? T('ui.az.a3.neden.' + y.field_reason) : !y.bloklar ? T('ui.az.alanYok') : bagla(y.source_identity, y.motor); let g1 = null;
    if (y.convergence.converged) {
      const alt = $('.an-alt', kap.kok), h = $('h3', alt), ist = a => { const A = ALAN[a]; h.textContent = TF('ui.az.a3.istasyon', { ad: T(A.ad) }); grafik(g1, { x: X, y: ham[a], xl: T('ui.az.a3.xEksen'), yl: T(A.tam), renk: a === 'mach' ? '#9fd9d6' : '#ffa63d', h: 176, okuEl: kap.oku2, ref: [{ x: 0, ad: T('ui.p.bogaz') }], oku: i => okuma([['x', nf(X[i], 1), 'mm'], [T(A.ad), nf(ham[a][i], A.d), A.b]]) }); };
      kap.altBaslik(''); g1 = kap.graf(); ist('mach'); this.kiyas(kap, y, X);
      if (!engel) { gorunum3b(kap, { motor: y.motor, bloklar: y.bloklar, xBogaz: xb, alanDegisti: ist, konumDegisti: (kip, mm) => { if (kip !== 'enine' || !g1._izle) return; let b = 0; X.forEach((v, i) => { if (Math.abs(v - mm) < Math.abs(X[b] - mm)) b = i; }); g1._izle(b); } }); return; }
    } kap.neden(engel);
  },
  /* 2B fark tablosu + duvar basıncı (iki çözüm üst üste) */
  kiyas(kap, y) {
    const r = y.gate && y.gate.rows, xb = y.mesh.x_throat_m, son = $('.an-ay', kap.kok), s = document.createElement('section'); if (!r) return; s.className = 'an-kiy'; s.innerHTML = '<div><h3></h3><div class="an-tk"><table class="ceat"><thead><tr></tr></thead><tbody></tbody></table></div><p class="an-not"></p></div><div><header><h3></h3><div class="oku"></div></header><div></div></div>'; const [h1, h2] = s.querySelectorAll('h3'); h1.textContent = TF('ui.az.a3.kiyas', { i: y.gate.reference_grid[0], j: y.gate.reference_grid[1] }); h2.textContent = T('ui.az.cfd.cidarBasinci'); $('.an-not', s).textContent = T('ui.az.a3.kiyasNot') + (y.model === 'viscous' ? ' ' + T('ui.az.a3.kiyasVis') : '');
    ['ui.az.a3.olcu', 'ui.az.a3.uc', 'ui.az.a3.iki', 'ui.az.a3.fark', 'ui.az.a3.bant'].forEach(k => { const t = document.createElement('th'); t.textContent = T(k); $('thead tr', s).append(t); }); const deg = (q, v) => v == null ? '' : q.name === 'mass_flow' ? nf(v, 3) + ' kg/s' : /^thrust/.test(q.name) ? nf(v / 1e3, 3) + ' kN' : nf(v / BAR, 2) + ' bar';
    r.forEach(q => { const t = document.createElement('tr'); if (!q.within_band) t.className = 'dis'; [T('ui.az.a3.' + OLCU[q.name]) + (say(q.x_m) ? ` (x ${nf((q.x_m - xb) * 1e3, 1)} mm)` : ''), deg(q, q.value_3d), deg(q, q.value_2d), q.difference == null ? '–' : /wall/.test(q.name) ? TF('ui.az.a3.yuzde', { v: nf(100 * q.difference, 2) }) : yuz(q.difference), '≤ ' + TF('ui.az.a3.yuzde', { v: nf(100 * q.band, 1) })].forEach(m => { const d = document.createElement('td'); d.textContent = m; t.append(d); }); $('tbody', s).append(t); }); son.before(s);
    const w = y.wall, z = y.reference_2d && y.reference_2d.wall, mm = v => (v - xb) * 1e3, g = s.lastChild.lastChild; logGrafik(g, { x: w.x_m.map(mm), y: w.pressure_pa.map(v => v / BAR), iki: z ? { x: z.x_m.map(mm), y: z.pressure_pa.map(v => v / BAR), ad: T('ui.az.a3.iki') } : null, ad: T('ui.az.a3.uc'), xl: T('ui.az.a3.xEksen'), yl: T('ui.az.cfd.cidarBasinciEksen'), renk: '#ffa63d', h: 214, okuEl: $('.oku', s), ref: { x: 0, ad: T('ui.p.bogaz') }, oku: i => okuma([['x', nf(mm(w.x_m[i]), 1), 'mm'], [T('ui.az.a3.uc'), nf(w.pressure_pa[i] / BAR, 3), 'bar']]) });
  },
  ayrinti(y, ek) {
    if (icPort(y)) { port.ayrinti(y, ek); return; }
    const c = y.convergence, m = y.mesh, w = y.wall, xb = m.x_throat_m, d = [[T('ui.az.a3.a.hucre'), nf(m.cells)], [T('ui.az.a3.a.eksenel'), nf(m.axial_cells)], [T('ui.az.a3.a.kalinti'), `${ustel(c.residual)} (${T('ui.az.a3.a.hedef')} ${ustel(c.residual_target)})`], [T('ui.az.a3.a.korunum'), ustel(Math.abs(c.mass_balance_rel))], [T('ui.az.a3.a.cevre'), TF('ui.az.a3.yuzde', { v: nf(100 * Math.max(...w.circumferential_spread_rel), 2) })], [T('ui.az.a3.a.sure'), `${nf(y.timing_s.mesh, 1)} + ${nf(y.timing_s.solve3d, 1)} + ${nf(y.timing_s.gate_and_field, 1)} s`]];
    if (y.back_pressure) d.push([T('ui.az.a3.geriAd'), TF('ui.az.a3.geriBasinc', { b: nf(y.back_pressure.given_pa / BAR, 2) })]);
    ek.tablo(T('ui.az.a3.a.cozum'), [T('ui.az.a3.olcu'), T('ui.az.a3.a.deger')], d); if (c.history.length > 1) ek.cizim(T('ui.az.cfd.kalinti'), (g, ok) => logGrafik(g, { x: c.history.map(q => q[0]), y: c.history.map(q => q[1]), xl: T('ui.az.a3.deger'), yl: T('ui.az.cfd.kalintiEksen'), h: 200, okuEl: ok, oku: i => okuma([[T('ui.az.a3.deger'), nf(c.history[i][0])], ['', ustel(c.history[i][1])]]) }));
    if (Array.isArray(w.shear_pa)) ek.cizim(T('ui.az.cfd.surtunme'), (g, ok) => grafik(g, { x: w.x_m.map(v => (v - xb) * 1e3), y: w.shear_pa.map(v => v / 1e3), xl: T('ui.az.a3.xEksen'), yl: T('ui.az.cfd.surtunmeEksen'), h: 200, okuEl: ok, ref: [{ x: 0, ad: T('ui.p.bogaz') }], oku: i => okuma([['x', nf((w.x_m[i] - xb) * 1e3, 1), 'mm'], ['', nf(w.shear_pa[i] / 1e3, 2), 'kPa']]) }));
    if (y.model === 'viscous') { const n = y.friction_withheld; ek.metinler(T('ui.az.cfd.surtunme'), [n ? TF('ui.az.a3.yplus', { y: say(n.y_plus) ? nf(n.y_plus, 1) : '–', s: nf(n.limit, 0) }) : T('ui.az.a3.surtunmeKiyas')]); }
    ek.metinler(T('ui.az.cfd.isi'), [T('ui.az.cfd.isiYok')]); ek.metinler(T('ui.az.ay.modelde'), y.not_modelled.map(q => T('ui.az.a3.m.' + q, q))); ek.metinler(T('ui.az.ay.varsayim'), [T('ui.az.a3.v.kontur'), T('ui.az.a3.v.dugum'), T('ui.az.a3.v.bant'), T('ui.az.a3.v.ortak')]);
  }
};
