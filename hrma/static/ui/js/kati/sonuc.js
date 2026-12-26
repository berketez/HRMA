/* Sonuç görünümü (katı): kenar çubuğu + tek bölme.
   Her bölüm: hüküm (başlık), tek ana grafik, ayrıntı. Hüküm yanıtın hükmüdür;
   çözücünün "bu bir doğrulama değil" dediği sayı onay gibi gösterilmez.
   Yanıtta karşılığı olmayan bölüm hiç kurulmaz. */
import { $, $$, T, TF, RAD, nf, esc, say, IK, hap, hapBagla, gunesP, yildizP, pct, duz } from '../cekirdek.js';
import { bc } from '../bicim.js';
import { nozulSatirlari } from '../nozul_eti.js';
import { rampaCss } from '../sivi_veri.js';
import { KesitSahne } from '../kesit.js';
import { grafik } from '../grafik.js';
import * as F from './form.js';
import { motorKaydi, yol, sayi, cumle, hukumSinifi, malzemeAdi, barutAdi } from './veri.js';
import { oge, baslik, liste, ayrinti, izgara, b, yuz, olcek, KALDI, sozel } from './parca.js';
import { seri } from './seri.js';
import { mcKur } from './montecarlo.js';
import { imalatVar, maliyetVar, imalatKur, maliyetKur } from './imalat.js';
import { taneFeaVar, taneFeaKur } from './tanefea.js';
import { kararlilikVar, kararlilikKur } from './kararlilik.js';
import { geciciVar, gecici, yuksekFrekans } from './bloklar.js';

const y0 = m => m.y;
const SA = 'structural_analysis.', PS = 'safety_analysis.pressure_safety.', TH = 'thermal_analysis.';
export { KALDI, sozel };
export const BOLUMLER = [
  ['genel', () => true], ['yanma', m => !!m.E], ['basarim', () => true], ['mc', () => true],
  ['yapi', m => !!yol(y0(m), SA + 'case_analysis')], ['tanefea', m => taneFeaVar(y0(m))], ['isil', m => !!yol(y0(m), 'thermal_analysis')], ['kararlilik', m => kararlilikVar(y0(m))], ['gecici', m => geciciVar(y0(m))], ['atesleyici', m => !!yol(y0(m), 'cad_design.igniter_system')],
  ['kutle', m => !!yol(y0(m), 'design_summary.masses.inert_breakdown')], ['imalat', m => imalatVar(y0(m))], ['maliyet', m => maliyetVar(y0(m))], ['cea', m => m.cea.length > 0], ['uyari', () => true]
];
export const bolumVar = (k, m) => { const b = BOLUMLER.find(x => x[0] === k); return !!b && !!m && b[1](m); };

/* çözücünün sınıf sözcükleri: eski sayfanın anahtarları (fmtTextField 'sinif'); tanınmayan sözcük okunur biçimde kalır */
const SINIF = { Low: 'low', Medium: 'medium', High: 'high', Good: 'good', Marginal: 'marginal', Poor: 'poor', Excellent: 'excellent', Adequate: 'adequate', 'Inadequate — case exceeds its service temperature': 'inadequate_service', 'Not evaluated — no temperature limit on record for this case material': 'not_evaluated_no_record' };
const sinif = v => { if (v == null || v === '') return null; const k = 'solid.js.class.' + (SINIF[v] || v); return window.I18N.has(k) ? T(k) : String(v).replace(/_/g, ' '); };
const sabit = v => v && window.I18N.has('ui.kt.v.' + v) ? T('ui.kt.v.' + v) : cumle(v);

export class KatiSonuc {
  constructor(E, sema) {
    this.E = E; this.sema = sema; this.bol = 'genel'; this.alan = 'T'; this.yaw = -27 * RAD; this.pitch = 15 * RAD; E.classList.add('sonuc');
    E.addEventListener('click', e => { const q = e.target.closest('[data-bol]'); if (q) this.sec(q.dataset.bol); });
    E.addEventListener('keydown', e => { const d = { ArrowDown: 1, ArrowUp: -1 }[e.key], l = $$('.kenar [data-bol]', E), i = l.indexOf(document.activeElement); if (d && i >= 0) { e.preventDefault(); const n = l[(i + d + l.length) % l.length]; n.focus(); this.sec(n.dataset.bol); } });
  }
  sec(k) {
    if (this.m && !bolumVar(k, this.m)) k = 'genel';
    this.bol = k;
    if (!this.m) return;
    $$('.sbol', this.E).forEach(s => { s.hidden = s.id !== 'b-' + k; });
    $$('[data-bol]', this.E).forEach(x => x.dataset.bol === k ? x.setAttribute('aria-current', 'true') : x.removeAttribute('aria-current'));
    const s = $('#b-' + k, this.E);
    if (s && !s.firstChild) this[k](s, this.m, this.m.y);          /* bölüm ilk açılışta kurulur */
    $('.pano', this.E).scrollTop = 0;
    if (this.k) this.k.ciz();
  }
  yukle(m) {
    if (this.m === m && this.E.firstChild) return;
    this.m = m; const E = this.E;
    if (this.k) this.k.birak();
    this.k = null;
    if (!m) { E.innerHTML = `<div class="bosluk"><b>${esc(T('ui.henuzHesapYok'))}</b><span>${esc(T('ui.henuzHesapNot'))}</span></div>`; return; }
    const l = BOLUMLER.filter(q => q[1](m)).map(q => q[0]);
    E.innerHTML = `<nav class="kenar" aria-label="${esc(T('ui.sn.bolumler'))}">${l.map(k => `<button data-bol="${k}">${esc(T('ui.kt.b.' + k))}${k === 'uyari' ? `<em>${m.UYAR.length}</em>` : ''}</button>`).join('')}</nav><main class="pano">${l.map(k => `<section class="sbol ${k === 'genel' ? 'genel' : ''}" id="b-${k}" hidden></section>`).join('')}</main>`;
    this.sec(l.includes(this.bol) ? this.bol : 'genel');
  }

