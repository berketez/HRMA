/* Tane kesiti FEA'sı (POST /api/fea/planar-grain).
   Gövde ve görünüm modeli eski panelin saf işlevlerinden gelir
   (fea_panel.js GrainFeaPanel._paramsFromResults, buildViewModel); burada
   ikinci kopyaları yazılmaz. Kesit çözücünün dilimidir; tam kesit, dilimin
   kendi simetrisiyle çoğaltılarak çizilir (yeni sayı üretilmez). */
import { T, TF, SRV, nf, say, esc } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { renk, cubuk } from '../analiz/alan.js';
import { oge, baslik, liste, izgara, olcek, ayrinti, grafikKutusu, okuma, not } from './parca.js';

const UC = '/api/fea/planar-grain', K = { y: null, fea: null, hata: null, kes: null, t0: 0, sn: null };
let yukleme = null;
const betik = src => new Promise((t, h) => { const s = document.createElement('script'); s.src = src; s.onload = t; s.onerror = () => h(new Error(src)); document.head.append(s); });
const panelGetir = () => window.GrainFeaPanel ? Promise.resolve() : (yukleme = yukleme || (window.HRMAUnits ? Promise.resolve() : betik('/static/js/units_constants.js')).then(() => betik('/static/js/fea_panel.js')));
/* çözücünün kapsamı: uçtan yanan tanenin portu yoktur, vagon tekeri kesiti uçta tanımlı değildir */
export const TIPLER = ['bates', 'star', 'finocyl', 'slotted'];
export const taneFeaVar = y => { const g = y && y.grain_design; return !!g && TIPLER.includes(g.grain_type); };

async function kos(y, yaz) {
  await panelGetir(); const g = window.GrainFeaPanel._paramsFromResults(y);
  Object.assign(K, { y, fea: null, hata: null, kes: new AbortController(), t0: performance.now(), sn: null }); yaz();
  const sinir = window.HRMA_ISTEK_ZAMAN_ASIMI_MS || 180000, z = AbortSignal.timeout(sinir), kes = K.kes;
  try {
    const r = await fetch(UC, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(g), signal: AbortSignal.any([kes.signal, z]) }), d = await r.json().catch(() => null);
    if (K.kes !== kes) return;
    if (!r.ok || !d || d.status !== 'success' || !d.fea) K.hata = String(SRV((d && (d.detail || d.message || d.error)) || 'HTTP ' + r.status)); else { K.fea = d.fea; K.sn = (performance.now() - K.t0) / 1000; }
  } catch (e) { if (K.kes !== kes) return; K.hata = kes.signal.aborted ? T('ui.kt.fea.durduruldu') : z.aborted ? TF('ui.kt.fea.sure', { s: Math.round(sinir / 1000) }) : e.message; }
  K.kes = null; yaz();
}

/* bölüm: motor değişince eski kesitin sonucu gösterilmez */
export function taneFeaKur(kap, y) {
  if (K.y && K.y !== y) { if (K.kes) K.kes.abort(); Object.assign(K, { y: null, fea: null, hata: null, kes: null }); }
  let sayac = 0;
  const yaz = () => {
    clearInterval(sayac); if (!kap.isConnected && K.y) return; kap.replaceChildren();
    const surer = !!K.kes, g = y.grain_design || {}, vm = K.fea && window.GrainFeaPanel.buildViewModel(K.fea, null, ((y.structural_analysis || {}).grain_structural) || null);
    if (vm && vm.mode === 'ok' && vm.grid_consistent) sonuc(kap, vm);
    else { baslik(kap, T('ui.kt.fea.bas'), T('ui.kt.fea.ne')); if (vm) not(kap, vm.mode === 'not_modelled' ? T('ui.kt.fea.modelYok') + ' ' + SRV(vm.reason || '') : T('ui.kt.fea.agYok')); if (K.hata) kap.append(oge('p', 'mcn hata', K.hata)); }
    const d = oge('div', 'kosu'), b = oge('button', 'dug' + (vm ? '' : ' ana'), T(surer ? 'ui.kt.fea.durdur' : vm ? 'ui.kt.fea.yinele' : 'ui.kt.fea.kos')); b.type = 'button'; b.dataset.feaKos = ''; b.onclick = () => surer ? K.kes.abort() : kos(y, yaz); d.append(b);
    const o = oge('output'); d.append(o);
    if (surer) { const s = () => { o.textContent = TF('ui.kt.fea.surer', { s: nf((performance.now() - K.t0) / 1000, 0) }); }; s(); sayac = setInterval(s, 500); } else if (vm && K.sn != null) o.textContent = TF('ui.kt.fea.bitti', { s: nf(K.sn, 1), n: nf(vm.mesh_info.n_elems) });
    if (vm) kap.append(d); else (kap.querySelector('.mcn') || kap.lastChild).after(d);
    if (!vm && g.grain_type !== 'bates') not(kap, T('ui.kt.fea.kose'));
  };
  yaz();
}

