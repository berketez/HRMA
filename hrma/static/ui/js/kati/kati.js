/* Katı motor çalışma alanı (/yeni/kati).
   Girdi: form.js; hesap: POST /calculate_solid; ekran modeli: veri.js.
   Ekrandaki her sayı yanıttan ya da CAD planından okunur; yanma cephesi
   yayımlanan zaman serisinden çözülür (tane.js). */
import { $, $$, T, TF, SRV, sakin, nf, nfs, pct, esc, say, IK, ustBar, hap, hapBagla, tost, pencere, armaCiz } from '../cekirdek.js';
import { bc } from '../bicim.js';
import { varsayilanSatiri } from '../varsayilan.js';
import { rampaCss } from '../sivi_veri.js';
import { SAHNE } from '../sahne.js';
import { planDurumu } from '../plan_durumu.js';
import { alanCumlesi, bozukKutular, kodsuz, ozetCumlesi } from '../ret_metni.js';
import * as P from '../proje.js';
import * as O from '../oturum.js';
import * as F from './form.js';
import { modelKur, malzemeAdi, sayi, ara } from './veri.js';
import { Tane } from './tane.js';
import { eksenelKesit, taneKesiti, kesitYok, cepheYok, taneOzeti } from './kesit.js';
import { seri, noktalar, SERI } from './seri.js';
import { barutPenceresi, malzemePenceresi } from './katalog.js';
import { kosuDegisti } from './montecarlo.js';
import { KatiCad, KatiAtes } from './gorunum.js';
import { gereksinimAdresi, motorGereksinimi } from '../tasarim/devret.js';
import { KatiSonuc, BOLUMLER, bolumVar, taneAdi, profilAdi, kapakSatir, sozel, KALDI } from './sonuc.js';

const GOR = ['calisma', 'cad', 'ates', 'sonuc'], E = $('#ekran'), ADRES = '/yeni/kati';
const W = { gor: 'calisma', alan: 'T', seri: 'F', sec: 'tane', t: 0, oyn: false };
let SEMA = null, m = null, tane = null, belge = null, proje = null, kirli = false, sonGovde = null, sonAnlik = null, calisiyor = false, ret = null;

/* ---------- iskelet ---------- */
const ust = () => ustBar(`<details class="menu"><summary aria-label="${esc(T('ui.projeMenusu'))}"><span class="pr"></span><i class="kd" hidden></i>${IK.asagi}</summary><div class="acilir">${[['kaydet', 'ui.kaydet'], ['farkli', 'ui.farkliKaydet'], ['ac', 'ui.projeAc'], ['yeni', 'ui.yeni'], ['sifirla', 'ui.kt.sifirla'], ['eski', 'ui.eskiSayfa']].map(([k, a]) => `<button data-is="${k}">${esc(T(a))}</button>`).join('')}</div></details><nav class="gor" aria-label="${esc(T('ui.gorunumler'))}">${GOR.map(g => `<a href="#${g}" ${g === W.gor ? 'aria-current="page"' : ''}>${esc(T('ui.gor.' + g))}</a>`).join('')}<a href="/yeni/analiz">${esc(T('ui.analizler'))}</a>${window.I18N.has('ui.ucus') ? `<a href="/yeni/ucus" data-ucus>${esc(T('ui.ucus'))}</a>` : ''}</nav>`);
function iskelet() {
  E.innerHTML = `${ust()}<dl class="kunye" id="kunye"></dl><div class="calis"><nav class="sol" aria-label="${esc(T('ui.girdilerVeAnalizler'))}"><h2 data-i18n="ui.girdiler">${esc(T('ui.girdiler'))}</h2><div id="form"></div><h2 data-i18n="ui.analizler">${esc(T('ui.analizler'))}</h2><div class="nav1" id="anl"></div></nav>
<main class="orta"><div class="bar"><div id="ah"></div><div class="cubuk" id="cb"></div><button class="dug ana" id="hesapla"></button></div>
<div class="sahnek"><div class="ksahne"><div class="kust"><button class="tkes" id="tkes" data-p="tane"></button><div class="kan"><h3 id="kantb"></h3><dl id="kan"></dl><p id="kannot"></p></div></div><div class="ekes" id="ekes" role="img"><svg></svg></div></div><div class="bosluk" id="bosluk"></div><div id="bayat"></div></div>
<div class="altg"><div id="alth" style="max-width:100%;overflow-x:auto;scrollbar-width:none"></div></div><div class="zamans"><button class="oyn" id="oyn"></button><input class="kaydir" id="zaman" type="range" min="0" max="1000" step="1" value="0"><output id="zy"></output></div><div class="altc"><div class="oku" id="oku"></div><div id="graf"></div></div></main>
<aside class="sagp"><section class="uyk ret" id="ret" role="alert" hidden></section><section class="secp" id="secp"></section><section class="ceak" id="ceak"></section><section class="uyk" id="uyk"></section></aside></div>
<div class="gsec" id="gCad" hidden></div><div class="gsec" id="gAtes" hidden></div><div class="gsec" id="gSonuc" hidden></div><p class="gbayat" id="gbayat"></p>`;
}
function adYaz() { $('.ust .pr').textContent = $('.ust .pr').title = proje || T('ui.adsiz'); $('.ust .pr').title = proje || '';   /* dar üst şeritte ad kısalırsa tamamı ipucunda */
  const k = $('.ust .kd'); k.hidden = !kirli; k.textContent = T('ui.kaydedilmedi'); document.title = `${proje || T('ui.adsiz')} – HRMA`; }