  /* ---------- Genel ---------- */
  genel(s, m) {
    const dt = (a, v, u, d, alt) => `<div><dt>${esc(a)}</dt><dd class="dg">${v == null ? `<span class="yok">${esc(T('ui.verilmedi'))}</span>` : nf(v, d) + `<small>${u}</small>`}</dd><dd class="alt">${alt}</dd></div>`, A = m.AKIS, ort = m.deniz ? T('ui.denizSeviyesi') : T('ui.kt.testOrtami');
    s.innerHTML = `<header class="pbas"><div><h2></h2><p></p></div><div class="cubuk" id="kcb"></div><div id="kah">${m.G && Object.keys(A).length > 1 ? hap(Object.fromEntries(Object.entries(A).map(([k, a]) => [k, a.ad])), this.alan, T('ui.alanSec')) : ''}</div></header>
<div class="kah2"><div class="sahne3" id="ks3" tabindex="0" role="img" aria-label="${esc(T('ui.sn.sahne'))}"><svg></svg></div><dl class="dortlu">${dt(T('ui.kt.ortItki'), m.itki, 'N', 0, esc(`${ort}${m.tepe == null ? '' : '; ' + TF('ui.kt.tepeli', { v: nf(m.tepe) + ' N' })}`))}${dt(T('ui.k.isp'), m.isp, 's', 1, esc(`${ort}${m.ispV == null ? '' : '; ' + TF('ui.vakumlu', { v: nf(m.ispV, 1) + ' s' })}`))}${dt(T('ui.kt.impuls'), m.impuls, 'N·s', 0, esc(m.yanma == null ? '' : TF('ui.kt.yanmaSur', { v: nf(m.yanma, 2) })))}${dt(T('ui.k.emniyet'), m.sfGecersiz ? null : m.sf, '', 2, esc(this.sfNotu()))}</dl></div>
<figure class="istg"><header><h3>${esc(T('ui.kt.itkiEgrisi'))}</h3><div class="oku" id="koku"></div></header><div id="kgr"></div></figure>`;
    $('h2', s).textContent = [m.impuls == null ? '' : nf(m.impuls) + ' N·s', F.barutKaydi(m.y.propellant_type) ? barutAdi(m.y.propellant_type) : m.y.propellant_name].filter(Boolean).join(', ');
    $('.pbas p', s).textContent = [taneAdi(m), m.pc == null ? '' : `${T('ui.odaBasinci')} ${bc('bar', m.pc)} bar`, m.yanma == null ? '' : `${nf(m.yanma, 2)} s`].filter(Boolean).join(', ');
    seri($('#kgr', s), m, 'F', { h: 190, okuEl: $('#koku', s) });
    const kap = $('#ks3', s), bos = t => { const p = oge('p', 'bosluk', t); kap.append(p); };
    if (!m.G) { bos(m.planNeden ? TF('ui.cadYok', { neden: m.planNeden }) : T('ui.kt.planBekle')); return; }
    this.k = new KesitSahne(kap, { bakis: o => this.bakis(o), sonra: () => this.etiket() });
    this.k.motor(motorKaydi(m));
    if (this.k.yok) bos(T('ui.webglYok'));
    if (Object.keys(A).length) { hapBagla($('#kah', s), a => this.alanSec(a)); this.alanSec(A[this.alan] ? this.alan : Object.keys(A)[0]); }
    this.surukle(kap);
  }
  sfNotu() { const m = this.m; return m.sfGecersiz ? T('panel.structural.verdictWithheld') : m.sfToto ? T('ui.kt.sfToto') : m.sfHedef != null ? TF('ui.hedef', { v: nf(m.sfHedef, 2) }) : ''; }
  bakis(o) { const G = this.m.G, L = G.x1 - G.x0, u = (o < 1.5 ? 1 : 1.1) * Math.max(L * Math.abs(Math.cos(this.yaw)) * 1.06 / o, G.R * 3.1) / (2 * Math.tan(10 * RAD)); return { yaw: this.yaw, pitch: this.pitch, uzak: u + 150 * L / 598, hx: (G.x0 + G.x1) / 2, hy: 0, hz: 0, fov: 20, sx: 0, sy: 0 }; }
  alanSec(a) {
    const A = this.m.AKIS[a], xg = this.m.G.xg; this.alan = a;
    this.k.alan({ deger: x => { const q = x - xg; if (q <= A.x[0]) return A.v[0]; let i = 1; while (i < A.x.length - 1 && A.x[i] < q) i++; return A.v[i - 1] + (A.v[i] - A.v[i - 1]) * Math.max(0, Math.min(1, (q - A.x[i - 1]) / ((A.x[i] - A.x[i - 1]) || 1))); }, renk: A.renk }, this.m.G.x1);
    $$('#kah button', this.E).forEach(q => q.setAttribute('aria-pressed', q.dataset.k === a));
    $('#kcb', this.E).innerHTML = `<span>${esc(A.tam + (A.birim ? ', ' + A.birim : ''))}</span><i style="background:${rampaCss(A)}"></i><span class="s"><span>${nf(A.min, A.d)}</span><span>${nf((A.min + A.max) / 2, A.d)}</span><span>${nf(A.max, A.d)}</span></span>`;
  }
  etiket() {                             /* ölçü etiketleri: çakışan kaydırılır, yer yoksa çizilmez */
    const k = $('#ks3', this.E), sv = k && $('svg', k); if (!sv || !this.k || !this.k.b || !this.k.m) return;
    const W = k.clientWidth, H = k.clientHeight, m = this.m, G = m.G, kutu = []; let s = '';
    const tepe = (x, r, alt) => { let c = null; for (let i = 0; i <= 18; i++) { const p = this.k.iz(x, r, Math.PI + i * Math.PI / 18); if (!c || (alt ? p[1] > c[1] : p[1] < c[1])) c = p; } return c; };
    const et = (p, dx, dy, a, c, an) => {
      const gen = Math.max(a.length * 7.9, c.length * 7) + 10, yer = d => { const X = p[0] + dx - (an === 'end' ? gen : 0), Y = p[1] + dy + d - (dy < 0 ? 18 : 2); return [X, Y, X + gen, Y + 36]; }, uy = [0, -40, 40, -80, 80].find(d => { const z = yer(d); return z[0] > -4 && z[2] < W + 4 && z[1] > -4 && z[3] < H + 4 && !kutu.some(v => z[0] < v[2] && z[2] > v[0] && z[1] < v[3] && z[3] > v[1]); });
      if (uy == null) return;
      kutu.push(yer(uy)); dy += uy; const x = p[0] + dx, y = p[1] + dy, tx = x + (an === 'end' ? -7 : 7);
      s += `<path d="M${p[0].toFixed(1)} ${p[1].toFixed(1)}L${x.toFixed(1)} ${y.toFixed(1)}" stroke="rgba(222,238,244,.55)"/><circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="2.4" fill="#eef3f5"/><text class="b" x="${tx}" y="${y + (dy < 0 ? -3 : 12)}" text-anchor="${an}">${esc(a)}</text><text x="${tx}" y="${y + (dy < 0 ? 14 : 29)}" text-anchor="${an}">${esc(c)}</text>`;
    };
    if (W >= 640) {
      const kasa = G.parcalar.find(q => q.rol === 'case'), kapak = G.parcalar.find(q => q.rol === 'closure'), n = G.taneler.length, t = G.taneler[n >> 1];
      if (kasa) et(tepe((kasa.x0 + kasa.x1) * .3, kasa.r1), 24, -64, `${T('ui.kt.kasa')} Ø${bc('mm', kasa.r1 * 2)} mm`, [malzemeAdi(kasa.mlz).split(' (')[0], bc('mm', kasa.r1 - kasa.r0, 'mm')].filter(Boolean).join(', '), 'start');
      et(tepe(G.xb, G.rb + 3), -8, -92, `${T('ui.p.bogaz')} Ø${bc('mm', m.dt)} mm`, m.eps == null ? '' : `${T('ui.d.genisleme')} ${bc('eps', m.eps)}`, 'end');
      et(tepe(G.x1, G.re + 3, 1), -12, 44, `${T('ui.p.cikis')} Ø${bc('mm', m.de)} mm`, '', 'end');
      if (t) et(tepe((t.x0 + t.x1) / 2, t.r1 * .8, 1), 20, 66, T('ui.kt.barut') + (n > 1 ? ` ${n} × ${nf(t.x1 - t.x0, 0)} mm` : ` ${nf(t.x1 - t.x0, 0)} mm`), m.itici == null ? '' : nf(m.itici, 2) + ' kg', 'start');
      if (kapak) et(tepe((kapak.x0 + kapak.x1) / 2, kapak.r1 * .9, 1), 4, 48, TF('ui.kt.kapakTip', { t: T('ui.kt.kap.' + (m.kapak.tip === 'dished' ? 'dished' : 'flat')) }), nf(m.kapak.tip === 'dished' && say(m.kapak.et) ? m.kapak.et : kapak.x1 - kapak.x0, 2) + ' mm', 'start');   /* bombeli kapağın eksenel boyu kalınlığı değildir: kalınlık hesaptan */
    }
    sv.innerHTML = s;
  }
  surukle(e) { const sk = (v, a, c) => Math.max(a, Math.min(c, v)); let q = null; e.addEventListener('pointerdown', v => { q = [v.clientX, v.clientY, this.yaw, this.pitch]; e.setPointerCapture(v.pointerId); }); e.addEventListener('pointermove', v => { if (!q) return; this.yaw = sk(q[2] - (v.clientX - q[0]) * .006, -80 * RAD, 80 * RAD); this.pitch = sk(q[3] + (v.clientY - q[1]) * .006, -60 * RAD, 75 * RAD); this.k.ciz(); }); const s = () => { q = null; }; e.addEventListener('pointerup', s); e.addEventListener('pointercancel', s); e.addEventListener('keydown', v => { const d = { ArrowLeft: [6, 0], ArrowRight: [-6, 0], ArrowUp: [0, 6], ArrowDown: [0, -6] }[v.key]; if (!d) return; v.preventDefault(); this.yaw = sk(this.yaw + d[0] * RAD, -1.4, 1.4); this.pitch = sk(this.pitch + d[1] * RAD, -1, 1.3); this.k.ciz(); }); }