/* hüküm: kopma uzaması / en büyük port gerinimi; pay yayımlanmadıysa nedeni */
function hukum(vm) {
  const s = vm.scalars, w = vm.margin_withheld, cv = vm.capability_verdict, y = v => '%' + nf(v, 2), p = v => window.I18N.lang === 'tr' ? y(v) : nf(v, 2) + '%';
  if (say(s.strain_margin)) return s.strain_margin >= 1 ? ['iyi', TF('ui.kt.fea.h.iyi', { m: nf(s.strain_margin, 2) }), TF('ui.kt.fea.h.alt', { g: p(s.max_bore_strain_pct), k: p(s.strain_capability_pct) })] : ['kotu', T('ui.kt.fea.h.kotu'), TF('ui.kt.fea.h.alt', { g: p(s.max_bore_strain_pct), k: p(s.strain_capability_pct) })];
  if (w && w.reason_code === 'acceptance_not_converged_sharp_corner') return ['yok', T('ui.kt.fea.h.kose'), T('ui.kt.fea.h.koseAlt')];
  if (w) return ['yok', T('ui.kt.fea.h.yakinsamadi'), ''];
  if (cv && cv.status === 'exceeded') return ['kotu', T('ui.kt.fea.h.kotu'), T('ui.kt.fea.h.buyuk')];
  if (vm.small_strain_status === 'asildi') return ['yok', T('ui.kt.fea.h.aralik'), T('ui.kt.fea.h.buyuk')];
  return ['yok', T('ui.kt.fea.h.kayitYok'), ''];
}