/* ---------- görünümler ---------- */
const GV = {};
function gorYaz() {
  const g = GOR.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'calisma';
  W.gor = g; E.dataset.gor = g;
  $$('.gor a').forEach(a => a.hash === '#' + g ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  $('#kunye').hidden = $('.calis').hidden = g !== 'calisma';
  $('#gCad').hidden = g !== 'cad'; $('#gAtes').hidden = g !== 'ates'; $('#gSonuc').hidden = g !== 'sonuc';
  $('#gbayat').textContent = T('ui.bayat');
  if (g !== 'calisma') oynat(false);
  if (g === 'cad') (GV.cad = GV.cad || new KatiCad($('#gCad'))).yukle(m && m.plan ? m : null);
  else if (g === 'ates') (GV.ates = GV.ates || new KatiAtes($('#gAtes'))).yukle(m && m.plan ? m : null);
  else if (g === 'sonuc') (GV.sonuc = GV.sonuc || new KatiSonuc($('#gSonuc'), SEMA)).yukle(m);
  if (g !== 'ates' && GV.ates) { GV.ates.oyn = false; GV.ates.dugme(); }
  planDurumu(m); SAHNE.kirlet();
}
function sonucaGit(k) { GV.sonuc = GV.sonuc || new KatiSonuc($('#gSonuc'), SEMA); GV.sonuc.bol = k; if (GV.sonuc.m === m) GV.sonuc.sec(k); location.hash = '#sonuc'; }

/* ---------- künye şeridi ---------- */
function kunyeYaz() {
  const o = m, AD = { itki: 'ui.kt.ortItki', isp: 'ui.k.isp', impuls: 'ui.kt.impuls', yanma: 'ui.k.yanma', basinc: 'ui.kt.tepeBasinc', bogaz: 'ui.k.bogaz', itici: 'ui.kt.iticiKutle', emniyet: 'ui.k.emniyet' };
  const v = o ? { itki: [o.itki, x => nf(x) + ' N', o.tepe == null ? '' : TF('ui.kt.tepeli', { v: nf(o.tepe) })], isp: [o.isp, x => nf(x, 1) + ' s', !o.deniz ? T('ui.kt.testOrtami') : o.ispV == null ? '' : TF('ui.vakumlu', { v: nf(o.ispV, 1) })], impuls: [o.impuls, x => nf(x) + ' N·s', ''], yanma: [o.yanma, x => nf(x, 2) + ' s', ''], basinc: [o.pTepe, x => nf(x, 1) + ' bar', ''], bogaz: [o.dt, x => 'Ø' + bc('mm', x, 'mm'), ''], itici: [o.itici, x => nf(x, 2) + ' kg', ''], emniyet: [o.sfGecersiz ? null : o.sf, x => nf(x, 2), ''] } : {};
  $('#kunye').innerHTML = Object.keys(AD).map(k => { const [x, f, n] = v[k] || [null]; return `<div><dt>${esc(T(AD[k]))}</dt><dd>${x == null ? `<span class="yok">${o ? esc(k === 'emniyet' && o.sfGecersiz ? T('ui.kt.hukumYok') : T('ui.verilmedi')) : '–'}</span>` : esc(f(x)) + (n ? `<small>${esc(n)}</small>` : '') + (k === 'emniyet' ? emniyetNotu() : '')}</dd></div>`; }).join('');
}
/* çözücünün kendi boyutlandırdığı cidarda katsayı doğrulama değildir: onay işareti konmaz */
function emniyetNotu() { if (m.sfToto) return `<small title="${esc(T('ui.kt.sfTotoUzun'))}">${esc(T('ui.kt.sfToto'))}</small>`; return m.sfHedef == null ? '' : `<span class="huk">${m.sf >= m.sfHedef ? IK.tamam : KALDI}${esc(TF('ui.hedef', { v: nf(m.sfHedef, 2) }))}</span>`; }
const uyariOzet = () => { const n = m.UYAR.filter(u => u.s !== 'bilgi').length; return m.UYAR.length ? TF('ui.uyariSay', { n, b: m.UYAR.length - n }) : T('ui.uyariYok'); };
function analizYaz() {
  const y = m && m.y, cs = m && m.cea.find(c => c.quantity === 'c_star'), k = { yanma: () => m.yanma == null ? '' : nf(m.yanma, 2) + ' s', basarim: () => m.isp == null ? '' : nf(m.isp, 1) + ' s', mc: () => '', yapi: () => m.sfGecersiz || m.sf == null ? '' : nf(m.sf, 2), isil: () => { const t = sayi(y, 'thermal_analysis.heat_transfer.case_temperature_k'); return t == null ? '' : nf(t) + ' K'; }, atesleyici: () => { const g = sayi(y, 'cad_design.igniter_system.igniter_grain.mass'); return g == null ? '' : nf(g, 1) + ' g'; }, kutle: () => m.toplam == null ? '' : nf(m.toplam, 2) + ' kg', tanefea: () => '', kararlilik: () => { const v = sayi(y, 'acoustic_modes.modes.0.frequency_hz'); return v == null ? '' : nf(v) + ' Hz'; }, gecici: () => '', imalat: () => '', maliyet: () => { const c = sayi(y, 'cost_analysis.cost_per_flight.recurring_cost_usd'); return c == null ? '' : nf(c) + ' USD'; }, cea: () => cs ? pct(cs.delta_pct) + ' c*' : '', uyari: uyariOzet };
  $('#anl').innerHTML = BOLUMLER.map(b => b[0]).filter(b => b !== 'genel').map(b => { const v = bolumVar(b, m); return `<button data-an="${b}" ${v ? '' : 'disabled'}>${esc(T('ui.kt.b.' + b))}<em>${v ? esc(k[b]()) : ''}</em></button>`; }).join('');
}

/* ---------- kesitler ---------- */
let kareSirasi = 0;
function kesitCiz() {
  const bos = $('#bosluk'), sh = $('.ksahne');
  bos.hidden = !!m; sh.hidden = !m;
  if (!m) { bos.innerHTML = `<b>${esc(T(calisiyor ? 'ui.hesaplaniyor' : 'ui.henuzHesapYok'))}</b><span>${esc(calisiyor ? '' : T('ui.henuzHesapNot'))}</span>`; return; }
  const tb = m.E ? m.E.tb : 0, bitti = !!m.E && W.t >= tb, w = tane && tane.w ? tane.wAni(W.t) : null, d = $('#tkes'), ek = $('#ekes'), g = m.y.grain_design || {};
  d.innerHTML = tane && tane.k ? `<svg viewBox="0 0 300 300" aria-hidden="true">${taneKesiti(m, tane, w, { bitti, alan: W.alan })}</svg><span class="aat">A–A</span>` : `<span class="yokk">${esc(kesitYok(tane))}</span>`;
  d.setAttribute('aria-label', `${T('ui.kt.taneKesiti')}: ${taneAdi(m)}, ${taneOzeti(m)}`);
  const sv = $('svg', ek), GE = ek.clientWidth, YU = ek.clientHeight;
  if (m.G && GE) { sv.setAttribute('viewBox', `0 0 ${GE} ${YU}`); sv.innerHTML = eksenelKesit(m, tane, w, { W: GE, H: YU, alan: W.alan, bitti }); } else sv.innerHTML = `<text x="16" y="${YU / 2}">${esc(m.planNeden ? TF('ui.cadYok', { neden: m.planNeden }) : T('ui.kt.planBekle'))}</text>`;
  ek.setAttribute('aria-label', T('ui.kt.motorKesiti'));
  /* o anın değerleri */
  const al = k => { const n = noktalar(m, k), c = SERI[k]; if (!n) return null; if (bitti && !(c.son && m.E.son)) return null; const v = bitti ? m.E.son[c.son] : ara(m.E, m.E[k], W.t); return v == null ? null : nf(v, c.d) + (c.b ? ' ' + c.b : ''); };
  $('#kantb').textContent = profilAdi(m);
  const web = say(g.web_burnout_mm) ? g.web_burnout_mm : null;
  $('#kan').innerHTML = [['ui.kt.zaman', nf(W.t, 2) + ' s'], ['ui.kt.yananKal', w == null ? null : `${nf(Math.min(w, web == null ? w : web), 1)}${web == null ? '' : ' / ' + nf(web, 1)} mm`], ['ui.odaBasinci', al('p')], ['ui.itki', al('F')], ['ui.kt.g.alan', al('A')], ['Kn', al('Kn')]].filter(r => r[1] != null).map(([k, v]) => `<div><dt>${esc(k.startsWith('ui.') ? T(k) : k)}</dt><dd>${esc(v)}</dd></div>`).join('');
  $('#kannot').textContent = [cepheYok(tane), bitti ? T('ui.kt.tukendi') : '', tane && tane.k && g.grain_type === 'finocyl' ? T('ui.kt.finNot') : tane && tane.k && g.grain_type === 'slotted' ? T('ui.kt.yarNot') : ''].filter(Boolean).join(' ');
  secIsaret();
}

/* ---------- zaman ---------- */
function zamanYaz(t, kaynak) {
  if (!m || !m.E) return;
  /* zaman yayımlanan örneklere oturur: ekrandaki her değer dizinin kendi noktasıdır */
  const X = m.E.son ? [...m.E.t, m.E.son.t] : m.E.t; let i = 0; while (i < X.length - 1 && X[i + 1] <= t + 1e-9) i++; if (i < X.length - 1 && X[i + 1] - t < t - X[i]) i++;
  W.t = X[i]; W.i = i;
  const z = $('#zaman'); if (kaynak !== 'surgu') z.value = W.t / m.E.tb * 1000;
  z.style.setProperty('--o', z.value / 10 + '%'); z.setAttribute('aria-valuetext', nf(W.t, 2) + ' s');
  $('#zy').textContent = `${nf(W.t, 2)} / ${nf(m.E.tb, 2)} s`;
  cancelAnimationFrame(kareSirasi); kareSirasi = requestAnimationFrame(kesitCiz);
  if (kaynak !== 'grafik') { const g = $('#graf'), n = noktalar(m, W.seri); if (g._izle && n) g._izle(Math.min(i, n.x.length - 1)); }
}
let oynKare = 0;
function oynat(ac) {
  if (!m || !m.E) return; W.oyn = ac && !sakin.matches; cancelAnimationFrame(oynKare);
  const b = $('#oyn'); b.innerHTML = W.oyn ? '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 2h2.4v8H2.5zM7.1 2h2.4v8H7.1z" fill="currentColor"/></svg>' : '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M3 1.8 10 6 3 10.2Z" fill="currentColor"/></svg>'; b.setAttribute('aria-label', T(W.oyn ? 'ui.kt.durdur' : 'ui.kt.oynat')); b.title = b.getAttribute('aria-label');
  if (ac && sakin.matches) { zamanYaz(W.t >= m.E.tb ? 0 : W.t + m.E.tb / 5); return; }
  if (!W.oyn) return;
  if (W.t >= m.E.tb) W.t = 0;
  const hiz = m.E.tb > 15 ? Math.ceil(m.E.tb / 12) : 1; let o = performance.now(), s = W.t;
  const f = n => { if (!W.oyn) return; const d = Math.min(.1, (n - o) / 1000); o = n; s += d * hiz; zamanYaz(s); if (W.t >= m.E.tb) return oynat(false); oynKare = requestAnimationFrame(f); };
  oynKare = requestAnimationFrame(f);
}

/* ---------- seçili parça ---------- */
const PARCALAR = ['tane', 'kasa', 'kapak', 'nozul'];
function parcaBilgisi() {
  const y = m.y, g = y.grain_design || {}, n = (v, d, b = '') => v == null ? null : nf(v, d) + b, S = (p, d, b) => n(sayi(y, p), d, b), c = 'structural_analysis.case_analysis.', e = (y.structural_analysis || {}).end_cap_analysis, ww = g.wagon_wheel || {};
  const tip = { star: [['ui.kt.uc', n(g.star_points, 0)], ['ui.kt.ucDer', n(g.point_depth, 1, ' mm')]], finocyl: [['ui.kt.kanat', say(g.fin_count) ? `${nf(g.fin_count)} × ${nf(g.fin_width_mm, 1)} × ${nf(g.fin_depth_mm, 1)} mm` : null], ['ui.kt.kanatBoy', n(g.finned_length_mm, 0, ' mm')], ['ui.kt.duzBoy', n(g.plain_length_mm, 0, ' mm')], ['ui.kt.kanatYer', T('ui.kt.kanatYerYok')]], slotted: [['ui.kt.yarik', say(g.slot_count) ? `${nf(g.slot_count)} × ${nf(g.slot_width_mm, 1)} × ${nf(g.slot_depth_mm, 1)} mm` : null], ['ui.kt.yarikYer', n(g.grain_length_mm, 0, ' mm')]], wagon_wheel: [['ui.kt.delik', say(ww.hole_count) ? `1 + ${nf(ww.hole_count)}, Ø${nf(ww.hole_diameter_mm, 1)} mm` : null], ['ui.kt.bolum', n(ww.pitch_diameter_mm, 1, ' mm')]], bates: [['ui.kt.segment', say(g.number_of_segments) ? `${nf(g.number_of_segments)} × ${nf(g.segment_length_mm, 1)} mm` : null], ['ui.kt.bosluk', n(g.grain_gap_mm, 1, ' mm')]] }[g.grain_type] || [];
  return {
    tane: [taneAdi(m), [['ui.kt.dis', bc('mm', sayi(g, 'outer_diameter_mm'), 'mm')], ['ui.kt.cekirdek', g.grain_type === 'end_burner' || g.grain_type === 'wagon_wheel' ? null : bc('mm', sayi(g, 'inner_diameter_mm'), 'mm')], ['ui.kt.boyT', bc('mm', sayi(g, 'grain_length_mm'), 'mm')], ...tip, ['ui.kt.web', bc('mm', say(ww.min_web_mm) ? ww.min_web_mm : sayi(g, 'web_thickness_mm'), 'mm')], ['ui.kt.webYanan', bc('mm', sayi(g, 'web_burnout_mm'), 'mm')], ['ui.kt.iticiKutle', bc('kg', m.itici, 'kg')], ['ui.kt.doluluk', say(g.volumetric_loading) ? pct(g.volumetric_loading * 100, 0).replace('+', '') : null], ['ui.kt.knBas', n(g.Kn_initial, 1)]]],
    kasa: [T('ui.kt.kasa'), [['ui.d.malzeme', malzemeAdi(((y.structural_analysis || {}).case_analysis || {}).case_material)], ['ui.kt.cidar', S(c + 'wall_thickness_mm', 2, ' mm')], [TF('ui.kt.cemberP', { p: nf(m.pc, 1) }), S(c + 'hoop_stress_mpa', 1, ' MPa')], ['ui.kt.akma', S(c + 'yield_strength_mpa', 0, ' MPa')], ['ui.kt.sfMeop', m.sfGecersiz ? T('ui.kt.hukumYok') : n(m.sf, 2)], ['ui.kt.p.patlama', S('safety_analysis.pressure_safety.burst_pressure_bar', 1, ' bar')], ['ui.kt.kasaSon', S('thermal_analysis.heat_transfer.case_temperature_k', 1, ' K')]]],
    kapak: [T('ui.kt.kapak'), e ? kapakSatir(e, m.y).map(r => [null, r[1], r[0]]) : []],
    nozul: [T('ui.kt.nozul'), [['ui.d.malzeme', malzemeAdi((y.motor_geometry || {}).nozzle_material)], ['ui.kt.bogazCap', n(m.dt, 2, ' mm')], ['ui.d.cikisCap', n(m.de, 2, ' mm')], ['ui.d.genisleme', n(m.eps, 2)], ['ui.kt.yakAci', S('motor_geometry.nozzle_angles.convergent_half_angle_deg', 1, '°')], ['ui.kt.irakAci', S('motor_geometry.nozzle_angles.divergent_half_angle_deg', 1, '°')], ['ui.d.cikisMach', m.cikis ? n(m.cikis.me, 2) : null], ['ui.d.cikisP', m.cikis ? n(m.cikis.pe, 3, ' bar') : null], ['ui.kt.t.bogaz', S('nozzle_material_analysis.adiabatic_wall_temperature_k', 0, ' K')]]]
  };
}
function secYaz() {
  const e = $('#secp'); e.hidden = !m; if (!m) return;
  const P0 = parcaBilgisi(), [b, r] = P0[W.sec];
  e.innerHTML = `${hap(Object.fromEntries(PARCALAR.map(k => [k, T('ui.kt.' + (k === 'nozul' ? 'nozul' : k))])), W.sec, T('ui.motorBolumu'))}<h3></h3><dl class="dl">${r.filter(a => a[1] != null && a[1] !== '').map(a => `<div><dt>${esc(a[0] ? T(a[0]) : a[2])}</dt><dd${sozel(a[1]) ? ' class="soz"' : ''}>${esc(a[1])}</dd></div>`).join('')}</dl>`;
  $('h3', e).textContent = b; hapBagla($('.hap', e), k => { W.sec = k; secYaz(); });
}
function secIsaret() { $('#tkes').classList.toggle('a', W.sec === 'tane'); }

/* ---------- sağ panel: CEA, uyarılar, varsayılanlar ---------- */
function sagYaz() {
  const c = $('#ceak'), u = $('#uyk'); c.hidden = u.hidden = !m; if (!m) return;
  const hs = { chamber_molecular_weight: 2, chamber_gamma: 3, expansion_ratio_optimum: 2, thrust_coefficient_optimum: 3, isp_optimum: 1 }, h = r => hs[r.quantity] == null ? 0 : hs[r.quantity];
  c.innerHTML = `<h2>${esc(T('ui.ceaBas'))}</h2>` + (m.cea.length ? `<table><thead><tr><th></th><th>CEA</th><th>HRMA</th><th>${esc(T('ui.fark'))}</th></tr></thead><tbody>${m.cea.map(r => `<tr><td>${esc(window.I18N.has('ui.c.' + r.quantity) ? T('ui.c.' + r.quantity) : r.quantity)}</td><td>${nf(r.cea, h(r))}</td><td>${nf(r.hrma, h(r))}</td><td>${r.relation === 'identical_source' ? esc(T('ui.ayni')) : pct(r.delta_pct)}</td></tr>`).join('')}</tbody></table>${m.cea.some(r => r.relation === 'identical_source') ? `<p class="acikla">${esc(T('ui.ceaNot'))}</p>` : ''}` : `<p class="acikla">${esc(T('ui.ceaYok'))}</p>`);
  const b = document.createElement('h2'); b.textContent = uyariOzet(); u.replaceChildren(b);
  m.UYAR.forEach(q => { const d = document.createElement('details'), s = document.createElement('summary'), a = document.createElement('span'), g = document.createElement('span'); d.dataset.s = q.s; if (q.kod) d.dataset.kod = q.kod; s.innerHTML = q.s === 'bilgi' ? IK.bilgi : IK.uyari; g.className = 'gizli'; g.textContent = T(q.s === 'bilgi' ? 'ui.bilgi' : 'ui.uyari') + ': '; a.append(g, q.b); s.append(a); d.append(s); if (q.g) { const p = document.createElement('p'); p.textContent = q.g; d.append(p); } else d.classList.add('tek'); u.append(d); });
  const vd = varsayilanSatiri(m.varsayilan, F); if (vd) u.append(vd);
  const r = document.createElement('button'); r.type = 'button'; r.className = 'dug'; r.dataset.is = 'ara'; r.textContent = T('ui.baskaMotor'); r.title = T('ui.baskaMotorNot'); u.append(r);
}

/* ---------- alt grafik ---------- */
function altYaz() {
  const g = $('#graf'); $('#oku').innerHTML = ''; $('.zamans').hidden = !(m && m.E);
  if (!m) { if (g._ro) { g._ro.disconnect(); g._ro = null; } g.className = 'gbos'; g.style.height = '222px'; g.textContent = ''; return; }
  seri(g, m, W.seri, { h: Math.max(150, Math.min(222, g.parentElement.clientHeight - 4)), okuEl: $('#oku'), pad: { t: 22, b: 40, l: 62, r: 26 }, onSec: i => { oynat(false); zamanYaz(noktalar(m, W.seri).x[i], 'grafik'); } });
  zamanYaz(W.t);
}
function cubukYaz() { const A = m && m.AKIS[W.alan]; $('#cb').innerHTML = A ? `<b>${nf(A.min, A.d)}</b><i style="background:${rampaCss(A)}"></i><span><b>${nf(A.max, A.d)}</b> ${esc(A.birim || 'Mach')}</span>` : ''; }
function dugmeYaz() { const b = $('#hesapla'); b.textContent = T(calisiyor ? 'ui.hesaplaniyor' : 'ui.hesapla'); b.disabled = calisiyor; }
function hepsi() {
  if (m && !m.AKIS[W.alan]) W.alan = Object.keys(m.AKIS)[0] || 'T';
  kunyeYaz(); analizYaz();
  $('#ah').innerHTML = m && Object.keys(m.AKIS).length > 1 ? hap(Object.fromEntries(Object.entries(m.AKIS).map(([k, a]) => [k, a.ad])), W.alan, T('ui.alanSec')) : '';
  $('#alth').innerHTML = hap(Object.fromEntries(Object.entries(SERI).map(([k, s]) => [k, T(s.ad)])), W.seri, T('ui.altGrafik'));
  $('#zaman').setAttribute('aria-label', T('ui.kt.zaman'));
  cubukYaz(); kesitCiz(); secYaz(); sagYaz(); altYaz(); oynat(false); dugmeYaz(); bayatYaz(); adYaz(); gorYaz();
}

/* ---------- bayat sonuç ----------
   Ölçüt eski sayfanınkidir: FlightHandoff.changedMotorFields; çözücünün
   okumadığını beyan ettiği alanlar motoru değiştirmez. */
function bayatYaz() {
  $$('.al.dg').forEach(e => e.classList.remove('dg'));
  const k = $('#bayat');
  if (!sonGovde || !m) { k.replaceChildren(); E.classList.remove('bayat'); return; }
  const y = JSON.parse(JSON.stringify(F.govde())), d = window.FlightHandoff.changedMotorFields(sonGovde, y, m.y) || [], bayat = d.length > 0 || !!ret;
  E.classList.toggle('bayat', bayat);
  if (!bayat) { k.replaceChildren(); return; }
  d.forEach(a => { const q = document.getElementById(a); if (q && q.closest('.al')) q.closest('.al').classList.add('dg'); });
  const yaz = (a, v) => v === undefined || v === null ? T('ui.bos') : say(v) ? nfs(v) + (F.alanBirimi(a) ? ' ' + F.alanBirimi(a) : '') : String(v), cum = a => [sonGovde[a], y[a]].some(say) ? TF('ui.bayatYerine', { ad: F.alanAdi(a), eski: yaz(a, sonGovde[a]), yeni: yaz(a, y[a]) }) : TF('ui.bayatDegisti', { ad: F.alanAdi(a) });
  const w = document.createElement('div'), s = document.createElement('span'), b = document.createElement('b'), g = document.createElement('button');
  w.className = 'bayatlik'; w.setAttribute('role', 'status'); w.innerHTML = IK.uyari; b.textContent = T('ui.bayat');
  s.append(b, d.length ? ' ' + d.slice(0, 2).map(cum).join('; ') + (d.length > 2 ? '; ' + TF('ui.bayatDaha', { n: d.length - 2 }) : '') + '.' : '');
  g.textContent = T('ui.geriAl'); g.onclick = () => { retYaz(null); F.anligaDon(sonAnlik); };
  w.append(s, g); k.replaceChildren(w);
}

/* ---------- ret: eski sayfanın çözücüsü (_solidRetMetni + HRMAReject.metni) ---------- */
function retMetni(g, durum) {
  /* sabit lüle girdisinin retleri: cümle sözlükten, sayılar yanıttan */
  const lk = 'ui.kt.ret.' + g.error_code, lf = (Array.isArray(g.invalid_fields) ? g.invalid_fields : [])[0] || {}, la = lf.accepted_range || [];
  if (g.error_code && window.I18N.has(lk)) return TF(lk, { ad: F.alanAdi(lf.field), v: say(lf.submitted) ? nfs(lf.submitted) : String(lf.submitted), lo: !say(la[0]) ? '' : g.error_code === 'fixed_nozzle_input_invalid' ? (la[0] > 0 ? '≥ ' + nf(la[0], 2) : '> 0') : nf(la[0], 2), hi: say(la[1]) ? nf(la[1], 2) : '' });
  const q = Object.assign({}, g);
  if (typeof q.message === 'string' && q.message) q.message = SRV(q.message); else if (typeof q.error === 'string' && q.error) q.error = SRV(q.error);
  const c = q.message || q.error || '';
  if (c && Array.isArray(q.invalid_fields) && q.invalid_fields.length && q.invalid_fields.every(f => { const a = f && typeof f === 'object' ? f.field : f; return typeof a === 'string' && a && c.includes('(' + a + ')'); })) q.invalid_fields = [];
  return window.HRMAReject && window.HRMAReject.metni ? window.HRMAReject.metni(q, durum) : c || 'HTTP ' + durum;
}
function retYaz(g, durum) {
  const k = $('#ret'); ret = g || null;
  $$('.al.hatali').forEach(e => { e.classList.remove('hatali'); $('input,select', e).removeAttribute('aria-invalid'); }); $$('small[data-ret]').forEach(e => e.remove());
  k.hidden = !g; if (!g) return;
  /* sunucu tek çaplı biçimde eksik çapı kasa alanının adıyla bildirir; bu formda zorunlu olan tanenin dış çapıdır, kasa iç çapı boş kalabilir */
  const kutu = f => f && f.field === 'chamber_diameter' && f.reason === 'not_supplied' && ($('#outer_diameter') || {}).value === '' ? Object.assign({}, f, { field: 'outer_diameter' }) : f;
  const l = [], ek = q => { const f = kutu(q); if (f && typeof f.field === 'string' && f.field && !l.some(x => x.field === f.field)) l.push(f); };
  (Array.isArray(g.invalid_fields) ? g.invalid_fields : []).forEach(f => ek(f && typeof f === 'object' ? f : { field: f }));
  if (typeof g.field === 'string') ek({ field: g.field, accepted_range: g.accepted_range, unit: g.unit });
  (Array.isArray(g.missing_fields) ? g.missing_fields : []).forEach(a => ek({ field: a, reason: 'not_supplied' }));
  const h = document.createElement('h2'), p = document.createElement('p'); h.textContent = T('ui.ret'); p.textContent = kodsuz(g.__metin || retMetni(g, durum)); k.replaceChildren(h, p); const cumle = [];
  l.forEach(f => {
    const e = document.getElementById(f.field), a = f.accepted_range, b = f.unit ? String(f.unit) : F.alanBirimi(f.field), lo = Array.isArray(a) ? a[0] : f.min, hi = Array.isArray(a) ? a[1] : f.max; if (!e || !e.closest('.al')) return;
    const bz = f.reason === 'not_a_number', tek = alanCumlesi({ ad: F.alanAdi(f.field), birim: b, bos: f.reason === 'not_supplied', bozuk: bz, v: e.value !== '' ? Number(e.value) : null, lo, hi });
    const n = bz ? tek : f.reason === 'not_supplied' ? T('ui.kt.gerekli') : say(lo) && say(hi) ? TF('ui.kt.aralik', { lo: nfs(lo), hi: nfs(hi), b }) : T('ui.kt.kabulEdilmedi');
    e.closest('.al').classList.add('hatali'); e.setAttribute('aria-invalid', 'true'); F.not(f.field, n, 'ret');
    const d = document.createElement('button'); d.type = 'button'; d.className = 'retalan'; cumle.push([tek, f.field]); d.textContent = tek || `${F.alanAdi(f.field)}: ${n}`; d.onclick = () => F.alanaGit(f.field); k.append(d);
  });
  if (cumle.length && cumle.every(q => q[0])) { p.title = p.textContent; p.textContent = ozetCumlesi(cumle.map(q => q[0])); if (cumle.length === 1) $('.retalan', k).textContent = F.alanAdi(cumle[0][1]); }
  const ilk = l.find(f => document.getElementById(f.field)); if (ilk) F.alanaGit(ilk.field);
}

/* ---------- hesap ---------- */
async function planGetir(y) {            /* CAD planı sayılardan sonra gelir: sonuç bekletilmez */
  let plan = null, neden = '';
  try { const c = await fetch('/api/ui/cad-plan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ motor_type: 'solid', results: y }) }), d = await c.json(); if (c.ok && d.status === 'ok') plan = d; else neden = String(SRV(d.message || d.status || 'HTTP ' + c.status)); } catch (e) { neden = e.message; }
  if (!m || m.y !== y) return;
  if (!plan) { m.planNeden = neden; planDurumu(m); tost(TF('ui.cadYok', { neden }), 8000); kesitCiz(); return; }
  m = modelKur(y, m.govde, plan); hepsi();
}
function sonucuKoy(y, govde) {
  m = modelKur(y, govde, null); tane = new Tane(y, m.E);
  W.t = m.E ? m.E.tb * .35 : 0;          /* açılış karesi: cephe ilerlemiş, tane henüz bitmemiş */
}
async function hesapla() {
  if (calisiyor) return;
  const t = $('.tost'); if (t) t.hidden = true;
  const bozuk = bozukKutular(); if (bozuk.length) { retYaz({ __metin: ' ', invalid_fields: bozuk.map(e => ({ field: e.id, reason: 'not_a_number' })) }, 0); return; }
  /* dış çap boşken gönderilen kasa iç çapını sunucu tek çaplı biçim sanır, taneyi o çapta hesaplar: burada iki çap ayrı kutudur, istek gitmez */
  { const g = F.govde(), dolu = k => g[k] !== undefined && g[k] !== null; if (!dolu('outer_diameter') && ['chamber_diameter', 'grain_length', 'core_diameter'].every(dolu)) { retYaz({ __metin: ' ', invalid_fields: [{ field: 'outer_diameter', reason: 'not_supplied' }] }, 0); hepsi(); return; } }
  calisiyor = true; dugmeYaz(); if (!m) kesitCiz();
  const form = F.govde(), metin = JSON.stringify(form), an = F.anlik();
  try {
    let r, y = null;
    try { r = await fetch('/calculate_solid', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: metin }); } catch (e) { retYaz({ __metin: TF('ui.baglantiYok', { neden: e.message }) }, 0); return; }
    try { y = await r.json(); } catch (e) { y = null; }
    if (!y || typeof y !== 'object') { retYaz({ __metin: 'HTTP ' + r.status }, r.status); return; }
    if (!r.ok || y.error) { retYaz(y, r.status); return; }
    retYaz(null); window.currentResults = y; window.ucusHesapFormu = { results: y, form };
    if (window.FlightHandoff) window.FlightHandoff.publish(y, { motor_type: 'solid' });
    const once = F.govde(); F.geriBesle(y); /* çıktı alanları çözücüden dolar (throat_diameter, kütleler …) */
    const sonra = F.govde(); sonGovde = JSON.parse(metin); sonAnlik = JSON.stringify(once) === metin ? F.anlik() : an; /* hesap sürerken girdi değiştiyse "Geri al" gönderilen girdiye döner */ sonucuKoy(y, sonGovde); kosuDegisti(window.ucusHesapFormu); import('../analiz/devir.js').then(d => d.devret('solid', proje, d.hesapGovdesi(form, once, sonra), y)).catch(() => {}); planGetir(y);
  } finally { calisiyor = false; hepsi(); }
}

/* ---------- proje ---------- */
function ozetKur() {                     /* project_bar.js serializeResultsSummary (katı kolu); yalnız güncel sonuç için */
  if (!m || E.classList.contains('bayat')) return null;
  const y = m.y, o = {}, put = (k, v) => { if (say(v)) o[k] = v; }, F0 = (y.thrust_curve || {}).thrust;
  put('total_impulse_Ns', y.total_impulse); put('burn_time_s', y.burn_time); put('chamber_pressure_bar', y.chamber_pressure); put('isp_s', y.isp_sea_level);
  if ('isp_s' in o) o.isp_basis = 'sea_level';
  if (Array.isArray(F0) && F0.length) put('peak_thrust_N', Math.max(...F0));
  if (!Object.keys(o).length) return null;
  o.computed_with_version = document.documentElement.dataset.surum; return o;
}
/* Bu sayfanın bilmediği alanlar (yörünge, analiz güvertesi, uçuş kurulumu) aynen geri yazılır */
function belgeKur(ad) { const g = (belge && belge.inputs) || {}, p = { format: 'hrma-project', format_version: 1, motor_type: 'solid', name: ad, inputs: Object.assign({}, g, { fields: Object.assign({}, g.fields || {}, F.alanlariOku(), E.dataset.hedef == null ? {} : { hrma_ai_goal: E.dataset.hedef }) }) }, o = ozetKur(); if (belge && belge.description) p.description = belge.description; if (o) p.results_summary = o; return p; }
async function kaydetAd(ad, uzerine) {
  const b = belgeKur(ad);
  try { await P.kaydet(ad, b, uzerine); belge = b; proje = ad; kirli = false; adYaz(); if (m && !E.classList.contains('bayat')) import('../analiz/devir.js').then(d => d.devret('solid', ad, F.govde(), m.y)).catch(() => {}); /* analizler kayıtlı adı görsün */ try { history.replaceState(null, '', ADRES + '?project=' + encodeURIComponent(ad) + location.hash); } catch (e) { /* adres değişmez */ } tost(TF('ui.kaydedildi', { ad })); }
  catch (e) { if (e.status === 409 && !uzerine) { if (await pencere({ baslik: T('ui.farkliKaydet').replace('…', ''), metin: TF('ui.uzerineYaz', { ad }), dugmeler: [{ ad: T('ui.vazgec'), deger: null }, { ad: T('ui.uzerineYazDugme'), ana: true, deger: 1 }] })) return kaydetAd(ad, true); return; } tost(TF('ui.kaydedilemedi', { neden: e.message }), 8000); }
}
const birakilsinMi = async () => !kirli || !!await pencere({ baslik: T('ui.degisiklikVar'), dugmeler: [{ ad: T('ui.vazgec'), deger: null }, { ad: T('ui.degisiklikAt'), ana: true, deger: 1 }] });
const git = u => { kirli = false; location.href = u; };
/* ortak proje.js katıyı bugün eski sayfaya götürür (yaması kanıt dizininde) */
const adres = (tur, ad) => tur === 'solid' ? ADRES + '?project=' + encodeURIComponent(ad) : P.adresi(tur, ad);
const IS = {
  kaydet: () => proje ? kaydetAd(proje, true) : IS.farkli(), farkli: async () => { const a = await P.adSor(proje || ''); if (a) kaydetAd(a, a === proje); },
  /* sıfırlama = sayfanın açılış formu: varsayılanlar tek yerde (eski sayfanın HTML'i) durur */
  sifirla: async () => { if (await pencere({ baslik: T('ui.kt.sifirlaBas'), metin: T('ui.kt.sifirlaMetin'), dugmeler: [{ ad: T('ui.vazgec'), deger: null }, { ad: T('ui.kt.sifirlaDugme'), ana: true, deger: 1 }] })) git(ADRES); },
  /* hesaplanan motorun ortalama itkisi, süresi, ortamı ve emniyeti tasarım uzayının formunu doldurur */
  ara: async () => { const g = motorGereksinimi(m.y, { safety_factor: sayi(m.y, 'structural_analysis.case_analysis.design_safety_factor') }); if (await birakilsinMi()) git(gereksinimAdresi(g)); },
  ac: async () => { const p = await P.projeAcPenceresi(); if (p && await birakilsinMi()) git(adres(p.motor_type, p.name)); }, yeni: async () => { if (await birakilsinMi()) git('/yeni'); }, eski: async () => { if (await birakilsinMi()) git('/solid' + (proje ? '?project=' + encodeURIComponent(proje) : '')); }
};
/* Analizler'den ya da Uçuş'tan dönüş: form ve son hesap bırakıldığı gibi */
async function oturumdan(ad) {
  const o = await O.al('solid', ad); if (!o) return false; belge = o.belge; const f = (belge.inputs || {}).fields || {}; F.alanlariYaz(f); if (typeof f.hrma_ai_goal === 'string') E.dataset.hedef = f.hrma_ai_goal; proje = o.proje || null; kirli = o.kirli; adYaz();
  if (o.son) { const y = o.son.sonuc; window.currentResults = y; window.ucusHesapFormu = { results: y, form: o.son.govde }; if (window.FlightHandoff) window.FlightHandoff.publish(y, { motor_type: 'solid' }); sonGovde = o.son.govde; sonAnlik = (o.ek || {}).anlik || F.anlik(); sonucuKoy(y, sonGovde); kosuDegisti(window.ucusHesapFormu); planGetir(y); hepsi(); } return true;
}
async function projeYukle(ad) {
  try {
    const d = await P.yukle(ad), b = d.project || {};
    if (b.motor_type && b.motor_type !== 'solid' && P.YOL[b.motor_type]) { git(adres(b.motor_type, ad)); return; }
    belge = b; F.alanlariYaz((b.inputs || {}).fields || {}); if (typeof ((b.inputs || {}).fields || {}).hrma_ai_goal === 'string') E.dataset.hedef = b.inputs.fields.hrma_ai_goal; proje = b.name || ad; kirli = false; adYaz();
    const u = (d.warnings || []).map((w, i) => { const k = (d.warning_records || [])[i]; return k && k.code && window.I18N.has(k.code) ? TF(k.code, k.params || {}) : SRV(w); }).filter(Boolean);
    if (u.length) pencere({ baslik: T('ui.projeUyari'), metin: u.join(' '), dugmeler: [{ ad: T('ui.tamam'), ana: true, deger: 1 }] }); else tost(TF('ui.acildi', { ad: proje }));
  } catch (e) { tost(TF('ui.acilamadi', { neden: e.message }), 8000); }
}

/* ---------- kuruluş ---------- */
function baglar() {
  E.addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.id === 'hesapla') hesapla();
    if (b.id === 'oyn') oynat(!W.oyn);
    if (b.id === 'cHesapla') F.cYildizHesapla();
    if (b.id === 'barutKatalogu') barutPenceresi(SEMA).then(bayatYaz);
    if (b.id === 'malzemeKatalogu') malzemePenceresi(SEMA).then(bayatYaz);
    if (b.dataset.is) IS[b.dataset.is]();
    if (b.dataset.an) sonucaGit(b.dataset.an);
    if (b.dataset.p) { W.sec = b.dataset.p; secYaz(); secIsaret(); }
    if (b.dataset.gr && b.getAttribute('aria-expanded') === 'true' && m) { const p = { tane: 'tane', kasa: 'kasa', nozul: 'nozul' }[b.dataset.gr]; if (p) { W.sec = p; secYaz(); secIsaret(); } }
  });
  hapBagla($('#ah'), a => { W.alan = a; cubukYaz(); kesitCiz(); });
  hapBagla($('#alth'), k => { W.seri = k; altYaz(); });
  $('#zaman').addEventListener('input', e => { oynat(false); if (m && m.E) zamanYaz(e.target.value / 1000 * m.E.tb, 'surgu'); });
  let bt; const degisti = () => { clearTimeout(bt); bt = setTimeout(bayatYaz, 60); }, elle = e => { if (e.isTrusted) { kirli = true; adYaz(); } degisti(); }, sol = $('.sol');
  sol.addEventListener('input', elle); sol.addEventListener('change', elle); document.addEventListener('ui:form-degisti', degisti); document.addEventListener('ui:form-yazildi', () => { kirli = true; adYaz(); });
  sol.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('input:not([type=checkbox])')) { e.preventDefault(); e.target.dispatchEvent(new Event('change', { bubbles: true })); hesapla(); } });
  let g0 = 0, y0 = 0; new ResizeObserver(() => { const k = $('#ekes'); if (k.clientWidth === g0 && k.clientHeight === y0) return; g0 = k.clientWidth; y0 = k.clientHeight; kesitCiz(); }).observe($('#ekes'));
  const gecis = O.gecisBagla(E); addEventListener('beforeunload', e => { if (kirli && !gecis()) { e.preventDefault(); e.returnValue = ''; } }); addEventListener('pagehide', () => { bayatYaz(); const bayat = E.classList.contains('bayat'); O.sakla('solid', proje, kirli, belgeKur(proje || ''), { hesapli: !!m, bayat, anlik: bayat ? sonAnlik : null }); });
  addEventListener('hashchange', gorYaz);
  window.I18N.onChange(() => {
    const u = $('.ust'), t = document.createElement('template'); t.innerHTML = ust(); u.replaceWith(t.content.firstElementChild); armaCiz();
    if (m) { const n = m.planNeden; m = modelKur(m.y, m.govde, m.plan); m.planNeden = n; } F.dilDegisti();
    for (const k in GV) { const g = GV[k], q = g.kay || (g.k && g.k.kay); if (q) SAHNE.cikar(q); delete GV[k]; } ['#gCad', '#gAtes', '#gSonuc'].forEach(k => { const e = $(k), y = e.cloneNode(false); e.replaceWith(y); }); hepsi();
  });
}
/* Analiz ekranındaki tarama noktası (analiz/tarama_is.js): değişen alanlar forma
   yazılır, motor hesaplanır. Barut değiştiyse katalog alanlarını formun kendi
   kuralı doldurur; form durulunca (yanma hızı kaydı ayrı istekle gelir) hesap başlar. */