  /* ---------- Yanma: itki, basınç, yanma alanı, Kn ---------- */
  yanma(s, m, y) {
    const g = y.grain_design || {};
    baslik(s, profilAdi(m), TF('ui.kt.yanmaAlt', { t: b(m.yanma, 2) || '–', w: b(sayi(g, 'web_burnout_mm'), 1) || '–', p: b(m.pTepe, 1) || '–' }));
    const q = oge('div', 'ikili dort'); s.append(q);
    ['F', 'p', 'A', 'Kn'].forEach(a => { const f = oge('figure'), h = oge('header'), o = oge('div', 'oku'), e = oge('div'); h.append(oge('h3', '', T('ui.kt.g.' + { F: 'itki', p: 'basinc', A: 'alan', Kn: 'kn' }[a])), o); f.append(h, e); q.append(f); seri(e, m, a, { h: 218, okuEl: o }); });
    if (m.E.tutulan.length) s.append(oge('p', 'acikla', m.E.tutulan.map(w => TF('ui.kt.tutulan', { a: nf(w.t_start_s, 2), b: nf(w.t_end_s, 2), p: nf(w.pressure_bar, 1) })).join(' ')));
    ayrinti(s, T('ui.im.dayanak'), [g.burn_profile_basis, (y.thrust_curve || {}).basis]);
  }

  /* ---------- Performans ---------- */
  basarim(s, m, y) {
    baslik(s, TF('ui.kt.basBas', { v: b(m.isp, 1, 's') || '–', c: yuz(m.cVerim) || '–' }), T(m.deniz ? 'ui.kt.basAlt' : 'ui.kt.basAltTest'));
    const l = (Array.isArray(y.altitude_performance) ? y.altitude_performance : []).filter(a => a && say(a.altitude) && say(a.specific_impulse));
    if (l.length > 1) { const f = oge('figure'), h = oge('header'), o = oge('div', 'oku'), e = oge('div'); h.className = 'gbh'; h.append(oge('h3', '', T('ui.kt.ispIrtifa')), o); f.append(h, e, oge('figcaption', '', T('ui.kt.ispIrtifaNot'))); s.append(f); const X = l.map(a => a.altitude / 1000), Y = l.map(a => a.specific_impulse); grafik(e, { x: X, y: Y, xl: T('ui.s.irtifa'), yl: T('ui.s.isp'), h: 250, renk: '#eef3f5', okuEl: o, oku: i => `${nf(X[i], 1)} <span>km</span>  ${nf(Y[i], 1)} <span>s</span>  <span>ε</span> ${nf(l[i].expansion_ratio, 1)}` }); }
    const g = izgara(s), da = y.design_ambient || {};
    liste(g, T('ui.kt.itkiImpuls'), [[T('ui.kt.ortItki'), b(m.itki, 0, 'N'), T('ui.kt.ortItkiNot')], [T('ui.kt.tepeItki'), b(m.tepe, 0, 'N')], [T('ui.kt.impuls'), b(m.impuls, 0, 'N·s')], [T('ui.kt.impulsV'), b(m.impulsV, 0, 'N·s')], !m.deniz && [T(da.sea_level_flow_separated ? 'ui.kt.impulsDA' : 'ui.kt.impulsD'), b(m.impulsD, 0, 'N·s')], [T('ui.k.yanma'), b(m.yanma, 2, 's'), T('solid.tip.burn_time_web')], etkiSuresi(y)]);
    liste(g, T('ui.k.isp'), [!m.deniz && [T('ui.kt.testOrtami'), b(m.isp, 1, 's')], [T(da.sea_level_flow_separated ? 'ui.kt.denizAyrik' : 'ui.denizSeviyesi'), b(m.ispD, 1, 's')], [T('ui.vakum'), b(m.ispV, 1, 's')], ['c*', b(m.cstar, 1, 'm/s')], [T('ui.kt.cVerim'), yuz(m.cVerim)], [T('ui.kt.cf'), b(m.cf, 3), T('solid.tip.average_thrust_coefficient')]]);
    liste(g, T('ui.kt.teslim'), teslim(y));
    ayrinti(s, T('ui.im.dayanak'), [y.isp_vacuum_basis, da.basis]);
  }