function sonuc(kap, vm) {
  const s = vm.scalars, L = vm.loads || {}, [ton, bas, alt] = hukum(vm), y = (v, d = 2) => v == null ? null : window.I18N.lang === 'tr' ? '%' + nf(v, d) : nf(v, d) + '%';
  const h = baslik(kap, bas, alt, ton), duz = oge('div', 'mduz'), sol = oge('div'), sag = oge('div'); kap.append(duz); duz.append(sol, sag);
  const D = vm.von_mises_mpa, dolu = D.flat().filter(say), A = { min: Math.min(...dolu), max: Math.max(...dolu), rampa: 'sicak', tam: T('ui.kt.fea.gerilme') };
  h.insertAdjacentHTML('beforeend', cubuk(A, 1));
  const k = oge('div', 'mesh'), oku = oge('div', 'oku'); sol.append(k, oku); haritaKur(k, oku, vm, D, A);
  const bc = vm.bore_curve;
  if (bc) {
    const q = grafikKutusu(sag, T('ui.kt.fea.portGer'), T('ui.kt.fea.portGerNot')), n = vm.symmetry_fraction || 1, son = 360 / n; let x = bc.theta_deg.map(v => (v + 360) % 360), Y = bc.strain_pct; if (x[x.length - 1] < x[0]) x[x.length - 1] = son;
    const bant = Math.max(...Y.filter(say)) - Math.min(...Y.filter(say)), duzgun = bant < 1e-6 * Math.max(...Y.map(v => Math.abs(v || 0)));
    if (duzgun) { q.kutu.remove(); not(sag, TF('ui.kt.fea.esit', { v: y(Y[0], 3) })); } else grafik(q.gr, { x, y: Y, xl: T('ui.kt.fea.aci'), yl: T('ui.kt.fea.gerinim'), renk: '#ffa63d', h: 230, okuEl: q.oku, oku: i => okuma([['θ', nf(x[i], 1), '°'], [T('ui.kt.fea.gerinimK'), y(Y[i])]]) });
  }
  olcek(sag, [[T('ui.kt.fea.tepeGer'), s.max_bore_strain_pct, 'o'], [T('ui.kt.gerKap'), s.strain_capability_pct, 's']], { birim: '%', d: 2, ad: T('ui.kt.fea.portGer') });
  const g = izgara(kap), a = vm.analytic, p = vm.load_components || {};
  liste(g, T('ui.kt.fea.kesit'), [[T('ui.kt.fea.tepeVm'), s.von_mises_gauss_max_mpa == null ? null : nf(s.von_mises_gauss_max_mpa, 1) + ' MPa'], [T('ui.kt.fea.tepeAsal'), s.max_principal_max_mpa == null ? null : nf(s.max_principal_max_mpa, 1) + ' MPa'], [T('ui.kt.fea.tepeGer'), y(s.max_bore_strain_pct)], [T('ui.kt.gerKap'), y(s.strain_capability_pct, 1)], [T('ui.kt.fea.pay'), say(s.strain_margin) ? nf(s.strain_margin, 2) : T('ui.verilmedi')]]);
  liste(g, T('ui.kt.fea.yuk'), [[T('ui.kt.fea.portBas'), nf(vm.bore_pressure_bar, 1) + ' bar'], [T('ui.kt.yerlesim', 'Yerleşim'), L.grain_support ? T('ui.kt.fea.yer.' + L.grain_support, String(L.grain_support).replace(/_/g, ' ')) : null], [T('ui.kt.fea.isilSerbest'), say(L.free_thermal_strain) && L.free_thermal_strain ? y(100 * L.free_thermal_strain, 2) : null], [T('ui.kt.fea.kasaGen'), L.case_expansion_under_pressure && say(L.case_radial_expansion_mm) ? nf(L.case_radial_expansion_mm, 4) + ' mm' : null], [T('ui.kt.fea.basPay'), say(p.pressure_at_governing_station) ? y(100 * p.pressure_at_governing_station) : null], [T('ui.kt.fea.isilPay'), say(p.thermal_at_governing_station) ? y(100 * p.thermal_at_governing_station) : null]]);
  liste(g, T('ui.kt.fea.kiyas'), a ? a.unresolved ? [[T('ui.kt.fea.anaDaire'), y(a.circular_pct, 3)], [T('ui.kt.fea.anaKt'), a.allowable_kt == null ? null : nf(a.allowable_kt, 2)]] : [[T('ui.kt.fea.ana'), y(a.total_pct, 3)], [T('ui.kt.fea.fark'), say(s.max_bore_strain_pct) && a.total_pct ? y((s.max_bore_strain_pct - a.total_pct) / a.total_pct * 100, 2) : null], [T('ui.kt.gerSf'), a.sf == null ? null : nf(a.sf, 3)]] : []);
  const c = vm.convergence, q = K.fea.convergence || {};
  liste(g, T('ui.kt.fea.ag'), [[T('ui.kt.fea.eleman'), `${nf(vm.mesh_info.n_elems)} / ${nf(vm.mesh_info.n_nodes)}`], [T('ui.kt.fea.dilim'), vm.symmetry_fraction ? '1/' + nf(vm.symmetry_fraction) : null], [T('ui.kt.fea.yakin'), q.acceptance && say(q.acceptance.rel_change) ? TF(q.acceptance.converged ? 'ui.kt.fea.oturdu' : 'ui.kt.fea.oturmadi', { v: y(100 * q.acceptance.rel_change, 3) }) : c && say(c.final_rel_change_pct) ? y(c.final_rel_change_pct) : null]]);
  const U = window.AnalysisDock && window.AnalysisDock.ui, uy = vm.warnings.map(w => U && U.warnText ? U.warnText(w) : TF(w.code, w.params || {}, w.fallback)).filter(Boolean);
  if (uy.length) ayrinti(kap, T('ui.sn.uyari'), uy);
  ayrinti(kap, TF('ui.kt.fea.modellenmeyen', { n: vm.not_modelled.length }), vm.not_modelled);
}

