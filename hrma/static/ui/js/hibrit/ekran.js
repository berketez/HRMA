/* Hibrit motor çalışma alanı (/yeni/hibrit).
   Girdi: form.js (eski sayfanın alanları ve kuralları); hesap: POST /calculate;
   ekran modeli: veri.js; bölümler: bolumler.js. Ekrandaki her sayı yanıttan
   ya da CAD planından okunur. */
import { $, $$, T, TF, SRV, nf, nfs, pct, esc, say, IK, ustBar, hap, hapBagla, tost, pencere, armaCiz } from '../cekirdek.js';
import { bc } from '../bicim.js';
import { varsayilanSatiri } from '../varsayilan.js';
import * as F from './form.js';
import { modelKur, rampaCss, malzemeAdi, sayi, sonAki } from './veri.js';
import { KesitAlani } from './kesitalani.js';
import { grafik } from '../grafik.js';
import { SAHNE } from '../sahne.js';
import { planDurumu } from '../plan_durumu.js';
import { kunyeIzle } from './kunye.js';
import { bozukKutular, kutuCumlesi, ozetCumlesi } from '../ret_metni.js';
import * as P from '../proje.js';
import * as O from '../oturum.js';
import { HibritCad, HibritAtes, ZamanSurgusu, zamanCubugu } from './cad3b.js';
import { HibritSonuc } from './sonuc.js';
import { kurulumYukle, kurulumOku } from './gecici.js';
import { tazele } from './guverte.js';
import { cadAl } from '../aktarim/cadal.js';
import { gereksinimAdresi, motorGereksinimi } from '../tasarim/devret.js';

const GOR = ['calisma', 'cad', 'ates', 'sonuc'], E = $('#ekran'), W = { gor: 'calisma', alan: 'T', sec: 'tane', alt: 'yanma', altk: {}, i: 0 }, ADRES = '/yeni/hibrit';
let m = null, belge = null, proje = null, kirli = false, sonGovde = null, sonAnlik = null, calisiyor = 0, zs = null;

/* ---------- iskelet ---------- */
const ust = () => ustBar(`<details class="menu"><summary aria-label="${esc(T('ui.projeMenusu'))}"><span class="pr"></span><i class="kd" hidden></i>${IK.asagi}</summary><div class="acilir"><button data-is="kaydet">${esc(T('ui.kaydet'))}</button><button data-is="farkli">${esc(T('ui.farkliKaydet'))}</button><button data-is="ac">${esc(T('ui.projeAc'))}</button><button data-is="yeni">${esc(T('ui.yeni'))}</button><button data-is="cadal">${esc(T('ui.cadAl'))}</button><button data-is="eski">${esc(T('ui.eskiSayfa'))}</button></div></details><nav class="gor" aria-label="${esc(T('ui.gorunumler'))}">${GOR.map(g => `<a href="#${g}" ${g === W.gor ? 'aria-current="page"' : ''}>${esc(T('ui.gor.' + g))}</a>`).join('')}<a href="/yeni/analiz">${esc(T('ui.analizler'))}</a><a href="/yeni/ucus">${esc(T('ui.ucus'))}</a></nav>`);
function iskelet() {
  E.innerHTML = `${ust()}<dl class="kunye" id="kunye"></dl><div class="calis"><nav class="sol" aria-label="${esc(T('ui.girdilerVeAnalizler'))}"><h2 data-i18n="ui.girdiler">${esc(T('ui.girdiler'))}</h2><div id="form"></div><h2 data-i18n="ui.analizler">${esc(T('ui.analizler'))}</h2><div class="nav1" id="anl"></div></nav>
<main class="orta"><div class="bar"><div id="ah5"></div><div class="cubuk" id="cb5"></div><button class="dug ana" id="hesapla"></button></div><div class="sahnek"><div class="sahne" id="s5" role="img"><svg></svg></div><div class="bosluk" id="bosluk"></div><div id="bayat"></div></div>
<div class="parca" id="parca" role="group"></div><div class="zaman" id="zaman"></div><div class="altg"><div id="alth"></div><div id="alth2"></div></div><div class="altc"><div class="oku" id="oku5"></div><div id="g5"></div></div></main>
<aside class="sagp"><section class="uyk ret" id="ret" role="alert" hidden></section><section class="secp" id="secp"></section><section class="ceak" id="ceak"></section><section class="uyk" id="uyk"></section></aside></div><div class="gsec" id="gCad" hidden></div><div class="gsec" id="gAtes" hidden></div><div class="gsec" id="gSonuc" hidden></div><p class="gbayat" id="gbayat"></p>`;
}
function adYaz() { $('.ust .pr').textContent = $('.ust .pr').title = proje || T('ui.adsiz'); const k = $('.ust .kd'); k.hidden = !kirli; k.textContent = T('ui.kaydedilmedi'); document.title = `${proje || T('ui.adsiz')} – HRMA`; }