  mc(s) { const yenile = () => { const k = $('#b-mc', this.E); if (k) mcKur(k, this.sema, yenile); }; yenile(); }

  /* ---------- Kasa, kapak, cıvata, tane ---------- */
  yapi(s, m, y) {
    const p = yol(y, 'safety_analysis.pressure_safety') || {}, c = yol(y, SA + 'case_analysis') || {}, e = yol(y, SA + 'end_cap_analysis') || {}, j = yol(y, SA + 'assembly_integrity.closure_joint') || {}, g = yol(y, SA + 'grain_structural') || {}, gec = c.model_validity_limit_exceeded === true || p.model_validity_limit_exceeded === true;
    const v = String(p.vessel_status || ''), tot = p.vessel_status_is_tautological === true, ad = v && window.I18N.has('panel.safety.vesselStatus.' + v) ? T('panel.safety.vesselStatus.' + v) : v, hs = gec ? 'uyari' : hukumSinifi(v, tot);
    baslik(s, gec ? T('panel.structural.verdictWithheld') : v ? TF('ui.kt.kapHukum', { h: ad.toLocaleLowerCase(window.I18N.lang === 'tr' ? 'tr' : 'en') }) : T('ui.kt.b.yapi'), gec ? T('panel.structural.solidCaseModelValidityNote') : cumle(p.vessel_status_basis).replace(/'case_thickness' \(mm\)/, 'the case wall thickness (mm)'), hs);
    olcek(s, [[T('ui.kt.p.meop'), p.max_operating_pressure_bar, 'o'], [T('ui.kt.p.deneme'), p.proof_pressure_bar, 's'], [T('ui.kt.p.hedef'), p.required_burst_pressure_bar, 's'], [T('ui.kt.p.tasarim'), p.design_pressure_bar, 's'], [T('ui.kt.p.akma'), p.yield_pressure_bar, 'o'], [T('ui.kt.p.patlama'), p.burst_pressure_bar, 'o']], { birim: 'bar', d: 1, ad: T('ui.kt.merdiven') });
    if (p.burst_pressure_status === 'not_evaluated_generic_composite') s.append(oge('p', 'acikla', T('solid.safety.compositeBurstNotModelled')));
    const q = izgara(s), dfc = p.design_factor_check;
    liste(q, T('ui.kt.kasa'), [[T('ui.d.malzeme'), malzemeAdi(c.case_material)], [T('ui.kt.cidar'), b(sayi(c, 'wall_thickness_mm'), 2, 'mm')], [T('ui.kt.cidarKaynak'), T('ui.kt.ck.' + c.wall_thickness_source, sinif(c.wall_thickness_source) || '')], [T('ui.kt.cidarGerek'), b(sayi(c, 'wall_thickness_hoop_required_mm'), 2, 'mm')], [TF('ui.kt.cemberP', { p: nf(m.pc, 1) }), b(sayi(c, 'hoop_stress_mpa'), 1, 'MPa')], [TF('ui.kt.eksenelP', { p: nf(m.pc, 1) }), b(sayi(c, 'longitudinal_stress_mpa'), 1, 'MPa')], [T('ui.kt.akma'), b(sayi(c, 'yield_strength_mpa'), 0, 'MPa')], [T('ui.kt.kullanim'), yuz(sayi(c, 'material_utilization_percent')), cumle(c.material_utilization_basis)], [T('ui.kt.sfMeop'), gec ? T('panel.structural.verdictWithheld') : b(sayi(p, 'safety_factor'), 2), cumle(p.safety_factor_basis)], dfc && typeof dfc.met === 'boolean' && [T('ui.kt.hedefKatsayi'), T(dfc.met ? 'ui.kt.saglandi' : 'ui.kt.saglanmadi') + ` (${nf(dfc.yield_safety_factor, 2)} / ${nf(dfc.design_safety_factor, 2)})`]]);
    liste(q, T('ui.kt.nozul'), nozulSatirlari(y));
    liste(q, T('ui.kt.kapak'), kapakSatir(e, y));
    liste(q, T('ui.kt.arka'), arkaSatir(yol(y, SA + 'aft_closure_joint')));
    liste(q, T('ui.kt.civata'), j.status === 'sized' ? [[T('ui.kt.civatalar'), `${nf(j.bolt_count)} × ${j.bolt_size} ${j.property_class}`], [T('ui.kt.ayrilma'), b(j.separation_factor, 2)], [T('ui.kt.kanitSf'), b(j.proof_safety_factor, 2)], ...(e.closure_type === 'dished' ? [[T('ui.kt.durum'), T('ui.kt.civataCizilmez')]] : [])] : [[T('ui.kt.durum'), T(e.closure_type === 'dished' ? 'ui.kt.civataKaynak' : 'ui.kt.civataYok')]]);
    liste(q, T('ui.kt.taneYapi'), [[T('ui.kt.taneGer'), b(sayi(g, 'max_grain_stress_mpa'), 2, 'MPa')], [T('ui.kt.delikGer'), b(sayi(g, 'bore_strain_percent'), 3, '%'), cumle(g.model_note)], [T('ui.kt.gerKap'), b(sayi(g, 'strain_capability_percent'), 1, '%')], [T('ui.kt.gerSf'), b(sayi(g, 'strain_safety_factor'), 2)], [T('ui.kt.catlak'), sinif(g.crack_propagation_risk), cumle(g.crack_propagation_risk_basis)], g.stress_concentration_status === 'not_resolved' && [T('ui.kt.yigilma'), T('ui.kt.cozulmedi')], [T('ui.kt.termal'), sinif(g.thermal_expansion_compatibility)]]);
    (Array.isArray(p.vessel_warnings) ? p.vessel_warnings : []).forEach(u => s.append(oge('p', 'mcn', cumle(u))));
    ayrinti(s, T('ui.im.dayanak'), [p.proof_pressure_basis, p.required_burst_pressure_basis, p.design_pressure_basis, e.head_thickness_used_basis, e.safety_factor_definition_basis, /* kaynaklı kubbede cıvata sayısı istenmez */ j.status !== 'sized' && e.closure_type === 'dished' ? null : j.basis, ...(Array.isArray(c.model_validity_reasons) && c.model_validity_reasons.length ? [c.model_validity_reasons.join(', ')] : [])]);
  }

