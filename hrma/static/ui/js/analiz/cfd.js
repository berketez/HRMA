/* CFD alanı: 2B eksenel simetrik nozul iç akışı. Gövde, alanlar ve görünüm
   modeli eski panelin (panels/cfd_panel.js); çizim burada. */
import { $, T, TF, dil, nf, say, hap, hapBagla, esc } from '../cekirdek.js';
import { logGrafik } from './loggraf.js';
import { Izgara, AlanSahnesi, etiket, bogazYeri, cubuk, okuma } from './alan.js';
import { Durduruldu, retMetni } from './kosu.js';
import { isKos, bagla } from './is.js';
import { donel } from './dilim.js';
import { gorunum3b } from './gorunum3b.js';
import { ustel } from './bicim.js';
import { debiNotu, machNotu, bogazYazi, agBogazNotu, birlestir } from './kiyas.js';
import { grafik } from '../grafik.js';
const CP = () => window.CfdPanel, BUY = { mach: ['ui.mach', 'ui.az.machTam', '', 2], temperature: ['ui.sicaklik', 'ui.az.gazSicakligi', 'K', 0], pressure: ['ui.az.basinc', 'ui.az.basincTam', 'bar', 2] };
const RN = { mach: 'ay', temperature: 'sicak', pressure: 'sicak' };
let secili = 'mach', uc3 = false; /* uc3: alan 3B motorun içinde */
/* Sunucunun geçerlilik kararı (hrma/cfd_validity.py). Kaydı olmayan yanıt kullanılabilir sayılmaz. */
const kapi = c => c.result_validity || {}, guvenilir = c => kapi(c).verdict === 'usable', nedenler = c => (kapi(c).reasons || []).concat((c.validity || {}).caveats || []).map(r => (r.text || {})[dil()] || r.fallback || r.code);
/* Viskoz kip: akış alanı sürtünmesiz çözümdür. Sürtünme, cidar tabakasını üç ağda çözen türbülanslı
   ayrı koşudan gelir (hrma/cfd/wall_heat.py; hüküm wall_heat_gate.friction_verdict): sayı ya da neden. */
const CIDAR_GIRDI = ['P0_Pa', 'T0_K', 'gamma', 'R_J_per_kgK', 'nozzle_contour'], DOLU_DEGIL = ['cfd.separation_not_solved', 'cfd.ambient_not_applied', 'cfd.outlet_backflow', 'cfd.outlet_pressure_missing'];
/* ayrılma ya da içeride şok: cidar koşusu dolu akıştır, sürtünmesi orada geçersizdir */
const doluDegil = c => (c.separation || {}).separated === true || (c.outlet_bc || {}).subsonic_cells > 0 || (kapi(c).reasons || []).some(n => DOLU_DEGIL.includes(n.code));
async function cidarKos(g, Tw, c, h, k) {
  if (doluDegil(c)) return { neden: () => T('ui.az.cfd.surAyrildi') };
  const q = { wall_temperature_K: Tw }; CIDAR_GIRDI.forEach(a => { q[a] = g[a]; }); let r;
  try { r = await isKos('wall_heat', q, h, k); } catch (e) { if (e instanceof Durduruldu || h.sinyal.aborted) throw e; return { neden: () => e.message }; }
  const y = r.y || {}, f = y.friction; if (y.refused) return { neden: () => window.I18N.has('ui.az.a3.ret.' + y.refused.code) ? TF('ui.az.a3.ret.' + y.refused.code, { alan: y.refused.field || '' }) : y.refused.message };
  if (!r.ok || !f) return { neden: () => retMetni(y, r.kod) }; return { f, z: y.z_m, ag: y.grids[y.grids.length - 1], Tw };
}
const cidarNedeni = ci => ci.neden ? ci.neden() : (ci.f.reasons || []).map(n => T(n === 'grid_dependent' ? 'ui.az.cfd.surAg' : 'ui.az.cw.n.' + n, n)).join(' ');
/* Hangi sayı yazılabilir. BOZUK: alanın kendisi güvenilmez, hiçbir sayı yazılmaz. Öteki nedenler (ayrılma, uygulanmayan ortam
   basıncı, çıkıştan geri akış) çıkışı geçersiz kılar; debi boğazda belirlendiği için kalır. */
