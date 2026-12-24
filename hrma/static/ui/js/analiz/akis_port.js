/* "3B akış" ekranının hibrit vakası: portların içi (hrma/cfd3d/ports3d.py).
   Tepkimesiz gaz (çok portta jetlerin karışması türbülanslı); pay ve basınç düşümü yalnız kapalı hesapla fark bandın
   içindeyse yazılır. Koşu yolu, gaz girdileri ve 3B görünüm akis3b.js'indir. */
import { $, T, TF, nf, say } from '../cekirdek.js';
import { logGrafik } from './loggraf.js';
import { okuma } from './alan.js';
import { bagla } from './is.js';
import { gorunum3b } from './gorunum3b.js';
import { ustel } from './bicim.js';
import { debiNotu, birlestir } from './kiyas.js';
const motorOf = k => k.sonuc.motor || k.sonuc, TANE = ['grain_outer_diameter_mm', 'port_diameter_initial_mm', 'port_diameter_final_mm', 'grain_length_mm'];
const yuz = (v, d = 1) => TF('ui.az.a3.yuzde', { v: nf(100 * v, d) }), isaretli = v => (v > 0 ? '+' : v < 0 ? '−' : '') + yuz(Math.abs(v), 2);
const adi = (y, n) => T('ui.az.a3.pt.' + (n === 'center' && y.ports.length === 1 ? 'tek' : n)), kPa = v => nf(v / 1e3, 2), kucuk = m => m.toLocaleLowerCase(window.I18N.lang);
const olcu = (y, q) => T('ui.az.a3.pk.' + q.name) + (q.port ? ` (${kucuk(adi(y, q.port))})` : '');
const karisma = y => y.model === 'turbulent_mixing';
export const vakalar = k => k.tur === 'hybrid';
export default {
  govde(k, v, gaz) {
    const m = motorOf(k), g = m.grain_design || {}, t = { port_count: m.port_count, post_chamber_length_mm: say(m.post_chamber_length) ? m.post_chamber_length * 1e3 : null }; TANE.forEach(a => { t[a] = g[a]; }); if (g.port_layout) t.port_layout = g.port_layout;
    const o = { case: 'ports', stage: v.stage, level: v.plevel, grain: t }; ['nozzle_contour', 'P0_Pa', 'T0_K', 'gamma', 'R_J_per_kgK'].forEach(a => { if (a in gaz) o[a] = gaz[a]; }); return o;
  },
  hukum(y) {
    const c = y.convergence, d = y.gate.rows.filter(q => !q.within_band);
    if (!c.converged) return { ton: 'uyari', metin: TF('ui.az.a3.yakinsamadi', { k: ustel(c.residual), h: ustel(c.residual_target) }) };
    if (y.gate.verdict !== 'within_band') return { ton: 'uyari', metin: TF('ui.az.a3.pUymadi', { ad: kucuk(d.map(q => olcu(y, q)).join(', ')) }) };
    const m = y.ports.find(p => p.name === 'center'), en = Math.max(...y.ports.map(p => p.pressure_drop_pa));
    return { ton: 'iyi', metin: m && y.ports.length > 1 ? TF('ui.az.a3.pUydu', { p: yuz(m.share), d: kPa(en) }) : TF('ui.az.a3.pUyduTek', { d: kPa(en) }) };
  },
  alt: y => TF('ui.az.a3.pAlt' + (karisma(y) ? 'Karisma' : ''), { n: nf(y.mesh.cells), d: kucuk(T('ui.az.a3.o.' + y.level)), s: y.sector, z: kucuk(T('ui.az.a3.o.' + y.stage)) }),
  ozet: y => y.gate.verdict === 'within_band' ? kPa(Math.max(...y.ports.map(p => p.pressure_drop_pa))) + ' kPa' : '!',
  sayilar(y) {
    const ok = y.gate.verdict === 'within_band', dis = T('ui.az.a3.pYok'), P0 = y.inputs.P0_pa, en = ok ? Math.max(...y.ports.map(p => p.pressure_drop_pa)) : null;
    return [{ ad: T('ui.az.a3.pk.pressure_drop'), v: ok ? kPa(en) : null, b: 'kPa', yok: dis, alt: ok ? TF('ui.az.a3.pOda', { p: yuz(en / P0, 2) }) : '' }, { ad: T('ui.az.a3.pMach'), v: nf(y.closed_form.port_mach, 3), alt: T('ui.az.a3.pKapali') }, { ad: T('ui.az.debi'), v: ok ? nf(y.mass_flow_kg_s, 3) : null, b: 'kg/s', yok: dis, alt: birlestir(debiNotu(), TF('ui.az.cfd.korunum', { k: ustel(Math.abs(y.convergence.mass_balance_rel)) })) }, { ad: T('ui.az.a3.deger'), v: nf(y.convergence.evaluations), alt: TF('ui.az.cfd.sure', { s: nf(y.timing_s.total, 1) }) }];
  },
  ciz(kap, y) {
    this.tablolar(kap, y); const engel = y.field_reason ? T('ui.az.a3.pNeden.' + y.field_reason) : !y.bloklar ? T('ui.az.alanYok') : bagla(y.source_identity, y.motor);
    if (engel) kap.neden(engel); else gorunum3b(kap, { motor: y.motor, bloklar: y.bloklar, xBogaz: y.mesh.x_throat_m });
  },
  tablolar(kap, y) {
    const s = document.createElement('section'), kur = (d, bas, ust, satir, not) => { d.innerHTML = '<h3></h3><div class="an-tk"><table class="ceat"><thead><tr></tr></thead><tbody></tbody></table></div><p class="an-not"></p>'; $('h3', d).textContent = bas; $('.an-not', d).textContent = not; ust.forEach(m => { const t = document.createElement('th'); t.textContent = m; t.style.whiteSpace = 'normal'; t.style.verticalAlign = 'bottom'; $('thead tr', d).append(t); }); satir.forEach(([l, dis]) => { const r = document.createElement('tr'); if (dis) r.className = 'dis'; l.forEach(m => { const t = document.createElement('td'); t.textContent = m; r.append(t); }); $('tbody', d).append(r); }); };
    const a = document.createElement('div'), b = document.createElement('div'), yz = (v, f) => say(v) ? f(v) : '–', deg = (q, v) => v == null ? '–' : q.name === 'mass_flow' ? nf(v, 3) + ' kg/s' : q.name === 'share' ? yuz(v, 2) : q.name === 'pressure_drop' ? kPa(v) + ' kPa' : ustel(Math.abs(v)); s.className = 'an-kiy'; s.append(a, b);
    kur(a, T('ui.az.a3.pTablo'), [T('ui.az.a3.pPort'), T('ui.az.a3.pAdet'), T('ui.az.a3.pAlan'), T('ui.az.a3.pk.share'), T('ui.az.a3.pDebi'), T('ui.az.a3.pDusum')], y.ports.map(p => [[adi(y, p.name), nf(p.count), nf(p.area_mm2, 0), yz(p.share, v => yuz(v, 2)), yz(p.flow_kg_s, v => nf(v, 4)), yz(p.pressure_drop_pa, kPa)]]), T(y.ports.length === 1 && y.ports[0].count > 1 ? 'ui.az.a3.pBakisim' : 'ui.az.a3.pPortNot'));
    kur(b, T('ui.az.a3.pKiyas'), ['olcu', 'uc', 'pKap', 'fark', 'bant'].map(q => T('ui.az.a3.' + q)), y.gate.rows.map(q => [[olcu(y, q), deg(q, q.value), q.name === 'mass_balance' ? '0' : deg(q, q.closed), say(q.difference) ? q.name === 'mass_balance' ? ustel(Math.abs(q.difference)) : isaretli(q.difference) : '–', '≤ ' + yuz(q.band, 1)], !q.within_band]), T('ui.az.a3.pKiyasNot')); $('.an-ay', kap.kok).before(s);
  },
  ayrinti(y, ek) {
    const c = y.convergence, m = y.mesh;
    ek.tablo(T('ui.az.a3.a.cozum'), [T('ui.az.a3.olcu'), T('ui.az.a3.a.deger')], [[T('ui.az.a3.a.hucre'), nf(m.cells)], [T('ui.az.a3.a.eksenel'), nf(m.axial_cells)], [T('ui.az.a3.a.kalinti'), `${ustel(c.residual)} (${T('ui.az.a3.a.hedef')} ${ustel(c.residual_target)})`], [T('ui.az.a3.a.korunum'), ustel(Math.abs(c.mass_balance_rel))], ...(say(y.mixing_loss_pa) ? [[T('ui.az.a3.pKarisma'), `${kPa(y.mixing_loss_pa)} kPa (${T('ui.az.a3.pKap')} ${kPa(y.closed_form.mixing_loss_pa)} kPa)`]] : []), [T('ui.az.a3.pSure'), `${nf(y.timing_s.mesh, 1)} + ${nf(y.timing_s.solve3d, 1)} + ${nf(y.timing_s.gate_and_field, 1)} s`]]);
    if (c.history.length > 1) ek.cizim(T('ui.az.cfd.kalinti'), (g, ok) => logGrafik(g, { x: c.history.map(q => q[0]), y: c.history.map(q => q[1]), xl: T('ui.az.a3.deger'), yl: T('ui.az.cfd.kalintiEksen'), h: 200, okuEl: ok, oku: i => okuma([[T('ui.az.a3.deger'), nf(c.history[i][0])], ['', ustel(c.history[i][1])]]) }));
    ek.metinler(T('ui.az.ay.modelde'), y.not_modelled.map(q => T('ui.az.a3.m.' + q, q))); ek.metinler(T('ui.az.ay.varsayim'), [T('ui.az.a3.pv.giris'), ...(karisma(y) ? [T('ui.az.a3.pv.karisma')] : []), ...y.notes.map(q => T('ui.az.a3.pv.' + q)), T('ui.az.a3.pv.kesim'), T('ui.az.a3.v.dugum'), T('ui.az.a3.pv.kapali')]);
  }
};