  /* ---------- Isıl ---------- */
  isil(s, m, y) {
    const h = yol(y, TH + 'heat_transfer') || {}, k = yol(y, TH + 'combustion_thermal') || {}, l = yol(y, TH + 'thermal_management.material_temperature_limits') || {}, n = y.nozzle_material_analysis || {}, pay = sayi(n, 'thermal_margin_k'), kp = sayi(l, 'safety_margin_k');
    const analiz = n.status === 'analyzed', hs = analiz ? (kp != null && kp < 0 ? 'kotu' : pay != null && pay < 0 ? 'kotu' : hukumSinifi(n.verdict)) : 'yok';
    baslik(s, !analiz ? T('ui.kt.isilYok') : pay == null ? T('ui.kt.b.isil') : kp != null && kp < 0 && pay >= 0 ? TF('ui.kt.isilKasa', { v: nf(-kp) }) : TF(pay >= 0 ? 'ui.kt.isilAlt' : 'ui.kt.isilUst', { v: nf(Math.abs(pay)) }), !analiz ? cumle(n.reason) : T('ui.kt.isilNot'), hs);
    olcek(s, [[T('ui.kt.t.kasa'), h.case_temperature_k, 'o'], [T('ui.kt.t.kasaSinir'), l.case_max_temp_k, 's'], [T('ui.kt.t.bogaz'), n.adiabatic_wall_temperature_k, 'o'], [T('ui.kt.t.nozulSinir'), n.allowable_temperature_k, 's']], { birim: 'K', d: 0, ad: T('ui.sn.sicakliklar') });
    const q = izgara(s);
    liste(q, T('ui.kt.gaz'), [[T('ui.kt.alev'), b(sayi(k, 'flame_temperature_k'), 0, 'K')], [T('ui.kt.isiGucu'), b(sayi(k, 'heat_release_rate_mw'), 2, 'MW'), cumle(k.heat_release_rate_basis)], [T('ui.kt.isiOrt'), b(sayi(k, 'heat_release_rate_average_mw'), 2, 'MW')], [T('ui.kt.isilVerim'), yuz(sayi(k, 'thermal_efficiency_percent')), cumle(k.thermal_efficiency_definition)], [T('ui.kt.tasinim'), b(sayi(h, 'convective_heat_flux_kw_m2'), 0, 'kW/m²')]]);
    liste(q, T('ui.kt.kasa'), [[T('ui.kt.kasaSon'), b(sayi(h, 'case_temperature_k'), 1, 'K') || T('ui.verilmedi'), cumle(h.case_temperature_model)], [T('ui.kt.pay'), b(kp, 0, 'K')], [T('ui.kt.yalitim'), b(sayi(h, 'insulation_thickness_mm'), 1, 'mm')], [T('ui.kt.astar'), b(sayi(h, 'liner_thickness_mm'), 1, 'mm')], [T('ui.kt.yalEtki'), yuz(sayi(h, 'insulation_effectiveness')), cumle(h.insulation_effectiveness_definition)], [T('ui.kt.koruma'), sinif(h.thermal_protection_rating), cumle(h.thermal_protection_rating_scope)]]);
    liste(q, T('ui.p.bogaz'), [[T('ui.d.malzeme'), malzemeAdi(n.material)], [T('ui.kt.pay'), b(pay, 0, 'K'), cumle(n.allowable_temperature_basis)], [T('ui.kt.asinma'), b(sayi(y, 'nozzle_design.performance.erosion_estimate.rate_mm_s'), 3, 'mm/s'), cumle(yol(y, 'nozzle_design.performance.erosion_estimate.note'))]]);
    ayrinti(s, T('ui.im.dayanak'), [n.cooling_assumption, h.case_temperature_not_solved_reason]);
  }

  /* ---------- Ateşleyici ve emniyet ---------- */
  atesleyici(s, m, y) {
    const a = yol(y, 'cad_design.igniter_system') || {}, g = a.igniter_grain || {}, e = yol(y, 'safety_analysis.ignition_safety') || {}, h = yol(y, 'safety_analysis.handling_safety') || {}, w = yol(a, 'ignition_energy_and_window') || {}, yok = [], kg = sayi(g, 'mass'), mod = (o, ad) => { if (o && /NOT_MODELLED|NOT_APPLICABLE|NOT_DEFINED/.test(String(o.status || ''))) yok.push(ad); };
    baslik(s, kg == null ? T('ui.kt.atesYok') : TF('ui.kt.atesBas', { m: nf(kg, 1), k: (barutAdi(g.charge_record) || g.material || '').split(' (')[0].toLocaleLowerCase(window.I18N.lang === 'tr' ? 'tr' : 'en') }), kg == null ? cumle(g.basis) : TF('ui.kt.atesAlt', { p: nf(g.ignition_pressure_bar, 1), v: nf(g.free_volume_l, 2) }));
    olcek(s, [[T('ui.kt.p.ates'), g.ignition_pressure_bar, 'o'], [T('ui.kt.p.tasarimPc'), m.pc, 's']], { birim: 'bar', d: 1, ad: T('ui.kt.b.atesleyici') });
    const q = izgara(s);
    liste(q, T('ui.kt.b.atesleyici'), [[T('ui.kt.at.madde'), barutAdi(g.charge_record) || g.material], [T('ui.kt.at.kutle'), b(kg, 2, 'g')], [T('ui.kt.at.hacim'), b(sayi(g, 'charge_volume_cm3'), 2, 'cm³')], [T('ui.kt.at.gaz'), b(sayi(g, 'gas_mass_g'), 2, 'g')], [T('ui.kt.at.serbest'), b(sayi(g, 'free_volume_l'), 3, 'L')], [T('ui.kt.at.hedef'), b(sayi(g, 'ignition_pressure_bar'), 1, 'bar')], [T('ui.kt.at.yer'), sabit(yol(a, 'installation.mounting'))]]);
    liste(q, T('ui.kt.emniyet'), [[T('ui.kt.at.sistem'), e.ignition_system === 'Electric match' ? T('solid.js.ignition_system_electric_match') : e.ignition_system], [T('ui.kt.at.uzaklik'), say(e.minimum_safe_distance_m) ? nf(e.minimum_safe_distance_m) + ' m' : T('ui.kt.at.uzaklikYok'), cumle(e.minimum_safe_distance_basis)], [T('ui.kt.at.tasima'), h.transportation_class || T('ui.kt.at.tasimaYok')], [T('ui.kt.at.statik'), sabit(h.electrostatic_precautions)], [T('ui.kt.at.kkd'), e.personal_protective_equipment ? T('solid.js.general_requirement_not_computed') : null]]);
    mod(a.electrical_system, T('ui.kt.at.elektrik')); mod(a.igniter_case, T('ui.kt.at.govde')); mod(w.ignition_energy, T('ui.kt.at.enerji')); mod({ status: g.burn_time_status }, T('ui.kt.at.sure')); mod(w.safe_ignition_window, T('ui.kt.at.pencere'));
    if (yok.length) s.append(oge('p', 'acikla', TF('ui.kt.modelYok', { liste: yok.join(', ') })));
    ayrinti(s, T('ui.im.dayanak'), [g.module_basis, g.model_limitation]);
  }