const BOZUK = ['cfd.field_not_finite', 'cfd.field_unphysical', 'cfd.inviscid_backflow', 'cfd.not_converged', 'cfd.not_evaluated', 'cfd.field_missing', 'cfd.mass_imbalance', 'cfd.total_pressure_error', 'cfd.total_pressure_unresolved', 'cfd.grid_too_coarse'], kodlar = c => (kapi(c).reasons || []).map(r => r.code);
const bozuk = c => c.converged !== true || !kapi(c).verdict || kodlar(c).some(k => BOZUK.includes(k)), cizilmez = c => kodlar(c).some(k => ['cfd.field_not_finite', 'cfd.field_unphysical'].includes(k));
const kisaNeden = c => { const l = kodlar(c), k = BOZUK.find(q => l.includes(q)) || l[0], a = 'ui.az.cfd.nd.' + String(k).replace('cfd.', ''); return window.I18N.has(a) ? T(a) : nedenler(c)[0] || T('ui.az.cfd.hukumYok'); };
/* Çıkış Mach'ı: 1B ile kıyaslanabilen tek değer, sunucunun akı ağırlıklı kesit Mach'ıdır (cfd_section_mach.section_mach);
   hacim ortalaması ondan %3-5 büyük okunur. Yoksa hacim ortalaması kendi adıyla yazılır. */
