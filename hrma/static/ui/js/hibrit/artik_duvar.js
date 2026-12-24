/* Artık duvarın dayanımı: portlar arasında bırakılan yakıt duvarı, portların
   basınç farkına dayanır mı ve en az ne kalınlıkta olmalı. Hüküm üst sınır
   yükle kurulur; "dayandığı gösterilemedi" kırılır demek değildir. */
import { $, T, TF, nf, say } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { formSeridi, satirlar, sayilar, uyariListesi, oge, n } from './ek.js';
import { AYAR, alan, bagla, izle, not, olculer, onDolu, sayi } from './tane_is.js';
const SON = new WeakMap();

function ciz(c, y, B) {
  c.replaceChildren(); const w = y.web_structural, r = y.required_residual_web_mm, i = y.inputs, sekil = T('ui.h.tg.s.' + y.shape), art = nf(i.residual_web_mm, 1);
  if (w.status !== 'ok') { const k = 'ui.h.ad.yok.' + (w.status === 'not_applicable' ? 'tek' : /tensile strength/.test(w.reason || '') ? 'kaynak' : 'oteki'); B.hukum('yok', T('ui.h.ad.hesapYok'), TF(k, { y: String(i.fuel).toUpperCase() })); return; }
  const iyi = w.verdict.startsWith('ok'), ust = w.load_basis === 'upper_bound', erken = w.evaluated_until_s < y.grain_geometry_burn_s - 1e-6, araM = !r || r.at_low_strength == null ? null : r.at_high_strength == null ? nf(r.at_low_strength, 1) : `${nf(r.at_high_strength, 1)} – ${nf(r.at_low_strength, 1)}`;
  B.hukum(iyi ? 'bilgi' : 'uyari', TF(iyi ? 'ui.h.ad.iyi' : 'ui.h.ad.kotu', { ad: sekil, w: art, s: nf(w.safety_factor, 2), t: nf(w.time_s, 1) }), [iyi ? T('ui.h.ad.iyiAlt') : T(ust ? 'ui.h.ad.kotuAlt' : 'ui.h.ad.kotuAltYuk'), erken ? TF('ui.h.ad.erken', { t: nf(w.evaluated_until_s, 1) }) : ''].filter(Boolean).join(' '));
  const s = sayilar([
    [T('ui.h.ad.n.sf'), nf(w.safety_factor, 2), TF('ui.h.ad.n.sfAlt', { v: nf(w.safety_factor_high, 2), h: nf(w.required_safety_factor, 1) })],
    [T('ui.h.ad.n.gerek'), araM ? araM + ' mm' : T('ui.h.ad.n.yok'), araM ? TF('ui.h.ad.n.gerekAlt', { a: nf(w.tensile_strength_mpa[1], 2), b: nf(w.tensile_strength_mpa[0], 2) }) : TF('ui.h.ad.n.gerekYok', { v: nf(r ? r.limit_mm : null, 0) })],
    [T('ui.h.ad.n.ince'), nf(w.web_thickness_mm, 2) + ' mm', TF('ui.h.ad.n.inceAlt', { t: nf(w.time_s, 1) })],
    [T('ui.h.ad.n.yuk'), nf(w.cross_web_pressure_kpa, 2) + ' kPa', T(ust ? 'ui.h.ad.n.yukUst' : 'ui.h.ad.n.yukSiz')]
  ]); s.id = 'adSayi'; c.append(s);
  const h = w.history, son = h.time_s.length - 1, f = B.sekil(c, T('ui.h.ad.grafik')); f.id = 'adGrafik';
  grafik($('.gr1', f), { x: h.time_s, y: h.web_thickness_mm, xl: T('ui.h.sure'), yl: T('ui.h.ad.gY'), h: 300, renk: '#d2a05a', ekY: [0], okuEl: $('.oku', f), sec: son, cizgi2: { y: h.required_web_thickness_mm, renk: '#ff9a8f', ad: T('ui.h.ad.gGerek') }, oku: q => `${nf(h.time_s[q], 1)} <span>s</span>  ${nf(h.web_thickness_mm[q], 2)} <span>mm</span>  ${T('ui.h.ad.gKisa')} ${nf(h.required_web_thickness_mm[q], 2)} <span>mm</span>` });
  const d = y.march && y.march.design_pressure_difference, kip = { web_bending: 'egilme', web_edge_shear: 'kenar', core_ejection: 'kopma' };
  c.append(satirlar([[T('ui.h.ad.d.kip'), T('ui.h.ad.k.' + kip[w.governing_mode])], [T('ui.h.ad.d.egilme'), nf(w.safety_factors.web_bending, 2)], [T('ui.h.ad.d.kenar'), nf(w.safety_factors.web_edge_shear, 2)], [T('ui.h.ad.d.kopma'), nf(w.safety_factors.core_ejection, 1)], [T('ui.h.ad.d.gerilme'), n(w.stress_mpa, 2, 'MPa')], [T('ui.h.ad.d.dayanim'), `${nf(w.tensile_strength_mpa[0], 2)} – ${nf(w.tensile_strength_mpa[1], 2)} MPa`], [T('ui.h.ad.d.genislik'), n(w.web_span_mm, 1, 'mm')], [T('ui.h.ad.d.sehim'), n(w.deflection_mm, 1, 'mm')], [T('ui.h.ad.d.gaz'), n(y.gas.temperature_k, 0, 'K')], [T('ui.h.ad.d.ivme'), i.axial_acceleration_g == null ? T('ui.h.ad.d.ivmeYok') : n(i.axial_acceleration_g, 1, 'g')], [T('ui.h.ad.d.tasarim'), !d ? null : d.status === 'identical_ports' ? T('ui.h.ad.d.ozdes') : n(d.max_difference_pa / 1000, 2, 'kPa')]]));
  const ar = y.march && y.march.status === 'ok' ? y.march.web_burnout_first_s : null; if (say(ar) && ar < y.grain_geometry_burn_s - 1e-6) { const u = uyariListesi([{ metin: TF('ui.h.ad.arka', { t: nf(ar, 1) }) }]); u.id = 'adArka'; s.after(u); }
  c.append(not(T('ui.h.ad.kaynak.' + i.fuel)), not(T('ui.h.ad.sinir')));
}