  /* ---------- Kütle: çözücü ⟷ form ---------- */
  kutle(s, m, y) {
    const d = yol(y, 'design_summary.masses.inert_breakdown'), l = F.ATIL.map(([id, p]) => [id, F.atilToplam(d, p)]).filter(q => q[1] != null), top = [['propellant_mass', m.itici], ...l], t = m.toplam, renk = ['#d8c7a2', '#9ea4ab', '#6d7075', '#5f4a3c', '#8a6b55', '#c2c5c9'];
    baslik(s, TF('ui.kt.kutleBas', { t: b(t, 2, 'kg') || '–', o: yuz(m.oran == null ? null : m.oran * 100, 0) || '–' }), TF('ui.kt.kutleAlt', { k: b(m.kuru, 3, 'kg') || '–', i: b(m.itici, 3, 'kg') || '–' }));
    const v = top.filter(q => q[1] > 0), c = oge('div', 'imc'), u = oge('ul', 'iml'), k = oge('div', 'imp'), T0 = v.reduce((a, q) => a + q[1], 0);
    v.forEach(([id, x], i) => { const e = oge('i'), li = oge('li'), n = oge('i'); e.style.cssText = `flex:${x / T0};background:${renk[i]}`; n.style.background = renk[i]; c.append(e); li.append(n, oge('span', '', F.alanAdi(id)), oge('b', '', nf(x, 3) + ' kg')); u.append(li); }); c.setAttribute('aria-hidden', 'true'); k.append(c, u); s.append(k);
    const tb = oge('table', 'ceat'), h = oge('tr'), g = oge('tbody'), th = oge('thead'), form = id => { const q = document.getElementById(id), x = q ? parseFloat(q.value) : NaN; return isFinite(x) ? x : null; }, fark = (a, q) => a == null || q == null ? '–' : Math.abs(q - a) < .0005 ? nf(0, 3) : (q > a ? '+' : '') + nf(q - a, 3);
    ['', T('ui.kt.cozucu'), T('ui.kt.form'), T('ui.fark')].forEach(x => h.append(oge('th', '', x))); th.append(h); tb.append(th, g);
    l.forEach(([id, x]) => { const r = oge('tr'), f = form(id); [F.alanAdi(id), nf(x, 3) + ' kg', f == null ? '–' : nf(f, 3) + ' kg', fark(x, f)].forEach(q => r.append(oge('td', '', q))); g.append(r); });
    const av = form('avionics_mass'); if (av != null) { const r = oge('tr'); [`${F.alanAdi('avionics_mass')} (${T('ui.kt.aracKalemi')})`, '–', nf(av, 3) + ' kg', '–'].forEach(q => r.append(oge('td', '', q))); g.append(r); }
    s.append(tb); ayrinti(s, T('ui.im.dayanak'), [d.basis]);
  }

  tanefea(s, m, y) { taneFeaKur(s, y); }
  kararlilik(s, m, y) { kararlilikKur(s, y); yuksekFrekans(s, y); }
  gecici(s, m, y) { gecici(s, y); }
  imalat(s, m, y) { imalatKur(s, y, { malzemeAdi }); }
  maliyet(s, m, y) { const h = String(yol(y, 'cost_analysis.basis') || ''); maliyetKur(s, y, { dayanakMetni: /^Parametrik tahmin: birim fiyatlar SOLID_COST_PARAMS, /.test(h) ? T('solid.cost.basisNote') : null }); }

  /* ---------- CEA ---------- */
  cea(s, m) {
    baslik(s, T('ui.ceaBas'), T('ui.sn.ceaNot'));
    const l = m.cea, hs = { c_star: 1, chamber_temperature: 1, chamber_molecular_weight: 3, chamber_gamma: 4, expansion_ratio_optimum: 3, thrust_coefficient_optimum: 4, isp_optimum: 1 }, dl = l.map(r => r.delta_pct || 0), a = Math.min(-1, ...dl) * 1.12, q = Math.max(1, ...dl) * 1.12, X = v => +(12 + (v - a) / (q - a) * 276).toFixed(1), var_ = k => window.I18N.has(k) ? T(k) : '', t = oge('table', 'ceat');
    t.innerHTML = `<thead><tr><th>${esc(T('ui.sn.buyukluk'))}</th><th>CEA</th><th>HRMA</th><th class="iz"></th><th>${esc(T('ui.fark'))}</th></tr></thead><tbody>${l.map(r => { const d = hs[r.quantity] == null ? 2 : hs[r.quantity], u = r.unit && r.unit !== '-' ? ' ' + r.unit : '', f = r.delta_pct || 0; return `<tr><td>${esc(var_('ui.cu.' + r.quantity) || r.quantity)}<small>${esc(var_('ui.r.' + r.relation) || r.relation)}</small></td><td>${nf(r.cea, d)}${esc(u)}</td><td>${nf(r.hrma, d)}${esc(u)}</td><td class="iz"><svg viewBox="0 0 300 30" aria-hidden="true"><path d="M0 15H300" stroke="rgba(222,238,244,.14)"/>${f ? `<path d="M${X(0)} 15H${X(f)}" stroke="#aeb0b5" stroke-width="2"/>${gunesP(X(f), 15, 4.6)}${yildizP(X(0), 15, 9)}` : gunesP(X(0), 15, 7) + yildizP(X(0), 15, 7)}</svg></td><td>${r.relation === 'identical_source' ? esc(T('ui.ayni')) : pct(f)}</td></tr>`; }).join('')}</tbody>`;
    s.append(t);
  }