const cikisMach = c => { const q = c.section_mach || {}, e = q.exit || {}, ok = q.status === 'ok' && say(e.mach); return { M: ok ? e.mach : ((c.section_average || {}).mach || []).slice(-1)[0], ad: T(ok ? 'ui.az.cfd.cikisMach1b' : 'ui.az.cfd.cikisMach'), tanim: ok ? birlestir(T('ui.az.cfd.machTanim'), say(e.difference_to_1d_percent) ? TF('ui.az.cfd.machFark', { f: nf(e.difference_to_1d_percent, 1) }) : '') : '' }; };
const yokYazi = c => T(c.converged === false ? 'ui.az.cfd.yokYakinsamadi' : c.converged === true ? 'ui.az.cfd.yokGecersiz' : 'ui.az.cfd.yokHukum');
/* Sonuç olmayan harita: bütünü soluk ya da ayrılma noktasından sonrası karartılmış, üstünde nedeni. Boy değişince yeniden yerleşir. */
function ortu(sahne, D, zAyr, metin) {
  let n = $('.ya-ortu', sahne); if (!n) { n = document.createElement('p'); n.className = 'ya-ortu'; sahne.append(n); } n.textContent = metin; n.style.maxWidth = Math.max(160, D.W - 40) + 'px'; $('canvas', sahne).style.opacity = zAyr == null ? '.45' : '';
  const x0 = zAyr == null ? D.X(D.z0) : D.X(zAyr), x1 = D.X(D.z1), b = n.offsetWidth / 2 + 8, y = D.R * D.k; n.style.left = Math.max(b, Math.min(D.W - b, (x0 + x1) / 2)) + 'px'; n.style.top = D.cy + 'px';
  return zAyr == null ? '' : `<rect data-gecersiz x="${x0.toFixed(1)}" y="${(D.cy - y).toFixed(1)}" width="${Math.max(0, x1 - x0).toFixed(1)}" height="${(2 * y).toFixed(1)}" fill="#000" opacity=".62"/>`;
}
export default {
  id: 'cfd', uc: () => CP().endpoint,
  uygun: (k, m) => { const u = CP()._applicability(k.sonuc); return u.ok ? null : TF(u.reason.key, u.reason.params || {}, u.reason.fallback); },
  alanlar: k => { const o = CP().spec.fromResults(k.sonuc) || {}, S = window.AnalysisDock.ui.sigFig; return CP().spec.fields.filter(([id]) => id !== 'viscous_turbulence').map(([id, ad, varsa, adim, anahtar, ipucu]) => ({ id, ad: T('ui.az.f.' + id, T(anahtar, ad)), ipucu: id === 'viscous_mode' ? T('ui.az.cfd.viskozI') : T(ipucu, ''), ana: ['resolution', 'viscous_mode', 'viscous_T_wall_K', 'P_ambient_Pa'].includes(id), sec: Array.isArray(adim) ? adim.filter(([v]) => v !== 'adiabatic').map(([v, m, a]) => [v, window.I18N.has('ui.az.o.' + id + '.' + (v || 'yok')) ? T('ui.az.o.' + id + '.' + (v || 'yok')) : T(a, m)]) : null, deger: Array.isArray(adim) ? String(varsa) : say(o[id]) ? String(S(o[id])) : '' })); },
  sakla: v => ({ viscous_T_wall_K: v.viscous_mode !== 'isothermal' }),
  govde: (k, v) => CP().spec.body(v, k.sonuc),
  async kos(k, v, h) {
    if (v.viscous_mode === 'isothermal' && !say(v.viscous_T_wall_K)) throw new Error(T('ui.az.a3.duvarT'));
    const g = this.govde(k, v), Tw = (g.viscous || {}).T_wall_K; delete g.viscous; const r = await isKos('cfd', g, h, k); if (!r.ok || r.y.status === 'error' || !r.y.cfd) throw new Error(retMetni(r.y, r.kod));
    const y = { cfd: r.y.cfd, kontur: g.nozzle_contour.points, motor: k, kaynak: r.kaynak }; if (say(Tw)) y.cidar = await cidarKos(g, Tw, y.cfd, h, k); return y;
  },
  model(y) {
    const c = y.cfd, f = c.field || {}, rg = (f.radial_geometry || {}).r_nodes_m, V = CP()._viewModel(c), d = { mach: f.mach, temperature: f.temperature_K, pressure: Array.isArray(f.pressure_Pa) ? f.pressure_Pa.map(s => s.map(p => p / CP().PA_PER_BAR)) : null }, tam = a => Array.isArray(a) && a.length && a.every(s => Array.isArray(s) && s.every(say));
    Object.keys(d).forEach(a => { if (!tam(d[a])) delete d[a]; }); const iz = tam(f.z_m) && tam(f.r_m) && Object.keys(d).length && Array.isArray(rg) && rg.length === f.z_m.length ? new Izgara({ z: f.z_m, r: f.r_m, duvar: rg.map(s => s[s.length - 1]) }) : null; return { c, V, d, iz, kontur: y.kontur, cidar: y.cidar };
  },
  hukum(y) {
    const c = y.cfd, s = c.separation || {}, M = cikisMach(c).M, v = CP()._verdict({ cfd: c });
    if (cizilmez(c)) return { ton: 'uyari', metin: (kapi(c).reasons || []).filter(r => ['cfd.field_not_finite', 'cfd.field_unphysical'].includes(r.code)).map(r => (r.text || {})[dil()] || r.fallback).join(' ') };
    const ic = c.internal_shock, zb = (c.throat || {}).minimum_radius_z_m, mm = z => nf((z - zb) * 1e3, 1);
    if (ic && c.converged !== true) return { ton: 'uyari', metin: TF(ic.backflow_cells ? 'ui.az.cfd.sokGeriAkis' : 'ui.az.cfd.sokOturmadi', { z: mm(ic.z_1d_m), M: nf(ic.mach_upstream_1d, 2) }) };
    if (c.converged === false) return { ton: 'uyari', metin: TF('ui.az.cfd.yakinsamadi', { n: c.iterations, k: ustel((c.residual_history || {}).last) }) };
    if (c.converged !== true || !v) return { ton: 'uyari', metin: T('ui.az.cfd.hukumYok') };
    if (s.separated === true && ic && say(ic.z_m)) return { ton: 'uyari', metin: TF('ui.az.cfd.sokAyrilir', { z: mm(ic.z_m), b: mm(ic.z_1d_m), a: mm(s.separation_z_m) }) };
    if (s.separated === true) return { ton: 'uyari', metin: TF('ui.az.cfd.ayrildi', { o: nf(100 * s.separated_length_fraction, 0) }) };
    if (!guvenilir(c)) return { ton: 'uyari', metin: nedenler(c).join(' ') || T('ui.az.cfd.hukumYok') };
    if (ic && say(ic.z_m)) return { ton: 'uyari', metin: TF('ui.az.cfd.sokIcte', { z: mm(ic.z_m), b: mm(ic.z_1d_m) }) };
    if (s.separated === false && s.applicable !== false && s.judgment_confidence === 'firm' && say(s.wall_pressure_margin_min)) return { ton: 'iyi', metin: TF('ui.az.cfd.ayrilmaz', { k: nf(s.wall_pressure_margin_min, 2), M: nf(M, 2) }) };
    return { ton: 'bilgi', metin: TF('ui.az.cfd.ayrilmaYok', { M: nf(M, 2) }) };
  },
  alt: y => TF((y.cfd.viscous || {}).enabled ? 'ui.az.cfd.altV' : 'ui.az.cfd.alt', { i: y.cfd.grid.ni, j: y.cfd.grid.nj }) + (y.cfd.internal_shock && (y.cfd.separation || {}).separated !== true ? '. ' + T('ui.az.cfd.sokSinir') : ''),
  ozet: y => { const M = cikisMach(y.cfd).M; return !guvenilir(y.cfd) ? '!' : say(M) ? 'M ' + nf(M, 2) : ''; },
  sayilar(y) {
    const c = y.cfd, s = c.separation || {}, sa = c.section_average || {}, cm = cikisMach(c), M = cm.M, p = (sa.pressure_Pa || []).slice(-1)[0], P = CP().PA_PER_BAR, b = c.budget || {};
    const iyi = guvenilir(c), kotu = bozuk(c), yok = yokYazi(c), nd = iyi ? '' : kisaNeden(c), esik = say(s.threshold_Pa) ? TF('ui.az.cfd.esik', { p: nf(s.threshold_Pa / P, 3), k: nf(s.separation_factor, 2) }) : '';
    return [{ ad: cm.ad, v: iyi && say(M) ? nf(M, 2) : null, yok, alt: iyi ? birlestir(cm.tanim, say(p) ? TF('ui.az.cfd.cikisBasinc', { p: nf(p / P, 3) }) : '', c.internal_shock ? '' : machNotu()) : nd }, { ad: T('ui.az.cfd.enDusuk'), v: iyi && say(s.wall_pressure_min_Pa) ? nf(s.wall_pressure_min_Pa / P, 3) : null, b: 'bar', yok: iyi ? '' : yok, alt: iyi ? esik : kotu ? nd : birlestir(nd, esik) }, { ad: T('ui.az.debi'), v: !kotu && say(b.mass_flow_in_kg_s) ? nf(b.mass_flow_in_kg_s, 3) : null, b: 'kg/s', yok, alt: kotu ? nd : birlestir(debiNotu(), say(b.mass_balance_rel) ? TF('ui.az.cfd.korunum', { k: ustel(Math.abs(b.mass_balance_rel)) }) : '') }, { ad: T('ui.az.cfd.yineleme'), v: nf(c.iterations), alt: birlestir(TF(c.converged === true ? 'ui.az.cfd.sure' : 'ui.az.cfd.sureOlmadi', { s: nf(c.runtime_s, 1) }), agBogazNotu(c.grid ? 2e3 * c.grid.r_throat_m : null)) }].concat(this.ikiB(c));
  },
  /* 2B katsayılar üç ağdan gelir; motor hesabının sabiti yanında yazar, değişmez */
  ikiB(c) {
    const k = c.nozzle_constants_1d || {}, baska = ((((kapi(c).fields || {}).discharge_coefficient_2d || {}).notes) || []).some(n => n.code === 'cfd.coefficient_full_flow'), sat = (ad, v0, g, alt, hal) => { const v = (hal || 'ok') === 'ok' ? v0 : null; return { ad: T(ad), v: say(v) ? nf(v, 4) : null, alt: say(v) && say(g) ? TF('ui.az.cfd.agPayi', { g: nf(g, 2) }) + alt + (guvenilir(c) && !baska ? '' : ' · ' + T('ui.az.cfd.ayriHesap')) : T('ui.az.cfd.agPayiYok') }; };
    if (!('discharge_coefficient_2d' in c)) return [];
    return [sat('ui.az.cfd.cd2b', c.discharge_coefficient_2d, c.discharge_coefficient_2d_gci_percent, ' · ' + TF('ui.az.cfd.cd1b', { v: nf(k.discharge_coefficient_used, 2) }), c.discharge_coefficient_2d_status), sat('ui.az.cfd.isp2b', c.isp_ratio_2d_to_1d, c.isp_ratio_2d_to_1d_gci_percent, '', c.isp_ratio_2d_to_1d_status)];
  },
  ciz(kap, y, ayar) {
    const m = this.model(y); if (cizilmez(m.c)) { kap.neden(T('ui.az.cfd.nd.field_unphysical')); return; } if (!m.iz) { kap.neden(T('ui.az.alanYok')); return; } const kotu = bozuk(m.c), ayrik = !kotu && !guvenilir(m.c) && (m.c.separation || {}).separated === true && say(m.c.separation.separation_z_m), adlar = ['mach', 'temperature', 'pressure'].filter(a => m.d[a]); if (!adlar.includes(secili)) secili = adlar[0]; const iz = m.iz, g = m.c.grid, K = m.kontur, duv = z => { if (z < K[0][0] || z > K[K.length - 1][0]) return null; let i = 1; while (i < K.length - 1 && K[i][0] < z) i++; const a = K[i - 1], b = K[i]; return a[1] + (b[1] - a[1]) * (z - a[0]) / ((b[0] - a[0]) || 1); }, A = () => { const [k, t, b, d] = BUY[secili], v = m.d[secili].flat(); return { ad: T(k), tam: T(t), b, d, rampa: RN[secili], min: Math.min(...v), max: Math.max(...v) }; }, cub = () => { const h = cubuk(A(), A().d); return kotu ? h.replace(/<span class="s">.*$/, '</div>') : h; };
    kap.ust.innerHTML = hap(Object.fromEntries(adlar.map(a => [a, T(BUY[a][0])])), secili, T('ui.alanSec')) + cub(); const M1 = m.d.mach && !kotu ? iz.egri(m.d.mach, 1) : [], s = m.c.separation || {};
    const dug = document.createElement('button'), uc3b = guvenilir(m.c) && adlar.length === 3; dug.className = 'dug an-3bd'; dug.type = 'button'; dug.dataset.uc3 = ''; dug.textContent = T(uc3 && uc3b ? 'ui.az.cfd.iki2b' : 'ui.az.cfd.uc3b'); dug.onclick = () => { uc3 = !uc3; kap.yenile(); };
    if (uc3 && uc3b) { const engel = bagla(y.kaynak, y.motor), ib = K.reduce((a, q, i) => q[1] < K[a][1] ? i : a, 0); if (engel) kap.neden(engel); else gorunum3b(kap, { motor: y.motor, bloklar: donel({ z: m.c.field.z_m, r: m.c.field.r_m, duvar: iz.duvar, d: m.d }), xBogaz: K[ib][0] }).then(s => { const h = $('.hap', kap.ust); if (h) h.after(dug); }); this.grafikler(kap, m); return; }
    const S = new AlanSahnesi(kap.sahne, {
      sinir: [K[0][0], K[K.length - 1][0]], R: Math.max(...K.map(q => q[1])), duvar: duv, okuEl: kap.oku, ad: T('ui.az.cfd.gorselAd'), bosOku: kotu ? '' : T('ui.az.imlecIpucu'),
      boya: (c, D, dpr) => { const a = A(); iz.boya(c, D, m.d[secili], a.min, a.max, a.rampa, dpr); },
      ustu: D => { const yo = i => K.map((q, n) => (n ? 'L' : 'M') + D.X(q[0]).toFixed(1) + ' ' + D.Y(i * q[1]).toFixed(1)).join(''); let t = [1, -1].map(i => `<path d="${yo(i)}" fill="none" stroke="#dfe3e6" stroke-width="2.4" stroke-linejoin="round"/>`).join('');
        if (!guvenilir(m.c)) t = ortu(kap.sahne, D, ayrik ? s.separation_z_m : null, T(kotu ? (m.c.converged === true ? 'ui.az.cfd.ortuSayi' : 'ui.az.cfd.ortuYakinsamadi') : ayrik ? 'ui.az.cfd.ortuAyrildi' : 'ui.az.cfd.ortu')) + t;
        if (M1.length) t += `<path d="${M1.map(q => [1, -1].map(i => `M${D.X(q[0][0]).toFixed(1)} ${D.Y(i * q[0][1]).toFixed(1)}L${D.X(q[1][0]).toFixed(1)} ${D.Y(i * q[1][1]).toFixed(1)}`).join('')).join('')}" stroke="#fff" stroke-width="1.6" stroke-linecap="round"/><text class="im" x="${(D.X(Math.max(...M1.map(q => Math.max(q[0][0], q[1][0])))) + 9).toFixed(1)}" y="${(D.cy - 9).toFixed(1)}">Mach 1</text>`;
        const by = bogazYeri(D, m.c.throat.z_m, K[K.length - 1][0]);
        if (!kotu && s.separated && say(s.separation_z_m)) t += [1, -1].map(i => `<path d="M${D.X(s.separation_z_m).toFixed(1)} ${D.Y(i * duv(s.separation_z_m)).toFixed(1)}v${i * -24}" stroke="#ff7a6b" stroke-width="2"/>`).join('') + etiket(D, s.separation_z_m, duv(s.separation_z_m), T('ui.az.cfd.ayrilmaYeri'), `z ${nf(s.separation_z_m * 1e3)} mm`, D.X(D.z1) - D.X(s.separation_z_m) < 210 || by.yer[0] === 'ust' && D.X(s.separation_z_m) - D.X(m.c.throat.z_m) < 125 ? 'alt' : 'ust');
        return t + etiket(D, m.c.throat.z_m, g.r_throat_m, T('ui.p.bogaz'), bogazYazi(g.r_throat_m * 2e3), ...by.yer) + etiket(D, K[K.length - 1][0], g.r_exit_m, T('ui.az.cikis'), `Ø${nf(g.r_exit_m * 2e3, 2)} mm`, 'ust', 'end') + (by.giris ? etiket(D, K[0][0], g.r_inlet_m, T('ui.az.giris'), `Ø${nf(g.r_inlet_m * 2e3, 2)} mm`, 'alt', 'start') : ''); },
      oku: (z, r, D) => { const R = duv(z); if (kotu || ayrik && z > s.separation_z_m || R == null || Math.abs(r) > R) return null; const q = iz.oku(z, r), l = [['z', nf(q.z * 1e3, 1), 'mm'], ['r', nf(q.r * 1e3, 1), 'mm']]; adlar.forEach(a => l.push([T(BUY[a][0]), nf(m.d[a][q.i][q.j], BUY[a][3]), BUY[a][2]])); return { x: D.X(q.z), y: D.Y(Math.sign(r || 1) * q.r), html: okuma(l) }; }
    }); if (uc3b) $('.hap', kap.ust).after(dug); hapBagla($('.hap', kap.ust), a => { secili = a; $('.an-cub', kap.ust).outerHTML = cub(); S.ciz(); }); kap.birak(() => S.birak()); if (!kotu) this.grafikler(kap, m);
  },
  /* cidar grafikleri: basınç her koşuda; viskoz koşuda sürtünme ve ısı notu */
  grafikler(kap, m) {
    const w = m.V.wall; if (w.z.length && w.pBar.some(v => v > 0)) { const zb = m.c.throat.z_m * 1e3; kap.altBaslik(T('ui.az.cfd.cidarBasinci')); logGrafik(kap.graf(), { x: w.z.map(v => v * 1e3), y: w.pBar, xl: T('ui.az.nozulKonumu'), yl: T('ui.az.cfd.cidarBasinciEksen'), renk: '#ffa63d', h: 166, okuEl: kap.oku2, ref: { x: zb, ad: T('ui.p.bogaz') }, esik: w.thresholdBar > 0 ? { a: zb, y: w.thresholdBar, ad: TF('ui.az.cfd.esikCizgi', { p: nf(w.thresholdBar, 3) }) } : null, oku: i => okuma([['z', nf(w.z[i] * 1e3, 1), 'mm'], [T('ui.az.cfd.cidarBasinci'), nf(w.pBar[i], 3), 'bar']]) }); }
    const ci = m.cidar; if (!ci) return; const b = document.createElement('section'), zb = m.c.throat.z_m * 1e3, f = ci.f || {}, var_ = f.status === 'ok' && Array.isArray(f.wall_shear_pa), not = (i, x) => { const n = document.createElement('p'); n.className = 'an-not'; n.textContent = x; b.children[i].append(n); }; b.className = 'an-kiy'; b.dataset.viskoz = ''; b.innerHTML = '<div><header><h3></h3><div class="oku"></div></header><div></div></div><div><h3></h3></div>'; const [h1, h2] = b.querySelectorAll('h3'); h1.textContent = T('ui.az.cfd.surtunme'); h2.textContent = T('ui.az.cfd.isi'); $('.an-ay', kap.kok).before(b); not(1, T('ui.az.cfd.isiKapali'));
    if (!var_) { not(0, T('ui.az.cfd.surYok') + ' ' + cidarNedeni(ci)); return; }
    const X = ci.z.map(q => q * 1e3), Y = f.wall_shear_pa.map(q => q / 1e3), e = Object.values(f.estimate_deviation_percent || {}).flat(), F = f.force_n;
    grafik(b.firstChild.children[1], { x: X, y: Y, xl: T('ui.az.nozulKonumu'), yl: T('ui.az.cfd.surtunmeEksen'), renk: '#ffa63d', h: 190, okuEl: $('.oku', b), ref: [{ x: zb, ad: T('ui.p.bogaz') }], oku: i => okuma([['z', nf(X[i], 1), 'mm'], [T('ui.az.cfd.surtunme'), nf(Y[i], 2), 'kPa']]) });
    not(0, TF('ui.az.cfd.surSonuc', { f: nf(F, F < 100 ? 1 : 0), p: nf(100 * f.share_of_vacuum_thrust, 2) }) + ' ' + TF(f.within_sutton_band ? 'ui.az.cfd.surBant' : 'ui.az.cfd.surBantDis', { a: nf(100 * f.sutton_band[0], 1), b: nf(100 * f.sutton_band[1], 0) })); b.querySelector('.an-not').dataset.surtunme = '';
    not(0, TF('ui.az.cfd.surAglar', { i: ci.ag.axial_cells, j: ci.ag.radial_cells, y: nf(ci.ag.y_plus_wall_max, 1), t: nf(ci.Tw, 0) }) + (e.length ? ' ' + TF('ui.az.cfd.surDayanak', { a: nf(Math.min(...e), 0), b: nf(Math.max(...e), 0) }) : ''));
  },
  ayrinti(y, ek) {
    const m = this.model(y), t = document.createElement('div'); t.innerHTML = CP()._badgesHtml(m.V); /* K15: cidar ısısı gösterilmez; onu yorumlayan rozetler de */ const isi = ['badgeHeatNotValidated', 'badgeNoFilmCoeff'].map(a => T('panel.cfd.' + a)); [...t.children].forEach(e => { if (isi.includes(e.textContent.trim())) e.remove(); }); ek.rozetler(T('ui.az.ay.cozucu'), t); const r = m.V.residual;
    if (r.iteration.length > 1) ek.cizim(T('ui.az.cfd.kalinti'), (g, ok) => logGrafik(g, { x: r.iteration, y: r.value, xl: T('ui.az.cfd.yineleme'), yl: T('ui.az.cfd.kalintiEksen'), h: 200, okuEl: ok, oku: i => okuma([[T('ui.az.cfd.yineleme'), nf(r.iteration[i])], ['', ustel(r.value[i])]]) }));
    const rs = m.c.resolution_statement; if (rs) ek.metinler(T('ui.az.cfd.agBeyani'), [].concat((rs.reason || {})[dil()] || [], (rs.label_text || {})[dil()] || []));
    ek.metinler(T('ui.az.ay.modelde'), Object.values(m.c.not_modelled || {})); ek.metinler(T('ui.az.ay.varsayim'), [].concat((m.c.assumptions || []).map(k => window.I18N.has('ui.az.cfd.v.' + k) ? T('ui.az.cfd.v.' + k) : k), m.c.convergence_basis || [], (m.c.separation || {}).criterion_basis || []));
  }
};