export function kur(kap, m, B) {
  onDolu(m);
  const F = formSeridi(['shape', 'web', 'ring', 'slice', 'center', 'fillet', 'sf', 'dp', 'g', 'basis'].map(alan), T('ui.h.ad.kos')), c = oge('div', 'esonuc'), el = k => document.getElementById('ti_' + k); izle(F.f); kap.append(F.f, c);
  const gor = () => { const s = AYAR.shape; [['ring', s === 'circular_ring'], ['slice', s === 'wagon_wheel'], ['center', s !== 'double_d'], ['fillet', s !== 'circular_ring']].forEach(([k, v]) => { el(k).closest('.ea').hidden = !v; }); }; el('shape').addEventListener('change', e => { AYAR.shape = e.target.value; gor(); }); gor();
  const I = bagla(m, F, 'web', () => Object.assign({ shape: AYAR.shape, residual_web_mm: sayi('web', 1), of_basis: AYAR.basis, required_safety_factor: sayi('sf', 1), axial_acceleration_g: sayi('g'), cross_web_pressure_kpa: sayi('dp') }, olculer(AYAR.shape)), y => { y.grain_geometry_burn_s = m.m.burn_time_requested_s; SON.set(m.y, y); }, y => ciz(c, y, B));
  if (SON.has(m.y)) ciz(c, SON.get(m.y), B); else B.hukum('bilgi', T('ui.h.ad.bas'), T('ui.h.ad.alt')); return I.cik;
}