  uyari(s, m, y) {
    const n = m.UYAR.filter(u => u.s !== 'bilgi').length;
    baslik(s, m.UYAR.length ? TF('ui.uyariSay', { n, b: m.UYAR.length - n }) : T('ui.uyariYok'));
    const o = oge('ol', 'uyl');
    m.UYAR.forEach(u => { const li = oge('li'), i = oge('span', 'sid'), d = oge('div'); i.innerHTML = u.s === 'bilgi' ? IK.bilgi : IK.uyari; i.append(T(u.s === 'bilgi' ? 'ui.bilgi' : u.s === 'kritik' ? 'ui.sn.kritik' : 'ui.uyari')); d.append(oge('h3', '', u.b.endsWith('…') ? u.m : u.b)); if (u.g && !u.b.endsWith('…')) d.append(oge('p', '', u.g)); li.append(i, d); o.append(li); });
    s.append(o);
    const uw = y.unwired_inputs || {}, k = Object.keys(uw).filter(q => Array.isArray(uw[q]) && uw[q].length);
    if (k.length) { const d = oge('details', 'dayk'); d.append(oge('summary', '', TF('ui.kt.kullanmadi', { n: k.reduce((a, q) => a + uw[q].length, 0) }))); k.forEach(q => d.append(oge('p', '', `${q === 'overridden_by_regime_table' ? T('ui.kt.rejimTablosu') : T('solid.msg.unwired_' + ({ result_of_catalogue_thermochemistry: 'catalogue_thermochemistry' }[q] || q), q)}: ${uw[q].map(a => duz(F.alanAdi(a))).join(', ')}`))); s.append(d); }
  }
}

/* çözücünün yanma sınıfı; sınıf yoksa uydurulmaz, tanınmayan sınıf adıyla söylenir (burnProfileLabel) */
export function profilAdi(m) {
  const p = String((m.y.grain_design || {}).burn_profile || '').toLowerCase(), k = { progressive: 'solid.ui.burn_profile_progressive', neutral: 'solid.ui.burn_profile_neutral', regressive: 'solid.ui.burn_profile_regressive', 'progressive-regressive': 'ui.kt.yukselenDusen' }[p];
  return k ? TF('ui.kt.yanmaBas', { p: T(k) }) : p ? TF('solid.ui.burn_profile_unrecognised', { cls: p }) : T('solid.ui.burn_profile_unclassified');
}
export const taneAdi = m => { const g = m.y.grain_design || {}, k = { bates: 'solid.ui.bates_cylindrical', star: 'solid.ui.star', finocyl: 'solid.ui.finocyl', slotted: 'solid.ui.slotted', wagon_wheel: 'solid.ui.wagon_wheel', end_burner: 'solid.ui.end_burner' }[g.grain_type]; return k ? T(k) : String(g.grain_type || ''); };
/* tek kapak (karar K5): çizilen, tartılan ve sınanan tip; öteki tip yan bilgi */
function secilenKapak(e, y) {
  const a = k => T('ui.kt.kap.' + k, k), tip = e.closure_type, oteki = tip === 'flat' ? 'dished' : 'flat', t = e.head_safety_factor_by_type || {}, v = String(e.safety_factor_verdict || ''), ince = e.closure_thickness_governed_by === 'manufacturing_minimum', moment = e.closure_thickness_governed_by === 'bolt_moment', j = e.closure_junction || {};   /* kavşak: ikincil gerilme, sınırı 3 S (VIII-2) */
  return [[T('ui.kt.kapSecilen'), `${a(tip)} (${T(e.closure_type_source === 'user_input' ? 'ui.kt.kapSizin' : e.closure_type_source === 'bolt_count_given' ? 'ui.kt.kapCivatali' : 'ui.kt.kapOneri')})`, cumle(e.closure_basis)], [T('ui.kt.kapEt'), b(sayi(e, 'closure_thickness_mm'), 2, 'mm'), ince ? T('ui.kt.kapInce') : moment ? T('ui.kt.kapMoment') : cumle(e.head_thickness_used_basis)], ince || moment ? [T('ui.kt.kapGereken'), b(sayi(e, 'closure_required_thickness_mm'), 2, 'mm')] : null, e.closure_bolts ? [T('ui.kt.kapCivata'), e.closure_bolts, e.closure_joint_ok === false ? T('ui.kt.kapCivataYetmez') : '', e.closure_joint_ok === false ? 'uyari' : null] : null, [T('ui.kt.kapBoy'), b(sayi(e, 'closure_length_mm'), 1, 'mm')], [T('ui.kt.kapKutle'), b(sayi(e, 'closure_mass_kg'), 3, 'kg')], [T('ui.kt.kapGer'), b(sayi(e, 'head_stress'), 1, 'MPa'), cumle(e.head_stress_model)], [T('ui.kt.kapEmniyet'), b(sayi(t, tip), 2), cumle(e.head_safety_factor_by_type_basis)], j.status === 'ok' ? [T('ui.kt.kapKavsak'), TF('ui.kt.kapKavsakDeger', { g: nf(j.surface_mpa, 0), s: nf(j.secondary_limit_mpa, 0) }), T('ui.kt.kapKavsakNot'), j.ok === false ? 'uyari' : null] : null, [TF('ui.kt.kapOteki', { t: a(oteki) }), b(sayi(e, oteki === 'flat' ? 'flat_head_thickness' : 'dished_head_thickness'), 2, 'mm')], [T('ui.kt.hukum'), v ? e.safety_factor_is_tautological === true ? T('ui.kt.hedefGeri') : window.I18N.has('panel.safety.vesselStatus.' + v) ? T('panel.safety.vesselStatus.' + v) : v : null]].filter(Boolean);
}
/* Arka birleşim: çizilen, tartılan ve sınanan tip; neden seçildiği ve payı en dar ölçüt.
   3.0.x yanıtında blok yoktur: liste yerine nedeni yazılır. */