/* ---------- görünümler: aynı hesap, dört ekran ---------- */
const GV = {};
function gorYaz() {
  const g = GOR.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'calisma'; W.gor = g; $$('.gor a').forEach(a => a.hash === '#' + g ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')); $('#kunye').hidden = $('.calis').hidden = g !== 'calisma'; $('#gCad').hidden = g !== 'cad'; $('#gAtes').hidden = g !== 'ates'; $('#gSonuc').hidden = g !== 'sonuc'; E.dataset.gor = g; $('#gbayat').textContent = T('ui.bayat'); if (g !== 'calisma' && zs) zs.dur();
  const p = m && m.plan ? m : null; if (g === 'cad') (GV.cad = GV.cad || new HibritCad($('#gCad'))).yukle(p); else if (g === 'ates') (GV.ates = GV.ates || new HibritAtes($('#gAtes'))).yukle(p); else if (g === 'sonuc') (GV.sonuc = GV.sonuc || new HibritSonuc($('#gSonuc'))).yukle(m); planDurumu(m); SAHNE.kirlet();
}
const sonucAc = k => { GV.sonuc = GV.sonuc || new HibritSonuc($('#gSonuc')); GV.sonuc.bol = k; if (GV.sonuc.m && GV.sonuc.m === m) GV.sonuc.sec(k); location.hash = 'sonuc'; };

/* ---------- künye şeridi ---------- */
function kunyeYaz() {
  const o = m, l = [['itki', x => bc('kN', x / 1000, 'kN'), o && o.itkiV != null ? TF('ui.vakumlu', { v: bc('kN', o.itkiV / 1000) }) : ''], ['isp', x => nf(x, 1) + ' s', o && o.ispV != null ? TF('ui.vakumlu', { v: nf(o.ispV, 1) }) : o && !o.deniz ? T('ui.tasarimOrtami') : ''], ['impuls', x => nf(x / 1000, 1) + ' kN·s'], ['cstar', x => bc('cstar', x, 'm/s')], ['debi', x => bc('debi', x, 'kg/s')], ['dt', x => 'Ø' + bc('mm', x, 'mm')], o && o.besleme != null ? ['besleme', x => bc('sure', x, 's'), TF('ui.h.toplamKisa', { v: bc('sure', o.yanma, 's') })] : ['yanma', x => bc('sure', x, 's')], ['itici', x => nf(x, 2) + ' kg'], ['sf', x => nf(x, 2)]], ad = { besleme: 'ui.h.d.besleme', impuls: 'ui.h.d.impuls', dt: 'ui.k.bogaz', itici: 'ui.h.itici', sf: 'ui.k.emniyet' };
  $('#kunye').innerHTML = l.map(([k, f, n]) => { const x = o ? o[k] : null; return `<div><dt>${k === 'cstar' ? 'c*' : k === 'sf' && x != null && o.sfHedef != null && x >= o.sfHedef && o.sfToto && !o.sfGecersiz ? esc(TF('ui.h.sfHedefli', { v: nf(o.sfHedef, 2) })) : esc(T(ad[k] || 'ui.k.' + k))}</dt><dd>${x == null ? `<span class="yok">${o ? esc(T('ui.verilmedi')) : '–'}</span>` : esc(f(x)) + (n ? `<small>${esc(n)}</small>` : '') + (k === 'sf' && o.sfHedef != null ? `<span class="huk">${o.sfGecersiz ? IK.uyari + esc(T('ui.sv.sfGecersiz')) + '</span>' : (x < o.sfHedef ? IK.uyari : o.sfToto ? IK.bilgi : IK.tamam) + esc(x >= o.sfHedef && o.sfToto ? T('ui.h.cidarHrma') : TF('ui.hedef', { v: nf(o.sfHedef, 2) })) + '</span>'}` : '')}</dd></div>`; }).join('');
  kunyeIzle($('#kunye'));
}
const uyariOzet = () => { const n = m.UYAR.filter(u => u.s !== 'bilgi').length, b = m.UYAR.length - n; return m.UYAR.length ? TF('ui.uyariSay', { n, b }) : T('ui.uyariYok'); };
function analizYaz() {
  const g = (y, d, b) => { const v = m && sayi(m.m, y); return v == null ? '' : nf(v, d) + b; }, l = [['basarim', m && m.isp != null ? nf(m.isp, 1) + ' s' : ''], ['of', m && m.Z && m.Z.of ? `${bc('of', m.Z.of[0])} → ${bc('of', m.Z.of[m.Z.of.length - 1])}` : ''], ['isil', g('thermal_protection.chamber_liner.thickness', 2, ' mm')], ['cidar', m && m.sf != null ? nf(m.sf, 2) : ''], ['tank', g('oxidizer_tank_pressure_vessel.meop_bar', 1, ' bar')], ['calkanti', g('oxidizer_tank_slosh.slosh.f1_hz', 2, ' Hz')], ['akustik', m && Array.isArray((m.m.acoustic_modes || {}).modes) && m.m.acoustic_modes.modes[0] ? nf(m.m.acoustic_modes.modes[0].frequency_hz) + ' Hz' : ''], ['uyari', m ? uyariOzet() : '']];
  $('#anl').innerHTML = l.map(([k, v]) => `<button data-an="${k}" ${m ? '' : 'disabled'}>${esc(T('ui.hb.' + k))}<em>${esc(v)}</em></button>`).join('');
}

/* ---------- orta: kesit, bölüm şeridi, zaman ---------- */
function s5Ciz() { const bos = $('#bosluk'); bos.hidden = !!(m && m.K); if (!(m && m.K)) bos.innerHTML = `<b>${esc(m ? T('ui.h.planBekleniyor') : calisiyor ? T('ui.hesaplaniyor') : T('ui.henuzHesapYok'))}</b><span>${esc(m || calisiyor ? '' : T('ui.henuzHesapNot'))}</span>`; W.s.boyut(); W.s.an(W.i); W.s.sec(W.sec); parcaYaz(); }
function parcaYaz() {
  const s = W.s, e = $('#parca'); if (!s.X) { e.innerHTML = ''; return; } const X = s.X; e.innerHTML = s.bol.filter(b => b[0] !== 'bogaz').map(([k, a, b]) => { const ad = T('ui.h.p.' + k), x = Math.max(0, X(k === 'irak' ? s.m.K.xT : a)), g = Math.max(8, X(k === 'yak' ? s.m.K.xT : b) - x), mm = k === 'tane' ? bc('mm', b - a, 'mm') : ''; return `<button data-p="${k}" style="left:${x.toFixed(1)}px;width:${g.toFixed(1)}px" title="${esc(ad)}" aria-label="${esc(ad)}">${g > ad.length * 6.9 + 10 ? esc(ad) : ''}${mm && g > ad.length * 6.9 + 100 ? ` <span class="m">${mm}</span>` : ''}</button>`; }).join('') + `<button data-p="bogaz" class="bgz" style="left:${(X(s.m.K.xT) - 11).toFixed(1)}px" aria-label="${esc(T('ui.p.bogaz'))}" title="${esc(T('ui.p.bogaz'))}"><svg viewBox="0 0 12 14" width="12" height="14" aria-hidden="true"><path d="M1 0H11L6.8 7 11 14H1L5.2 7Z" fill="currentColor"/></svg></button>`; secIsaret();
}
function zamanKur() { const e = $('#zaman'); if (zs) zs.dur(); zs = null; const Z = m && m.Z; if (!Z) { e.innerHTML = m ? `<span class="kul">${esc(T('ui.h.b.zamanYok'))}</span>` : ''; return; } e.innerHTML = `<span class="zad">${esc(T('ui.h.yanmaAni'))}</span>${zamanCubugu('zamanS', T('ui.h.yanmaAni'))}<dl class="zdl"></dl>`; zs = new ZamanSurgusu(e, Z, an); }
/* seçili ân: kesit, okuma satırı ve grafik imleci birlikte yürür */
function an(i) { W.i = i; const Z = m.Z, v = (k, d, b) => Z[k] && say(Z[k][i]) ? nf(Z[k][i], d) + b : null; $('.zdl').innerHTML = [['ui.itki', v('F', 0, ' N')], ['ui.h.pcKisa', v('pc', 1, ' bar')], ['O/F', v('of', 2, '')], ['ui.h.port', v('port', 2, ' mm')], ...(W.s.tank ? [] : [['ui.h.tank', v('pt', 1, ' bar')], ['ui.h.sivi', v('sivi', 2, ' kg')]])].filter(a => a[1]).map(([a, b]) => `<div><dt>${esc(a === 'O/F' ? a : T(a))}</dt><dd>${esc(b)}</dd></div>`).join(''); W.s.an(i); const g = $('#g5'); if (W.alt === 'yanma' && g._izle) g._izle(i); }

/* ---------- seçili bölüm ---------- */
function bolumler() {
  const o = m, y = o.m, n = (v, d, b = '') => v == null ? null : nf(v, d) + b, s = k => sayi(y, k), ml = p => malzemeAdi(o, p), K = o.K, l = 'thermal_protection.chamber_liner.', astar = [['ui.h.d.astarMlz', K ? ml('chamber_liner_pre') : null], ['ui.h.d.astarKal', bc('mm', s(l + 'thickness'), 'mm')], ['ui.h.d.gerileme', n(s(l + 'total_recession_mm'), 2, ' mm')]];
  return {
    kapak: [T('ui.h.p.kapakB'), [['ui.h.d.kapak', bc('mm', K && K.FL ? K.FL : null, 'mm')], ['ui.d.malzeme', ml('forward_closure')], ['ui.h.d.delik', y.injector_design && K && K.parcalar.some(p => p.name === 'injector_plate' && p.geometry.holes && p.geometry.holes.length) ? `${nf(s('injector_design.number_of_orifices'))} × Ø${nf(s('injector_design.orifice_diameter_mm'), 2)} mm` : null], ['ui.h.d.enjDp', n(s('injector_design.injection_pressure_drop_bar'), 1, ' bar')], ['ui.h.d.hiz', n(s('injector_design.injection_velocity_m_s'), 1, ' m/s')], ['ui.d.oksDebi', bc('debi', o.oks, 'kg/s')]], 'enjektor'],
    on: [T('ui.h.p.on'), [['ui.d.boy', bc('mm', s('pre_chamber_length') == null ? null : s('pre_chamber_length') * 1000, 'mm')], ['ui.d.icCap', bc('mm', o.dc, 'mm')], ...astar], 'isil'],
    tane: [T('ui.h.p.tane'), [['ui.h.d.yakit', K && ml('fuel_grain') ? ml('fuel_grain').split(' (')[0] : null], ['ui.d.boy', bc('mm', o.lg, 'mm')], [(o.m.grain_design || {}).grain_type === 'port_layout' ? 'ui.h.d.portBasHid' : 'ui.h.d.portBas', bc('mm', o.p0, 'mm')], [(o.m.grain_design || {}).grain_type === 'port_layout' ? 'ui.h.d.portSonHid' : 'ui.h.d.portSon', bc('mm', o.Z && o.Z.port ? o.Z.port[o.Z.port.length - 1] : o.p1, 'mm')], ['ui.h.d.blokDis', bc('mm', s('grain_design.grain_outer_diameter_mm'), 'mm')], ['ui.h.d.goxBas', n(s('g_ox_initial'), 0, '\u00a0kg/m²s')], ['ui.h.d.goxSonTank', n(sonAki(o.m, o.Z)[1], 0, '\u00a0kg/m²s')], ['ui.h.d.goxSon', n(sonAki(o.m, o.Z)[0], 0, '\u00a0kg/m²s')], ['ui.h.d.rBas', n(s('regression_rate') == null ? null : s('regression_rate') * 1000, 2, ' mm/s')], ['ui.h.d.yakYuklu', n(s('fuel_mass_loaded'), 2, ' kg')]], 'tane'],
    arka: [T('ui.h.p.arka'), [['ui.d.boy', bc('mm', s('post_chamber_length') == null ? null : s('post_chamber_length') * 1000, 'mm')], ['ui.d.icCap', bc('mm', o.dc, 'mm')], ['ui.h.d.alevT', n(o.tc, 0, ' K')], ['ui.h.d.lstarGer', n(s('l_star_achieved'), 2, ' m')], ...astar], 'isil'],
    yak: [T('ui.p.yak'), [['ui.d.boy', K ? bc('mm', K.xT - K.xg, 'mm') : null], ['ui.h.d.yakinsak', bc('aci', s('nozzle_angles.convergent_half_angle_deg'), '°')], ['ui.d.daralma', n(s('nozzle_contour.convergent.contraction_ratio'), 2)], ['ui.d.malzeme', ml('nozzle_housing')]], 'nozul'],
    bogaz: [T('ui.p.bogaz'), [['ui.d.cap', n(o.dt, 2, ' mm')], ['ui.d.cstar', n(o.cstar, 1, ' m/s')], ['ui.h.d.bogazT', n(s('nozzle_material_analysis.throat_thermal.throat_wall_temperature_K'), 0, ' K')], ['ui.h.d.izinT', n(s('nozzle_material_analysis.throat_thermal.allowable_temperature_K'), 0, ' K')], ['ui.h.d.bogazAki', n(s('nozzle_material_analysis.throat_thermal.throat_heat_flux_MW_m2'), 2, ' MW/m²')], ['ui.h.d.bogazSon', n(s('nozzle_material_analysis.erosion.throat_diameter_final_mm'), 2, ' mm')]], 'bogaz'],
    irak: [T('ui.p.irak'), [['ui.d.boy', K ? bc('mm', K.L - K.xT, 'mm') : null], ['ui.d.cikisCap', n(o.de, 2, ' mm')], ['ui.d.genisleme', n(o.eps, 2)], ['ui.h.d.iraksak', bc('aci', s('nozzle_angles.divergent_half_angle_deg'), '°')], ['ui.d.cikisMach', n(s('nozzle_flow_quasi1d.exit.mach'), 2)], ['ui.d.cikisT', n(s('nozzle_flow_quasi1d.exit.temperature_K'), 0, ' K')], ['ui.d.cikisP', n(s('nozzle_flow_quasi1d.exit.pressure_Pa') == null ? null : s('nozzle_flow_quasi1d.exit.pressure_Pa') / 1e5, 3, ' bar')]], 'nozul']
  };
}
function secIsaret() { $$('#parca button').forEach(x => x.classList.toggle('a', x.dataset.p === W.sec)); }
function secYaz() { const e = $('#secp'); e.hidden = !m; if (!m) return; const [b, r, k] = bolumler()[W.sec], l = r.filter(a => a[1] != null && a[1] !== ''); e.innerHTML = `<h2>${esc(T('ui.seciliBolum'))}</h2><h3>${esc(b)}</h3><dl class="dl">${l.map(a => `<div><dt>${esc(T(a[0]))}</dt><dd>${esc(a[1])}</dd></div>`).join('')}</dl>${l.length ? '' : `<p class="acikla">${esc(T('ui.d.yok'))}</p>`}<button class="ayr" data-an="${k}">${esc(TF('ui.h.ayrinti', { ad: T('ui.hb.' + k) }))}</button>`; secIsaret(); }
const secim = k => { if (!m || !W.s.X || !k) return; W.sec = k; secYaz(); W.s.sec(k); };

/* ---------- renk alanı, alt grafik ---------- */
function alanSec(a) { W.alan = a; const A = m && m.ALAN[a]; W.s.renk(A || null); $$('#ah5 button').forEach(b => b.setAttribute('aria-pressed', b.dataset.k === a)); $('#cb5').innerHTML = A ? `<b>${nf(A.min, A.d)}</b><i style="background:${rampaCss(A)}"></i><span><b>${nf(A.max, A.d)}</b> ${esc(A.birim || 'Mach')}</span>` : ''; if (W.alt === 'nozul') altYaz(); }
const ALT = {
  yanma: () => { const Z = m.Z; if (!Z) return {}; const g = (k, ad, yl, renk, d, b) => Z[k] ? { [k]: { ad, x: Z.t, y: Z[k], xl: T('ui.h.sure'), yl, renk, sec: W.i, onSec: i => { zs.dur(); zs.sec(i); }, oku: i => `${nf(Z.t[i], 2)} <span>s</span>  ${nf(Z[k][i], d)} <span>${b}</span>` } } : {}; return { ...g('F', T('ui.itki'), T('ui.s.itkiN'), '#ffa63d', 0, 'N'), ...g('pc', T('ui.odaBasinci'), T('ui.s.pc'), '#eef3f5', 1, 'bar'), ...g('of', 'O/F', T('ui.s.of'), '#ffa63d', 2, ''), ...g('pt', T('ui.h.tankPKisa'), T('ui.h.tankP'), '#4fdcf0', 1, 'bar'), ...g('sivi', T('ui.h.sivi'), T('ui.h.siviKg'), '#4fdcf0', 2, 'kg'), ...g('port', T('ui.h.port'), T('ui.h.portMm'), '#d2a05a', 1, 'mm') }; },
  nozul: () => { const A = m.ALAN[W.alan]; return A ? { [W.alan]: { ad: A.ad, x: m.ist.x, y: A.y, xl: T('ui.eksenelKonum'), yl: A.tam + (A.birim ? ` (${A.birim})` : ''), renk: W.alan === 'M' ? '#eef3f5' : '#ffa63d', ref: [{ x: m.K.xT, ad: T('ui.p.bogaz') }], sec: 0, oku: i => `<span>x</span> ${nf(m.ist.x[i], 1)} <span>mm</span>  ${nf(A.y[i], A.d)} <span>${A.birim}</span>` } } : {}; },
  irtifa: () => { const a = m.irtifa, x = a.map(q => q.altitude / 1000), g = (k, ad, yl, f, d, b) => { const y = a.map(q => say(q[k]) ? q[k] / f : null); return y.filter(v => v != null).length > 1 ? { [k]: { ad, x, y, xl: T('ui.s.irtifa'), yl, renk: '#ffa63d', sec: 0, oku: i => `${nf(x[i], 1)} <span>km</span>  ${nf(y[i], d)} <span>${b}</span>` } } : {}; }; return { ...g('isp', 'Isp', T('ui.s.isp'), 1, 1, 's'), ...g('thrust', T('ui.itki'), T('ui.s.itki'), 1000, 2, 'kN') }; }
};
function altYaz(k) {
  const e = $('#g5'), h = $('#alth2'); $('#oku5').innerHTML = ''; h.innerHTML = ''; if (e._ro) { e._ro.disconnect(); e._ro = null; } e._izle = null; const s = m ? ALT[W.alt]() : {}, l = Object.keys(s); if (!l.length) { e.className = 'gbos'; e.style.height = '222px'; e.textContent = m ? T('ui.seriYok') : ''; return; }
  k = s[k] ? k : s[W.altk[W.alt]] ? W.altk[W.alt] : l[0]; W.altk[W.alt] = k; if (l.length > 1) { h.innerHTML = hap(Object.fromEntries(l.map(a => [a, s[a].ad])), k, T('ui.altGrafik')); hapBagla(h.firstChild, altYaz); } grafik(e, Object.assign({ h: 222, okuEl: $('#oku5'), pad: { t: 22, b: 40, l: 62, r: 26 } }, s[k]));
}

/* ---------- sağ panel ---------- */
function sagYaz() {
  const c = $('#ceak'), u = $('#uyk'); c.hidden = u.hidden = !m; if (!m) return; const hs = { c_star: 0, isp_vacuum: 1, chamber_temperature: 0, chamber_molecular_weight: 2, chamber_gamma: 3, exit_pressure: 3, thrust_coefficient_at_pe: 3 }, ad = k => window.I18N.has('ui.h.ck.' + k) ? T('ui.h.ck.' + k) : k.replace(/_/g, ' ');
  c.innerHTML = `<h2>${esc(T('ui.h.ceaBas'))}</h2>` + (m.cea.length ? `<table><thead><tr><th></th><th>CEA</th><th>HRMA</th><th>${esc(T('ui.fark'))}</th></tr></thead><tbody>${m.cea.map(r => `<tr><td>${esc(ad(r.quantity))}</td><td>${nf(r.cea, hs[r.quantity] == null ? 2 : hs[r.quantity])}</td><td>${nf(r.hrma, hs[r.quantity] == null ? 2 : hs[r.quantity])}</td><td>${pct(r.delta_pct, 2)}</td></tr>`).join('')}</tbody></table>` : `<p class="acikla">${esc(T('ui.ceaYok'))}</p>`);
  u.replaceChildren(); const h = document.createElement('h2'); h.textContent = uyariOzet(); u.append(h);
  m.UYAR.forEach(q => { const d = document.createElement('details'), s = document.createElement('summary'), a = document.createElement('span'), g = document.createElement('span'); d.dataset.s = q.s; if (q.kod) d.dataset.kod = q.kod; s.innerHTML = q.s === 'bilgi' ? IK.bilgi : IK.uyari; g.className = 'gizli'; g.textContent = (q.s === 'bilgi' ? T('ui.bilgi') : T('ui.uyari')) + ': '; a.append(g, q.b); s.append(a); d.append(s); if (q.g) { const p = document.createElement('p'); p.textContent = q.g; d.append(p); } else d.classList.add('tek'); u.append(d); });
  const vd = varsayilanSatiri(m.varsayilan, F); if (vd) u.append(vd);
  const r = document.createElement('button'); r.type = 'button'; r.className = 'dug'; r.dataset.is = 'ara'; r.textContent = T('ui.baskaMotor'); r.title = T('ui.baskaMotorNot'); u.append(r);
}
function hepsi() {
  kunyeYaz(); analizYaz(); if (m && !m.ALAN[W.alan]) W.alan = Object.keys(m.ALAN)[0] || 'T'; $('#ah5').innerHTML = m && Object.keys(m.ALAN).length ? hap(Object.fromEntries(Object.entries(m.ALAN).map(([k, a]) => [k, a.ad])), W.alan, T('ui.alanSec')) : ''; $('#alth').innerHTML = hap({ yanma: T('ui.h.yanma'), nozul: T('ui.g.nozul'), irtifa: T('ui.irtifa') }, W.alt, T('ui.altGrafik')); $('#s5').setAttribute('aria-label', T('ui.h.kesitAd')); $('#parca').setAttribute('aria-label', T('ui.motorBolumu'));
  W.s.model(m); s5Ciz(); zamanKur(); secYaz(); sagYaz(); alanSec(W.alan); altYaz(); dugmeYaz(); bayatYaz(); adYaz(); gorYaz();
}
function dugmeYaz() { const b = $('#hesapla'); b.textContent = calisiyor ? T('ui.hesaplaniyor') : T('ui.hesapla'); b.disabled = !!calisiyor; }

/* ---------- bayat sonuç: gönderilecek gövde son hesabınkinden farklıysa ---------- */
const GOVDE_ALAN = { port_layout: 'grain_shape', atmospheric_pressure: 'single_pressure', vehicle_mass_dry: 'final_mass', airframe_mass_kg: 'airframe_mass', payload_mass_kg: 'payload_mass', vehicle_reference_area_m2: 'reference_area', design_ambient_altitude_m: 'single_altitude', pressure_drop: 'pressure_drop_percent', n_holes: 'n_holes_override' }, GOVDE_EK = ['design_config_fields', 'design_config_opened', 'design_config_source', 'pressure_drop_source'];
function bayatYaz() {
  $$('.al.dg').forEach(e => e.classList.remove('dg')); const k = $('#bayat'); if (!sonGovde) { k.innerHTML = ''; E.classList.remove('bayat'); return; }
  const y = JSON.parse(JSON.stringify(F.govde())), e = sonGovde; let d = [...new Set([...Object.keys(e), ...Object.keys(y)])].filter(a => JSON.stringify(e[a]) !== JSON.stringify(y[a])); E.classList.toggle('bayat', d.length > 0); if (!d.length) { k.innerHTML = ''; return; }
  const g = d.filter(a => !GOVDE_EK.includes(a)); if (g.length) d = g; if (d.length > 1) d = d.filter(a => a !== 'total_impulse' || !d.includes('thrust') && !d.includes('burn_time')); const al = a => GOVDE_ALAN[a] || a;
  d.forEach(a => { const q = document.getElementById(al(a)); if (q && q.closest('.al')) q.closest('.al').classList.add('dg'); }); const yaz = (a, v) => v === undefined || v === null ? T('ui.bos') : say(v) ? nfs(v) + (F.alanBirimi(al(a)) && !GOVDE_ALAN[a] ? ' ' + F.alanBirimi(al(a)) : '') : v, cum = a => (typeof (e[a] == null ? y[a] : e[a]) === 'number') && !['vehicle_reference_area_m2', 'pressure_drop'].includes(a) ? TF('ui.bayatYerine', { ad: F.alanAdi(al(a)), eski: yaz(a, e[a]), yeni: yaz(a, y[a]) }) : TF('ui.bayatDegisti', { ad: window.I18N.has('ui.h.g.' + a) && !document.getElementById(al(a)) ? T('ui.h.g.' + a) : F.alanAdi(al(a)) });
  const w = document.createElement('div'); w.className = 'bayatlik'; w.setAttribute('role', 'status'); w.innerHTML = IK.uyari; const s = document.createElement('span'), b = document.createElement('b'); b.textContent = T('ui.bayat'); s.append(b, ' ' + d.slice(0, 2).map(cum).join('; ') + (d.length > 2 ? '; ' + TF('ui.bayatDaha', { n: d.length - 2 }) : '') + '.'); const q = document.createElement('button'); q.textContent = T('ui.geriAl'); q.onclick = () => F.anligaDon(sonAnlik); w.append(s, q); k.replaceChildren(w);
}

/* ---------- hesap ---------- */
function retYaz(metinler, alanlar = []) { const k = $('#ret'); k.hidden = !metinler; if (!metinler) { F.hataTemizle(); k.replaceChildren(); return; } const h = document.createElement('h2'); h.textContent = T('ui.ret'); k.replaceChildren(h, ...metinler.map(x => { const p = document.createElement('p'); p.textContent = x; return p; }));
  alanlar.forEach(([id, n]) => { if (!F.hataYaz(id, n)) return; const b = document.createElement('button'); b.type = 'button'; b.className = 'retalan'; b.textContent = F.alanAdi(id); b.onclick = () => F.alanaGit(id); k.append(b); }); const ilk = alanlar.find(a => document.getElementById(a[0]) && document.getElementById(a[0]).closest('.al')); if (ilk) F.alanaGit(ilk[0]); else k.scrollIntoView({ block: 'nearest' }); }
/* port düzeni reddi: sunucunun adlı nedeni sözlükteyse cümle arayüz dilinde kurulur (sınır ve ölçü yanıttan) */
const RET_ALAN = { star_not_reentrant: 'grain_valley_ratio', star_fillet_too_large: 'grain_fillet_radius_mm', star_fillet_not_converged: 'grain_fillet_radius_mm', outline_not_simple: 'grain_fillet_radius_mm', web_breaks_through_early: 'residual_web_thickness', web_exceeded: 'residual_web_thickness', residual_web_required: 'residual_web_thickness' };
function portRet(g) {
  const f = (g && Array.isArray(g.invalid_fields) ? g.invalid_fields : []).find(q => q && typeof q === 'object' && window.I18N.has('ui.h.pr.' + q.reason)); if (!f) return null; const b = f.band || [], a = 'ui.ha.' + (GOVDE_ALAN[f.field] || f.field);
  return TF('ui.h.pr.' + f.reason, { ad: window.I18N.has(a) ? T(a) : String(f.field), a: nf(b[0]), b: nf(b[1], b[1] < 1 ? 2 : 0), g: nf(f.required_min, 1), v: nf(f.submitted, 1) });
}
/* sunucu reddi: metin eski sayfanın çözücüsünden (sunucuRetHatasi); alanlar gövdenin adlı alanlarından */
function sunucuRet(durum, tur, ham) { let g = null; try { g = JSON.parse(ham); } catch (e) { g = null; } const a = new Set(); if (g && typeof g === 'object') { if (typeof g.field === 'string') a.add(g.field); ['invalid_fields', 'missing_fields'].forEach(k => (Array.isArray(g[k]) ? g[k] : []).forEach(f => a.add(String(f && typeof f === 'object' ? RET_ALAN[f.reason] || f.field : f)))); } retYaz([portRet(g) || window.HibritKural.ret(durum, tur, ham).message], [...a].map(x => [GOVDE_ALAN[x] || x, ''])); }
async function planGetir(y) {
  let plan = null, neden = ''; try { const c = await fetch('/api/ui/cad-plan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ motor_type: 'hybrid', results: y.motor }) }), d = await c.json(); if (c.ok && d.status === 'ok') plan = d; else neden = SRV(d.message || d.status || 'HTTP ' + c.status); } catch (e) { neden = e.message; }
  if (!m || m.y !== y) return; if (!plan) { m.planNeden = neden; planDurumu(m); $('#bosluk').innerHTML = `<span>${esc(TF('ui.cadYok', { neden }))}</span>`; tost(TF('ui.cadYok', { neden }), 8000); return; } const i = W.i; m = modelKur(y, m.govde, plan); hepsi(); if (zs && i) zs.sec(i);
}
function sonucuKoy(y, govde, istek) { sonGovde = govde; W.i = 0; m = modelKur(y, sonGovde, null); window.currentResults = y; window.currentRequest = istek; if (window.FlightHandoff) window.FlightHandoff.publish(y, { motor_type: 'hybrid' }); window.displayCalculationResults(y); tazele(y); planGetir(y); }
async function hesapla() {
  if (calisiyor) return; const t = $('.tost'); if (t) t.hidden = true; retYaz(null);
  /* oksitleyicinin yoğunluğu ve viskozitesi forma hâlâ geliyorsa beklenir: eski sayıyla giden hesap biter bitmez "eski girdiye ait" oluyordu */
  const p = window.HibritKural.suren(); if (p) { calisiyor = 1; dugmeYaz(); await Promise.race([p, new Promise(b => setTimeout(b, 15000))]); calisiyor = 0; dugmeYaz(); }
  const bozuk = bozukKutular(), g = F.govde(), h = F.denetle(g); if (bozuk.length || h.length) { const id = [...new Set([...bozuk, ...$$('.hd-alan-hatali')].map(e => e.id).concat(eksikAlanlar(g).map(a => a[0])))].filter(i => document.getElementById(i)), c = id.map(i => kutuCumlesi(document.getElementById(i), F.alanAdi(i), F.alanBirimi(i))); /* her alanın cümlesi kurulabildiyse formun uzun iletisi yerine o yazılır */ if (id.length && c.every(Boolean)) retYaz([ozetCumlesi(c)], id.map((i, j) => [i, c[j]])); else retYaz(h, id.map(i => [i, ''])); return; }
  calisiyor = 1; dugmeYaz(); if (!m) s5Ciz(); const govde = JSON.stringify(g), an_ = F.anlik();
  try {
    let r, ham = ''; try { r = await fetch('/calculate', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: govde }); ham = await r.text(); } catch (e) { retYaz([TF('ui.baglantiYok', { neden: e.message })]); return; }
    let y = null; try { y = JSON.parse(ham); } catch (e) { y = null; } if (!r.ok || !y || typeof y !== 'object' || y.error || !y.motor) { sunucuRet(r.ok ? 400 : r.status, r.headers.get('content-type'), ham); return; }
    sonAnlik = an_; sonucuKoy(y, JSON.parse(govde), g); import('../analiz/devir.js').then(d => d.devret('hybrid', proje, JSON.parse(govde), y)).catch(() => {});
  } catch (e) { console.error('HRMA ui: result', e); retYaz([String(e.message || e)]); } finally { calisiyor = 0; hepsi(); }
}
/* boş bırakılan zorunlu alanlar (validateFormData'nın denetlediği gövde alanları) */
const eksikAlanlar = g => [['atmospheric_pressure', 'single_pressure'], ['chamber_pressure', 'chamber_pressure'], ['thrust', document.getElementById('total_impulse_design').classList.contains('active') ? 'thrust_impulse' : 'thrust'], ['burn_time', document.getElementById('total_impulse_design').classList.contains('active') ? 'burn_time_impulse' : 'burn_time'], ['tank_pressure', 'tank_pressure']].filter(([k]) => (k !== 'tank_pressure' || g.tank_pressure_source === 'user') && (g[k] === undefined || g[k] === null)).map(a => [a[1], '']);

/* ---------- proje ---------- */
/* Belgenin bu ekranda karşılığı olmayan parçaları (6-DOF, zaman çözümlü kurulum, güverte) aynen geri yazılır */
function belgeKur(ad) { const g = (belge && belge.inputs) || {}, H = window.HibritProje, inputs = Object.assign({}, g, { fields: Object.assign({}, g.fields || {}, H.alanlar()), ui_state: Object.assign({}, g.ui_state || {}, H.sekmeler() || {}) }), tk = kurulumOku(), p = { format: 'hrma-project', format_version: 1, motor_type: 'hybrid', name: ad, inputs }, a = document.getElementById('motor_description').value; /* belge geneli tarama ekranın kendi denetimlerini de toplar (zaman sürgüsü, ad kutusu): yalnız formun alanları yazılır */ const SOL = document.querySelector('.sol'); if (tk) { const dn = inputs.dynamic || {}, uc = dn.flight || {}; inputs.dynamic = Object.assign({}, dn, { flight: Object.assign({ format: 1 }, uc, { transient: tk }) }); } for (const k of Object.keys(inputs.fields)) if (!(g.fields && k in g.fields)) { const e = document.getElementById(k); if (e && !SOL.contains(e)) delete inputs.fields[k]; } const kk = H.kokenler(inputs.fields), dk = Object.assign({}, inputs.dynamic || {}); delete dk.field_sources; if (kk) dk.field_sources = kk; if (Object.keys(dk).length) inputs.dynamic = dk; if (a.trim()) p.description = a; else if (belge && belge.description) p.description = belge.description; if (m && !E.classList.contains('bayat')) { window.HRMA_VERSION = document.documentElement.dataset.surum; const o = H.ozet(); if (o) p.results_summary = o; } return p; }
async function kaydetAd(ad, uzerine) {
  const b = belgeKur(ad); try { await P.kaydet(ad, b, uzerine); belge = b; proje = ad; kirli = false; adYaz(); if (m && !E.classList.contains('bayat')) import('../analiz/devir.js').then(d => d.devret('hybrid', ad, F.govde(), m.y)).catch(() => {}); /* analizler kayıtlı adı görsün */ history.replaceState(null, '', ADRES + '?project=' + encodeURIComponent(ad) + location.hash); tost(TF('ui.kaydedildi', { ad })); }
  catch (e) { if (e.status === 409 && !uzerine) { if (await pencere({ baslik: T('ui.farkliKaydet').replace('…', ''), metin: TF('ui.uzerineYaz', { ad }), dugmeler: [{ ad: T('ui.vazgec'), deger: null }, { ad: T('ui.uzerineYazDugme'), ana: true, deger: 1 }] })) return kaydetAd(ad, true); return; } tost(TF('ui.kaydedilemedi', { neden: e.message }), 8000); }
}
const birakilsinMi = async () => !kirli || !!await pencere({ baslik: T('ui.degisiklikVar'), dugmeler: [{ ad: T('ui.vazgec'), deger: null }, { ad: T('ui.degisiklikAt'), ana: true, deger: 1 }] }), git = u => { kirli = false; location.href = u; }, adresi = (t, ad) => (t === 'hybrid' ? ADRES : P.YOL[t]) + '?project=' + encodeURIComponent(ad);
const IS = {
  kaydet: () => proje ? kaydetAd(proje, true) : IS.farkli(), farkli: async () => { const a = await P.adSor(proje || ''); if (a) kaydetAd(a, a === proje); },
  ara: async () => { const g = motorGereksinimi(m.y, { safety_factor: +$('#safety_factor').value || undefined }); if (await birakilsinMi()) git(gereksinimAdresi(g)); },
  ac: async () => { const p = await P.projeAcPenceresi(); if (p && await birakilsinMi()) git(adresi(p.motor_type, p.name)); }, yeni: async () => { if (await birakilsinMi()) git('/yeni'); }, cadal: () => cadAl('hibrit'), eski: async () => { if (await birakilsinMi()) git('/hybrid' + (proje ? '?project=' + encodeURIComponent(proje) : '')); }
};
function belgeyiYaz(b) { belge = b; const g = b.inputs || {}; kurulumYukle(((g.dynamic || {}).flight || {}).transient); document.getElementById('motor_description').value = String(b.description || ''); window.HibritProje.yukle(Object.assign({}, g, { ui_state: Object.assign({}, g.ui_state || {}, { analysis_tab: null }) })); F.sekilGorun(); F.kipYaz(); F.ozetYaz(); }
/* Analizler'den ya da Uçuş'tan dönüş: form ve son hesap bırakıldığı gibi */
async function oturumdan(ad) { const o = await O.al('hybrid', ad); if (!o) return false; belgeyiYaz(o.belge); ((o.ek || {}).oto || []).forEach(i => { const q = document.getElementById(i); if (q) q.dataset.oto = '1'; }); /* HRMA'nın doldurduğu alan girdi sayılmaz */ proje = o.proje || null; kirli = o.kirli; adYaz(); if (o.son) { sonAnlik = (o.ek || {}).anlik || F.anlik(); sonucuKoy(o.son.sonuc, o.son.govde, o.son.govde); hepsi(); } return true; }
async function projeYukle(ad) {
  try { const d = await P.yukle(ad), b = d.project || {}; if (b.motor_type && b.motor_type !== 'hybrid' && P.YOL[b.motor_type]) { git(adresi(b.motor_type, ad)); return; } belgeyiYaz(b); proje = b.name || ad; kirli = false; adYaz();
    const u = (d.warnings || []).map((w, i) => { const k = (d.warning_records || [])[i]; return k && k.code && window.I18N.has(k.code) ? String(T(k.code)).replace(/\{(\w+)\}/g, (t, n) => k.params && n in k.params ? String(k.params[n]) : t) : SRV(w); }).filter(Boolean); if (u.length) pencere({ baslik: T('ui.projeUyari'), metin: u.join(' '), dugmeler: [{ ad: T('ui.tamam'), ana: true, deger: 1 }] }); else tost(TF('ui.acildi', { ad: proje })); }
  catch (e) { tost(TF('ui.acilamadi', { neden: e.message }), 8000); }
}

/* ---------- kuruluş ---------- */
export function kur() {
  iskelet(); armaCiz(); F.formKur($('#form')); W.s = new KesitAlani($('#s5'), { onSec: secim }); hepsi();
  E.addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; if (b.id === 'hesapla') hesapla(); if (b.dataset.is) IS[b.dataset.is](); if (b.dataset.p && b.closest('#parca')) secim(b.dataset.p); if (b.dataset.an) sonucAc(b.dataset.an); if (b.dataset.gr && b.getAttribute('aria-expanded') === 'true') secim({ enjektor: 'kapak', tane: 'tane', nozul: 'irak' }[b.dataset.gr]); });
  hapBagla($('#ah5'), alanSec); hapBagla($('#alth'), k => { W.alt = k; altYaz(); });
  let bt; const degisti = () => { clearTimeout(bt); bt = setTimeout(bayatYaz, 60); }, sol = $('.sol'); ['input', 'change'].forEach(t => sol.addEventListener(t, e => { if (e.isTrusted) { kirli = true; adYaz(); } degisti(); })); document.addEventListener('ui:form-degisti', degisti); document.addEventListener('ui:form-yazildi', () => { kirli = true; adYaz(); }); sol.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('input')) { e.preventDefault(); hesapla(); } }); document.addEventListener('hibrit:ileti', e => { if (e.detail.tur !== 'success') tost(e.detail.metin, e.detail.tur === 'info' ? 2200 : 6000); });
  const k = $('#s5'); let w0 = 0, h0 = 0; new ResizeObserver(() => { if (k.clientWidth === w0 && k.clientHeight === h0) return; w0 = k.clientWidth; h0 = k.clientHeight; s5Ciz(); }).observe(k); const gecis = O.gecisBagla(E); addEventListener('beforeunload', e => { if (kirli && !gecis()) { e.preventDefault(); e.returnValue = ''; } }); addEventListener('pagehide', () => { bayatYaz(); const bayat = E.classList.contains('bayat'); O.sakla('hybrid', proje, kirli, belgeKur(proje || ''), { oto: $$('.sol [data-oto="1"]').map(q => q.id), hesapli: !!m, bayat, anlik: bayat ? sonAnlik : null }); });
  const dil = () => { const u = $('.ust'), t = document.createElement('template'); t.innerHTML = ust(); u.replaceWith(t.content.firstElementChild); armaCiz(); if (m) m = modelKur(m.y, m.govde, m.plan); F.dilDegisti(); for (const a in GV) { const g = GV[a], q = g.kay || (g.k && g.k.kay); if (g.zs) g.zs.dur(); if (g.birak) g.birak(); if (q) SAHNE.cikar(q); delete GV[a]; } ['#gCad', '#gAtes', '#gSonuc'].forEach(a => { const e = $(a), y = e.cloneNode(false); e.replaceWith(y); }); hepsi(); }; window.I18N.onChange(() => setTimeout(dil, 0)); addEventListener('hashchange', gorYaz);
  /* eski sayfanın olay bağları DOMContentLoaded'da kurulur; proje onlardan sonra yüklenir */
  const basla = async () => { F.dilDegisti(); const ad = new URLSearchParams(location.search).get('project'); if (!await oturumdan(ad) && ad) await projeYukle(ad); { const d = await import('../analiz/devir.js').then(q => q.uygulamayiAl('hybrid', ad)).catch(() => null); if (d) { Object.entries(d).forEach(([k, v]) => { const e = document.getElementById(k); if (!e) return; e.value = v === null ? '' : v; ['input', 'change'].forEach(t => e.dispatchEvent(new Event(t, { bubbles: true }))); }); if (Object.keys(d).length) { kirli = true; adYaz(); } hesapla(); } } document.documentElement.dataset.hazir = '1'; }; if (document.readyState === 'complete') basla(); else document.addEventListener('DOMContentLoaded', () => setTimeout(basla, 0));
  setTimeout(() => { if (!m && !calisiyor) fetch('/api/ui/cad-plan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"motor_type":"hybrid","results":{}}' }).catch(() => {}); }, 1500);
}