async function noktayiUygula(ad) {
  const d = await import('../analiz/devir.js').then(q => q.uygulamayiAl('solid', ad)).catch(() => null); if (!d) return;
  const barut = d.propellant_type && F.barutKaydi(d.propellant_type), l = Object.entries(d).filter(([k, v]) => !(barut && (v === null || k === 'propellant_type')));
  if (l.length) F.alanlariYaz(Object.assign(F.alanlariOku(), Object.fromEntries(l.map(([k, v]) => [k, v === null ? '' : v]))));
  if (barut) { $('#propellant_type').value = d.propellant_type; F.barutUygula(barut); for (let a = '', i = 0; i < 12; i++) { const b = JSON.stringify(F.govde()); if (a === b) break; a = b; await new Promise(q => setTimeout(q, 350)); } }
  if (Object.keys(d).length) { kirli = true; adYaz(); } hesapla();   /* aramadan açılan kayıtlı proje değişmedi: "düzenlendi" yazılmaz */
}
async function kur() {
  SEMA = JSON.parse($('#formSemasi').textContent);
  iskelet(); armaCiz(); F.formKur($('#form'), SEMA); baglar(); hepsi();
  const ad = new URLSearchParams(location.search).get('project'); if (!await oturumdan(ad) && ad) await projeYukle(ad); await noktayiUygula(ad);
  document.documentElement.dataset.hazir = '1';
  /* CAD katmanının ilk yüklenişi birkaç saniye sürer; form doldurulurken arkada açılsın (boş gövde: plan kurulmaz) */
  setTimeout(() => { if (!m && !calisiyor) fetch('/api/ui/cad-plan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"motor_type":"solid","results":{}}' }).catch(() => {}); }, 1500);
}
kur();
import('../ai/ai.js');   /* yapay zekâ paneli: üst çubuktaki düğme ve sağdan açılan panel */