function arkaSatir(a) {
  if (!a || !a.type) return [[T('ui.kt.durum'), a && a.reason_code ? `${T('ui.kt.ark.yok')}: ${T('ui.kt.ark.yokN.' + a.reason_code, a.reason_code)}` : T('ui.kt.ark.yok'), a && a.reason ? cumle(a.reason) : '', 'uyari']];
  const ad = k => T('ui.kt.ark.' + k, k), oteki = a.type === 'bolted' ? 'retaining_ring' : 'bolted', kg = { bolted: a.bolted_mass_kg, retaining_ring: a.retaining_ring_mass_kg }, dar = a.governing;
  return [[T('ui.kt.kapSecilen'), `${ad(a.type)} (${ad('n.' + a.reason_code)})`, a.request_rejected ? T('ui.kt.ark.ret') : '', a.request_rejected ? 'uyari' : null], [T('ui.kt.ark.eleman'), a.designation || '–'],
    [T('ui.kt.ark.kutle'), b(kg[a.type], 3, 'kg'), kg[oteki] != null ? TF('ui.kt.ark.oteki', { t: ad(oteki).toLocaleLowerCase(window.I18N.lang === 'tr' ? 'tr' : 'en'), v: nf(kg[oteki], 3) }) : ''],
    [T('ui.kt.ark.yuk'), b(a.separating_force_n == null ? null : a.separating_force_n / 1000, 1, 'kN')],
    dar && [T('ui.kt.ark.dar'), `${ad('o.' + dar)}: ${nf(a.governing_safety_factor, 2)}`, TF('ui.kt.ark.sinir', { v: nf(a.governing_limit, 2) })],
    a.outer_diameter_mm != null && [T('ui.kt.dis'), b(a.outer_diameter_mm, 1, 'mm')], a.axial_play_mm != null && [T('ui.kt.ark.bosluk'), b(a.axial_play_mm, 2, 'mm'), T('ui.kt.ark.boslukNot')]];
}

/* düz ve bombeli kapak: iki tipin emniyeti, seçilen tip, hüküm */
export function kapakSatir(e, y) {
  if (e.closure_type) return secilenKapak(e, y);
  const cz = (y && y.head_geometry && y.head_geometry.cad_model) || {}, farkli = cz.type && e.recommended_type && cz.type !== e.recommended_type;   /* CAD'in çizdiği kapak hesabın önerdiğinden ayrı tip olabilir (karar K5 bağlanana dek) */
  const t = e.head_safety_factor_by_type || {}, a = k => T('ui.kt.kap.' + k, k), tot = e.safety_factor_is_tautological === true, v = String(e.safety_factor_verdict || '');
  return [[T('ui.kt.kapCizilen'), cz.type ? `${a(cz.type)}, ${b(sayi(cz, 'thickness_mm'), 2, 'mm')}` : null, farkli ? T('ui.kt.kapFarkli') : ''], [T('ui.kt.kapTip'), e.recommended_type ? a(e.recommended_type) : null], [T('ui.kt.kapKal'), b(sayi(e, 'head_thickness_used_mm'), 2, 'mm'), cumle(e.head_thickness_used_basis)], [T('ui.kt.kapDuz'), b(sayi(e, 'flat_head_thickness'), 2, 'mm')], [T('ui.kt.kapGer'), b(sayi(e, 'head_stress'), 1, 'MPa'), cumle(e.head_stress_model)], [TF('ui.kt.kapSf', { t: a('dished') }), b(sayi(t, 'dished'), 2), cumle(e.head_safety_factor_by_type_basis)], [TF('ui.kt.kapSf', { t: a('flat') }), b(sayi(t, 'flat'), 2), cumle(e.head_safety_factor_by_type_basis)], [T('ui.kt.hukum'), v ? tot ? T('ui.kt.hedefGeri') : window.I18N.has('panel.safety.vesselStatus.' + v) ? T('panel.safety.vesselStatus.' + v) : v : null]];
}
/* etki süresi: web süresinden ayrı büyüklük (V310/A11, action_time bloğu); hesaplanmadıysa satır yok */
function etkiSuresi(y) {
  const a = y.action_time || {}, r = a.action_time_band_s;
  if (a.status !== 'ok' || !say(a.action_time_s)) return false;
  return [T('ui.kt.etkiSure'), b(a.action_time_s, 2, 's') + (Array.isArray(r) ? ` (${nf(r[0], 2)}–${nf(r[1], 2)})` : ''), T('ui.kt.etkiSureNot')];
}
/* teslim edilen performansın dayanağı (deliveredBasisNoteHtml'in alanları) */
function teslim(y) {
  const d = y.delivered_performance_basis || {}, c = d.combustion_efficiency || {}, n = d.nozzle_efficiency_table || {}, k = d.kinetic_efficiency || {}, t = d.two_phase_loss || {}, src = x => T(x === 'user_input' || x === 'request_field' ? 'ui.kt.formdan' : 'ui.kt.varsayilan');
  const pn = y.particle_nozzle || {}, pb = pn.isp_loss_band_percent;
  const iki = pn.status === 'ok' && !pn.applied_to_isp && t.applied_to_isp !== true && t.calculable === false && Array.isArray(pb) && !t.not_applied_reason ? TF('ui.kt.ikiFazBant', { v: yuz(pn.isp_loss_percent), a: nf(pb[0], 1), b: nf(pb[1], 1) }) : t.applied_to_isp === true && say(t.applied_loss_percent) ? TF('ui.kt.ikiFazUyg', { v: yuz(t.applied_loss_percent, 2) }) : t.applied_to_isp !== false ? null : t.condensed_mass_fraction === 0 ? T('ui.kt.ikiFazYok') : t.not_applied_reason === 'request_efficiency_supplied' && say(t.not_applied_estimate_percent) ? TF('ui.kt.ikiFazForm', { v: yuz(t.not_applied_estimate_percent, 2) }) : t.calculable === false ? T('ui.kt.ikiFazHesaplanamaz') : T('ui.kt.ikiFazDahilDegil');
  return [say(c.value) && [T('ui.kt.yanmaVerim'), `${nf(c.value, 3)}, ${src(c.source)}`, cumle(c.basis)], say(n.value) && [T('ui.kt.nozulVerim'), `${nf(n.value, 3)}, ${src(n.source)}`, cumle(n.basis)], say(k.value) && k.source === 'request_field' && [T('ui.kt.kinetikVerim'), `${nf(k.value, 3)}, ${src(k.source)}`], [T('ui.kt.ikiFaz'), iki, cumle(t.basis)]];
}