/* tam kesit: dilim aynalanıp döndürülür */
function haritaKur(kap, oku, vm, D, A) {
  kap.innerHTML = `<canvas role="img" aria-label="${esc(T('ui.kt.fea.harita'))}"></canvas><svg aria-hidden="true"></svg>`;
  const G = vm.grid, c = kap.firstChild, sv = kap.lastChild, N = Math.max(1, vm.symmetry_fraction || 1), dA = 2 * Math.PI / N, pol = G.x.map((s, j) => s.map((v, i) => [Math.hypot(v, G.y[j][i]), Math.atan2(G.y[j][i], v)])), R = Math.max(...pol.flat().map(p => p[0]));
  let en = null; D.forEach((s, j) => s.forEach((v, i) => { if (v != null && (!en || v > en.v)) en = { v, j, i }; }));
  const S = {}, aci = (n, t) => N === 1 ? t : n % 2 ? (n + 1) * dA - t : n * dA + t;
  const ciz = () => {
    const W = kap.clientWidth, H = kap.clientHeight; if (!W || !H) return; const dpr = Math.min(2, devicePixelRatio || 1), k = (Math.min(W, H) / 2 - 12) / R, cx = W / 2, cy = H / 2, B = 96, yol = Array(B); Object.assign(S, { k, cx, cy });
    c.width = W * dpr; c.height = H * dpr; const x = c.getContext('2d'); x.scale(dpr, dpr);
    const ni = G.ni - 1, nj = G.nj - 1, si = Math.max(1, Math.floor(ni / (R * dA * k / 2))), sj = Math.max(1, Math.floor(nj / 40)), P = (p, n) => { const t = aci(n, p[1]); return [cx + p[0] * k * Math.cos(t), cy - p[0] * k * Math.sin(t)]; };
    for (let n = 0; n < N; n++) for (let j = 0; j < nj; j += sj) for (let i = 0; i < ni; i += si) {
      const i1 = Math.min(ni, i + si), j1 = Math.min(nj, j + sj), v = [D[j][i], D[j][i1], D[j1][i1], D[j1][i]]; if (v.some(q => q == null)) continue;
      const b = Math.max(0, Math.min(B - 1, Math.round(((v[0] + v[1] + v[2] + v[3]) / 4 - A.min) / ((A.max - A.min) || 1) * (B - 1)))), y = yol[b] || (yol[b] = new Path2D()), q = [pol[j][i], pol[j][i1], pol[j1][i1], pol[j1][i]].map(p => P(p, n)); y.moveTo(...q[0]); y.lineTo(...q[1]); y.lineTo(...q[2]); y.lineTo(...q[3]); y.closePath();
    }
    x.lineWidth = .7; x.lineJoin = 'bevel'; yol.forEach((p, b) => { const [r, g, w] = renk(A.rampa, b / (B - 1)); x.fillStyle = x.strokeStyle = `rgb(${r | 0},${g | 0},${w | 0})`; x.fill(p); x.stroke(p); });
    const e = P(pol[en.j][en.i], 0); sv.setAttribute('viewBox', `0 0 ${W} ${H}`);
    sv.innerHTML = `<circle cx="${e[0].toFixed(1)}" cy="${e[1].toFixed(1)}" r="5" fill="none" stroke="#000" stroke-width="4"/><circle cx="${e[0].toFixed(1)}" cy="${e[1].toFixed(1)}" r="5" fill="none" stroke="#fff" stroke-width="1.8"/>`;
  };
  const bos = () => { oku.innerHTML = okuma([[T('ui.kt.fea.tepeHarita'), nf(en.v, 1), 'MPa']]); };
  kap.onpointermove = e => { const r = kap.getBoundingClientRect(), dx = (e.clientX - r.left - S.cx) / S.k, dy = -(e.clientY - r.top - S.cy) / S.k, m = Math.hypot(dx, dy); let t = (Math.atan2(dy, dx) + 2 * Math.PI) % (2 * Math.PI); if (N > 1) { const n = Math.floor(t / dA); t = n % 2 ? (n + 1) * dA - t : t - n * dA; } let y = null, u = 1e9; pol.forEach((s, j) => s.forEach((p, i) => { const q = p[0] * p[0] + m * m - 2 * p[0] * m * Math.cos((p[1] + 2 * Math.PI) % (2 * Math.PI) - t); if (q < u) { u = q; y = [j, i]; } })); if (!y || Math.sqrt(Math.max(0, u)) > R * .06) return bos(); oku.innerHTML = okuma([['r', nf(pol[y[0]][y[1]][0] * 1000, 1), 'mm'], [T('ui.kt.fea.gerilmeK'), nf(D[y[0]][y[1]], 1), 'MPa']]); };
  kap.onpointerleave = bos; bos(); let w = 0; new ResizeObserver(() => { if (kap.clientWidth !== w) { w = kap.clientWidth; ciz(); } }).observe(kap); ciz();
}
