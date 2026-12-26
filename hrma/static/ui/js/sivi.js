/* Sıvı motor çalışma alanı (/yeni/sivi).
   Girdi: sivi_form.js; hesap: POST /calculate_liquid; ekran modeli: sivi_veri.js.
   Ekrandaki her sayı yanıttan ya da CAD planından okunur. */
import { $, $$, T, TF, SRV, nf, nfs, pct, esc, say, IK, ustBar, hap, hapBagla, tost, pencere, armaCiz } from './cekirdek.js';
import { bc } from './bicim.js';
import { varsayilanSatiri } from './varsayilan.js';
import * as F from './sivi_form.js';
import { modelKur, motorKaydi, rampaCss, uyariMetni, sfHukmu, cidarBandi } from './sivi_veri.js';
import { KesitSahne } from './kesit.js';
import { grafik } from './grafik.js';
import { seriGrafikleri, istGrafigi } from './cizim.js';
import { SiviSonuc, BOLUMLER as EKBOL } from './kati/sivi_bolumler.js';
import { omurSonucu } from './kati/astar_omru.js';
import { SAHNE } from './sahne.js';
import { planDurumu } from './plan_durumu.js';
import { alanCumlesi, bozukKutular, kodsuz, ozetCumlesi } from './ret_metni.js';
import * as P from './proje.js';
import { Cad } from './cad.js';
import { Ates } from './ates.js';
import * as O from './oturum.js';
import { gereksinimAdresi, motorGereksinimi } from './tasarim/devret.js';

const GOR = ['calisma', 'cad', 'ates', 'sonuc'], E = $('#ekran'), W = { gor: 'calisma', alan: 'q', sec: 'bogaz', ist: 0, alt: 'ist' };
let m = null, belge = null, proje = null, kirli = false, sonGovde = null, sonAnlik = null, calisiyor = 0;

/* ---------- iskelet ---------- */
const ust = () => ustBar(`<details class="menu"><summary aria-label="${esc(T('ui.projeMenusu'))}"><span class="pr"></span><i class="kd" hidden></i>${IK.asagi}</summary><div class="acilir"><button data-is="kaydet">${esc(T('ui.kaydet'))}</button><button data-is="farkli">${esc(T('ui.farkliKaydet'))}</button><button data-is="ac">${esc(T('ui.projeAc'))}</button><button data-is="yeni">${esc(T('ui.yeni'))}</button><button data-is="sifirla">${esc(T('ui.sb.sifirla'))}</button><button data-is="eski">${esc(T('ui.eskiSayfa'))}</button></div></details><nav class="gor" aria-label="${esc(T('ui.gorunumler'))}">${GOR.map(g => `<a href="#${g}" ${g === W.gor ? 'aria-current="page"' : ''}>${esc(T('ui.gor.' + g))}</a>`).join('')}<a href="/yeni/analiz">${esc(T('ui.analizler'))}</a>${window.I18N.has('ui.ucus') ? `<a href="/yeni/ucus" data-ucus>${esc(T('ui.ucus'))}</a>` : ''}</nav>`);
function iskelet() {
  E.innerHTML = `${ust()}<dl class="kunye" id="kunye"></dl><div class="calis"><nav class="sol" aria-label="${esc(T('ui.girdilerVeAnalizler'))}"><h2 data-i18n="ui.girdiler">${esc(T('ui.girdiler'))}</h2><div id="form"></div><h2 data-i18n="ui.analizler">${esc(T('ui.analizler'))}</h2><div class="nav1" id="anl"></div></nav>
<main class="orta"><div class="bar"><div id="ah5"></div><div class="cubuk" id="cb5"></div><button class="dug ana" id="hesapla"></button></div><div class="sahnek"><div class="sahne" id="s5" role="img"><svg></svg></div><div class="bosluk" id="bosluk"></div><div id="bayat"></div></div>
<div class="parca" id="parca" role="group"></div><div class="prob" id="prob"></div><div class="altg"><div id="alth"></div><div id="alth2"></div></div><div class="altc"><div class="oku" id="oku5"></div><div id="g5"></div></div></main>
<aside class="sagp"><section class="uyk ret" id="ret" role="alert" hidden></section><section class="secp" id="secp"></section><section class="ceak" id="ceak"></section><section class="uyk" id="uyk"></section></aside></div><div class="gsec" id="gCad" hidden></div><div class="gsec" id="gAtes" hidden></div><div class="gsec" id="gSonuc" hidden></div><p class="gbayat" id="gbayat"></p>`;
}
function adYaz() { $('.ust .pr').textContent = $('.ust .pr').title = proje || T('ui.adsiz'); $('.ust .pr').title = proje || '';   /* dar üst şeritte ad kısalırsa tamamı ipucunda */
  const k = $('.ust .kd'); k.hidden = !kirli; k.textContent = T('ui.kaydedilmedi'); document.title = `${proje || T('ui.adsiz')} – HRMA`; }

/* ---------- görünümler: aynı hesap, üç ekran ---------- */
const GV = {};
function gorYaz() {
  const g = GOR.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'calisma'; W.gor = g; $$('.gor a').forEach(a => a.hash === '#' + g ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')); $('#kunye').hidden = $('.calis').hidden = g !== 'calisma'; if (g === 'calisma') secYaz(); $('#gCad').hidden = g !== 'cad'; $('#gAtes').hidden = g !== 'ates'; $('#gSonuc').hidden = g !== 'sonuc'; E.dataset.gor = g; $('#gbayat').textContent = T('ui.bayat');
  if (g === 'cad') (GV.cad = GV.cad || new Cad($('#gCad'))).yukle(m && m.plan ? m : null); else if (g === 'ates') { (GV.ates = GV.ates || new Ates($('#gAtes'))).yukle(m && m.plan ? m : null); tasarimIrtifasi(GV.ates); } else if (g === 'sonuc') (GV.sonuc = GV.sonuc || new SiviSonuc($('#gSonuc'))).yukle(m); planDurumu(m); SAHNE.kirlet();
}

/* Vakumda ya da yüksekte çalışsın diye tasarlanan motor o ortamda açılır: deniz seviyesinde nozul akışı ayrılır, ekran jetsiz ve boş açılıyordu */
function tasarimIrtifasi(A) {
  if (!m || !m.plan || A.ilkMotor === m) return; A.ilkMotor = m; const d = m.y.design_ambient; if (!d || d.is_sea_level !== false || !(A.ust > 0)) return;
  const km = d.mode === 'vacuum' ? A.ust : say(d.altitude_m) ? Math.min(d.altitude_m / 1000, A.ust) : 0; if (km > 0) { A.r.value = Math.sqrt(km / A.ust) * 1000; A.r.oninput(); }
}

/* ---------- künye şeridi ---------- */
function kunyeYaz() {
  const o = m, v = o ? [['itki', o.itki, x => bc('kN', x / 1000, 'kN'), o.itkiV != null && o.deniz ? TF('ui.vakumlu', { v: bc('kN', o.itkiV / 1000) }) : ''], ['isp', o.isp, x => nf(x, 1) + ' s', o.ispV != null && o.deniz ? TF('ui.vakumlu', { v: nf(o.ispV, 1) }) : o.deniz ? '' : T('ui.tasarimOrtami')], ['cstar', o.cstar, x => bc('cstar', x, 'm/s')], ['debi', o.debi, x => bc('debi', x, 'kg/s')], ['bogaz', o.dt, x => 'Ø' + bc('mm', x, 'mm')], ['yanma', o.yanma, x => bc('sure', x, 's')], ['tw', o.tw, x => nf(x, 1)], ['emniyet', o.sf, x => nf(x, 2)]] : ['itki', 'isp', 'cstar', 'debi', 'bogaz', 'yanma', 'tw', 'emniyet'].map(k => [k, null]);
  $('#kunye').innerHTML = v.map(([k, x, f, n]) => `<div><dt>${k === 'cstar' ? 'c*' : esc(T('ui.k.' + k))}</dt><dd>${x == null ? `<span class="yok">${o && !(k === 'emniyet' && o.sfEksik) ? esc(T('ui.verilmedi')) : '–'}</span>` : esc(f(x)) + (n ? `<small>${esc(n)}</small>` : '')}${o && k === 'emniyet' && sfHukmu(o) ? `<span class="huk">${IK[sfHukmu(o).isaret]}${esc(TF(sfHukmu(o).ad, { v: nf(o.sfHedef, 2) }))}</span>` : ''}</dd></div>`).join('');
}
function uyariOzet() { const n = m.UYAR.filter(u => u.s !== 'bilgi').length, b = m.UYAR.length - n; return m.UYAR.length ? TF('ui.uyariSay', { n, b }) : T('ui.uyariYok'); }
function analizYaz() {
  const cs = m && m.cea.find(c => c.quantity === 'c_star'), l = [['isil', !m ? '' : m.astarT != null ? bc('K', m.astarT, 'K') : m.cidarT != null ? bc('K', m.cidarT, 'K') : m.cidarCozuldu ? '' : T('ui.d.hesaplanmadi')], ['yapi', !m ? '' : m.sfEksik ? T('ui.sv.sfEksik.' + m.sfEksik) : m.sf != null ? nf(m.sf, 2) : ''], ['basarim', m && m.isp != null ? nf(m.isp, 1) + ' s' : ''], ['cea', cs ? pct(cs.delta_pct) + ' c*' : ''], ['uyari', m ? uyariOzet() : '']];
  $('#anl').innerHTML = l.map(([k, v]) => `<button data-an="${k}" ${m ? '' : 'disabled'}>${esc(T('ui.an.' + k))}<em>${esc(v)}</em></button>`).join('') + (m ? EKBOL.filter(b => b[1](m.y)).map(b => `<button data-bolum="${b[0]}">${esc(T('ui.sb.b.' + b[0]))}<em></em></button>`).join('') : '');
}

/* ---------- kesit ---------- */
function s5Ciz() {
  const k = $('#s5'), w = k.clientWidth, h = k.clientHeight, M = m && m.M, bos = $('#bosluk'); if (!w) return;
  bos.hidden = !!M; if (!M) { bos.innerHTML = `<b>${esc(m ? m.bekletme || T('ui.verilmedi') : calisiyor ? T('ui.hesaplaniyor') : T('ui.henuzHesapYok'))}</b><span>${esc(m ? T('ui.bekletildi') : calisiyor ? '' : T(proje ? 'ui.sv.projeHazir' : 'ui.henuzHesapNot'))}</span>`; $('#s5 svg').innerHTML = $('#parca').innerHTML = ''; W.X = null; return; }
  const sol = M.FL ? (w < 520 ? 34 : 40) : 72, sag = 26, u = M.L + M.FL, ks = Math.min((w - sol - sag) / u, (h - 78) / (2 * (Math.max(M.Re, M.Rc) + M.t))), x0 = (w - u * ks) / 2 + M.FL * ks + 6; W.k = ks; W.x0 = x0; W.X = x => x0 + x * ks; W.cy = h / 2 + 15; W.h = h; W.w = w; W.s.ciz();
  const X = W.X, b = [['oda', X(0), X(M.Lc), bc('mm', M.Lc, 'mm')], ['yak', X(M.Lc), X(M.xT)], ['irak', X(M.xT), X(M.L), bc('mm', M.Li, 'mm')]]; if (M.FL) b.unshift(['enj', X(-M.FL), X(0)]); W.bol = b;
  $('#parca').innerHTML = b.map(p => { const ad = T('ui.p.' + p[0]), g = p[2] - Math.max(0, p[1]); return `<button data-p="${p[0]}" style="left:${Math.max(0, p[1])}px;width:${g}px" title="${esc(ad)}" aria-label="${esc(ad)}">${g - (p[0] === 'yak' ? 11 : 0) > ad.length * 6.7 + 4 ? esc(ad) : ''}${p[3] && w > 520 && g > (ad.length + p[3].length) * 7.2 + 12 ? ` <span class="m">${esc(p[3])}</span>` : ''}</button>`; }).join('') + `<button data-p="bogaz" class="bgz" style="left:${X(M.xT) - 11}px" aria-label="${esc(T('ui.p.bogaz'))}" title="${esc(T('ui.p.bogaz'))}"><svg viewBox="0 0 12 14" width="12" height="14" aria-hidden="true"><path d="M1 0H11L6.8 7 11 14H1L5.2 7Z" fill="currentColor"/></svg></button><i style="position:absolute;left:${X(M.L)}px;top:0;bottom:0;border-left:1px solid var(--ciz)"></i>`;
  s5Ust(); secIsaret();
}
function s5Ust() {
  if (!W.X || !m || !m.M) return; const M = m.M, X = W.X, k = W.k, cy = W.cy, Rr = r => (r + M.t) * k; let s = (W.s.yok || !W.s.m ? [-1, 1].map(q => `<path d="M${M.p.map(p => X(p[0]).toFixed(1) + ' ' + (cy + q * p[1] * k).toFixed(1)).join('L')}" fill="none" stroke="#eef3f5" stroke-width="2"/>`).join('') : '') + `<path d="M${X(-M.FL) - 8} ${cy}H${X(M.L) + 14}" stroke="rgba(222,238,244,.45)" stroke-dasharray="14 4 3 4"/>`;
  const im = M.ist[W.ist]; if (im) { const xi = X(im.x), rr = M.r(im.x) * k; s += `<path d="M${xi} ${cy - rr - M.t * k - 4}V${W.h}" stroke="#fff" stroke-width="1.5"/><circle cx="${xi}" cy="${cy + rr}" r="4.5" fill="#000" stroke="#fff" stroke-width="2"/>`; }
  const olc = (x, r, a, b, on, dx = 0, ek = 0) => { const y = cy - Rr(r) - 13 - ek; s += `<path d="M${X(x)} ${cy - Rr(r) - 3}V${y - 2}" stroke="rgba(222,238,244,.5)"/><text x="${X(x) + dx}" y="${y - 7}" text-anchor="${on}">${esc(a)} <tspan font-family="var(--mono)" font-weight="500" fill="#eef3f5">${esc(b)}</tspan></text>`; };
  if (W.w >= 520) olc(M.Lc / 2, M.Rc, T('ui.p.oda'), 'Ø' + bc('mm', m.dc), 'middle'); olc(M.xT, M.Rt, T('ui.p.bogaz'), 'Ø' + bc('mm', m.dt), 'middle', 0, (M.Rc - M.Rt) * k + 14); olc(M.L, M.Re, T('ui.p.cikis'), 'Ø' + bc('mm', m.de) + ' mm', 'end', 4);
  const p = W.bol.find(b => b[0] === W.sec); if (p) s += `<path d="M${p[1]} ${W.h - 1}V28M${p[2]} ${W.h - 1}V28" stroke="rgba(222,238,244,.28)"/>`; $('#s5 svg').innerHTML = s;
}
function probYaz() { const s = m && m.M && m.M.ist[W.ist], e = $('#prob'); if (!s) { e.innerHTML = ''; return; } const a = [[T('ui.istasyon'), `${W.ist + 1}/${m.M.ist.length}`], ['x', nf(s.x, 1) + ' mm'], ['A/A*', s.A], ['Mach', s.M], ['T', s.T == null ? null : nf(s.T) + ' K'], ['q', s.q == null ? T('ui.verilmedi') : nf(s.q) + ' kW/m²']]; e.innerHTML = `<span>${esc({ convergent: T('ui.p.yak'), divergent: T('ui.p.irak'), exit_plane: T('ui.p.cikisDuzlemi') }[s.b] || '')}</span>` + a.filter(p => p[1] != null).map(p => `<span>${esc(p[0])} <b>${esc(say(p[1]) ? nf(p[1], 3) : p[1])}</b></span>`).join(''); }
function istSec(i, kay) { if (i === W.ist) return; W.ist = i; probYaz(); s5Ust(); if (kay !== 'g' && W.alt === 'ist' && $('#g5')._sec) $('#g5')._sec(i); }

/* ---------- seçili bölüm ---------- */
function bolumler() {
  const o = m, omur = omurSonucu(o.y), M = o.M, i = M ? M.ist : [], yk = i.filter(s => s.b === 'convergent'), n = (v, d, b = '') => v == null ? null : nf(v, d) + b, ara = (a, k, b) => a.length && a[0][k] != null ? `${nf(a[0][k])}–${nf(a[a.length - 1][k])} ${b}` : null, son = i[i.length - 1], g = o.govde, sec = id => { const e = document.getElementById(id); const x = e && [...e.options].find(q => q.value === g[id]); return x ? x.textContent.trim() : null; };
  const astar = o.astarT != null ? bc('K', o.astarT, 'K') : o.sogutmali && !o.cidarCozuldu ? T('ui.d.hesaplanmadi') : null;
  const eksik = o.plan ? o.plan.not_modelled.map(q => q.name).filter(q => ['injector_face_plate', 'regen_channels'].includes(q) && !(q === 'regen_channels' && o.y.cooling_type !== 'regenerative')).map(q => T('ui.c.' + q)) : [];
  return {
    enj: [T('ui.p.enjB'), [['kapakKal', M && M.FL ? bc('mm', M.FL, 'mm') : null], ['malzeme', o.kapakMlz], ['enjTip', sec('injector_type')], ['eleman', n(g.injector_elements, 0)], ['dp', n(o.enjDp != null ? o.enjDp : g.injector_pressure_drop, 1, ' bar')], ['cd', n(g.discharge_coefficient, 2)], ['oksDebi', bc('debi', o.oks, 'kg/s')], ['yakDebi', bc('debi', o.yak, 'kg/s')]], eksik.length ? TF('ui.cizilmeyen', { liste: eksik.join(', ') }) : ''],
    oda: [T('ui.p.oda'), [['icCap', bc('mm', o.dc, 'mm')], ['silindir', bc('mm', o.lc, 'mm')], ['pc', bc('bar', o.pc, 'bar')], ['gazSicakligi', n(o.tc, 0, ' K')], ['lstar', n(o.lstar, 2, ' m')], ['daralma', n(o.cr, 2)], ['isiAkisi', n(o.odaQ, 0, ' kW/m²')]]],
    yak: [T('ui.p.yak'), [['boy', bc('mm', o.ly, 'mm')], ['girisMach', yk[0] ? n(yk[0].M, 2) : null], ['sonMach', yk.length ? n(yk[yk.length - 1].M, 2) : null], ['isiAkisi', ara(yk, 'q', 'kW/m²')], ['gazSicakligi', ara(yk, 'T', 'K')]]],
    bogaz: [T('ui.p.bogaz'), [['cap', bc('mm', o.dt, 'mm')], ['tepeIsi', n(o.tepeQ, 0, ' kW/m²')], ['cstar', bc('cstar', o.cstar, 'm/s')], ['astarTepe', astar], ['cidarT', o.astarT == null ? bc('K', o.cidarT, 'K') : null], ['izinli', n(o.izinT, 0, ' K')], ...(o.hedefT != null && o.malzT != null && Math.abs(o.hedefT - o.malzT) >= 1 ? [['cidarHedef', n(o.hedefT, 0, ' K')], ['malzemeSinir', n(o.malzT, 0, ' K')]] : []), ['kanal', o.kanal ? `${nf(o.nk)} × (${nfs(o.kw)} × ${nfs(+o.kh.toFixed(2))} mm)` : null]]],
    irak: [T('ui.p.irak'), [['boy', bc('mm', o.li, 'mm')], ['cikisCap', bc('mm', o.de, 'mm')], ['genisleme', bc('eps', o.eps)], ['cikisMach', son ? n(son.M, 2) : null], ['cikisT', son ? n(son.T, 0, ' K') : null], ['cikisP', n(o.pe, 3, ' bar')]]],
    sog: [T('ui.p.sog'), [['toplamIsi', n(o.topQ, 1, ' kW')], ...(o.sDebi > 0 ? [['giris', n(o.tGir, 0, ' K')], ['cikis', bc('K', o.tCik, 'K')], ['debi', bc('debi', o.sDebi, 'kg/s')], ['hiz', n(o.sHiz, 1, ' m/s')], ['basincDusumu', n(o.sDp, 2, ' bar')]] : []), ['kanal', o.kanal ? `${nf(o.nk)} × (${nfs(o.kw)} × ${nfs(+o.kh.toFixed(2))} mm)` : null], ['astar', astar]], cidarBandi(o.y)],
    cid: [T('ui.p.cid'), [['malzeme', window.I18N.has('liq.mat.' + o.mlzK) ? T('liq.mat.' + o.mlzK) : o.mlz], ['cember', n(o.cember, 1, ' MPa')], ['izinliGer', n(o.izin, 1, ' MPa')], ['sf', o.sfEksik ? T('ui.d.hesaplanmadi') : n(o.sf, 2)], ['kabukSf', o.sfEksik ? n(o.kabukSf, 2) : null], ['hedefSf', n(o.sfHedef, 2)], ['sicaklik', bc('K', o.kabukT, 'K')], ['icBasinc', bc('bar', o.icP, 'bar')], ['astarSf', o.ikiKatman && o.astarSf == null ? T('ui.d.hesaplanmadi') : n(o.astarSf, 2)], ['astarOmur', omur ? `${nfs(omur.cycles_low)} – ${nfs(omur.cycles_high)}` : o.astarSf != null && o.astarOmurYok ? T('ui.d.hesaplanmadi') : null]], o.sfEksik ? T('ui.d.sfEksikNot') : omur ? '' : o.astarSf != null && o.astarOmurYok ? T('ui.d.astarNot') : '']
  };
}
function secIsaret() { $$('#parca button').forEach(x => x.classList.toggle('a', x.dataset.p === W.sec)); $$('[data-an]').forEach(x => x.classList.toggle('a', (x.dataset.an === 'isil' && W.sec === 'sog') || (x.dataset.an === 'yapi' && W.sec === 'cid'))); }
function secYaz() { const e = $('#secp'); e.hidden = !m; if (!m) return; const [b, r, n] = bolumler()[W.sec], l = r.filter(a => a[1] != null && a[1] !== ''); e.innerHTML = `<h2>${esc(T('ui.seciliBolum'))}</h2><h3>${esc(b)}</h3><dl class="dl">${l.map(a => `<div><dt>${esc(a[0] === 'pc' ? T('ui.odaBasinci') : T('ui.d.' + a[0]))}</dt><dd>${esc(a[1])}</dd></div>`).join('')}</dl>${l.length ? '' : `<p class="acikla">${esc(T('ui.d.yok'))}</p>`}${n ? `<p class="acikla">${esc(n)}</p>` : ''}`; secIsaret(); }
const secim = k => { if (!m) return; W.sec = k; secYaz(); s5Ust(); };

/* ---------- renk alanı, alt grafik ---------- */
function cubukYaz() { const A = m && m.ALAN[W.alan]; $('#cb5').innerHTML = A ? `<b>${nf(A.min, A.d)}</b><i style="background:${rampaCss(A)}"></i><span><b>${nf(A.max, A.d)}</b> ${esc(A.birim || 'Mach')}</span>` : ''; }
function alanSec(a) { W.alan = a; const A = m && m.ALAN[a]; if (W.s) W.s.alan(A || null, m && m.M ? m.M.L : 0); $$('#ah5 button').forEach(b => b.setAttribute('aria-pressed', b.dataset.k === a)); cubukYaz(); s5Ciz(); if (W.alt === 'ist') altYaz(); }
function altYaz(alt) {
  const e = $('#g5'), h2 = $('#alth2'), H = 222; $('#oku5').innerHTML = ''; if (e._ro) { e._ro.disconnect(); e._ro = null; } const bos = t => { e.className = 'gbos'; e.style.height = H + 'px'; e.textContent = t; }; h2.innerHTML = ''; if (!m) return bos('');
  if (W.alt === 'ist') { const M = m.M, A = m.ALAN[W.alan]; if (!A || !W.X) return bos(T('ui.seriYok')); h2.innerHTML = `<span class="kul" title="${esc(T('ui.koni'))}">${esc(T('ui.birBoyut'))}</span>`;
    return istGrafigi(e, m, W.alan, { h: H, xpx: x => W.X(x), pad: { t: 22, b: 40, l: W.X(0), r: W.w - W.X(M.L) }, sec: W.ist, onSec: i => istSec(i, 'g') }); }
  const s = seriGrafikleri(m)[W.alt]; if (!s) return bos(T('ui.seriYok')); const k = s[alt] ? alt : Object.keys(s)[0]; h2.innerHTML = hap(Object.fromEntries(Object.entries(s).map(([a, g]) => [a, g.hapAd])), k, T('ui.altGrafik')); hapBagla(h2.firstChild, altYaz);
  if (s[k].not) { const n = document.createElement('span'); n.className = 'kul sn'; n.textContent = n.title = s[k].not; h2.prepend(n); }
  grafik(e, Object.assign({ h: H, okuEl: $('#oku5'), pad: { t: 22, b: 40, l: 58, r: 26 } }, s[k]));
}
/* ---------- sağ panel ---------- */
function sagYaz() {
  const c = $('#ceak'), u = $('#uyk'); c.hidden = u.hidden = !m; if (!m) return; const hs = { c_star: 0, isp_vacuum: 1, isp_sea_level: 1, chamber_temperature: 0, molecular_weight: 2, gamma: 3 };
  c.innerHTML = `<h2>${esc(T('ui.ceaBas'))}</h2>` + (m.cea.length ? `<table><thead><tr><th></th><th>CEA</th><th>HRMA</th><th>${esc(T('ui.fark'))}</th></tr></thead><tbody>${m.cea.map(r => `<tr title="${esc(window.I18N.has('ui.r.' + r.relation) ? T('ui.r.' + r.relation) : r.relation)}"><td>${esc(window.I18N.has('ui.c.' + r.quantity) ? T('ui.c.' + r.quantity) : r.quantity)}</td><td>${nf(r.cea, hs[r.quantity] == null ? 2 : hs[r.quantity])}</td><td>${nf(r.hrma, hs[r.quantity] == null ? 2 : hs[r.quantity])}</td><td>${r.relation === 'identical_source' ? esc(T('ui.ayni')) : pct(r.delta_pct)}</td></tr>`).join('')}</tbody></table>${m.cea.some(r => r.relation === 'identical_source') ? `<p class="acikla">${esc(T('ui.ceaNot'))}</p>` : ''}` : `<p class="acikla">${esc(T('ui.ceaYok'))}</p>`);
  u.replaceChildren(); const h = document.createElement('h2'); h.textContent = uyariOzet(); u.append(h);
  m.UYAR.forEach(q => { const d = document.createElement('details'), s = document.createElement('summary'), a = document.createElement('span'), g = document.createElement('span'); d.dataset.s = q.s; if (q.kod) d.dataset.kod = q.kod; s.innerHTML = q.s === 'bilgi' ? IK.bilgi : IK.uyari; g.className = 'gizli'; g.textContent = (q.s === 'bilgi' ? T('ui.bilgi') : T('ui.uyari')) + ': '; a.append(g, q.b); s.append(a); d.append(s); if (q.g) { const p = document.createElement('p'); p.textContent = q.g; d.append(p); } else d.classList.add('tek'); u.append(d); });
  const vd = varsayilanSatiri(m.varsayilan, F); if (vd) u.append(vd);
  const r = document.createElement('button'); r.type = 'button'; r.className = 'dug'; r.dataset.is = 'ara'; r.textContent = T('ui.baskaMotor'); r.title = T('ui.baskaMotorNot'); u.append(r);
}
function hepsi() { kunyeYaz(); analizYaz(); $('#ah5').innerHTML = m && Object.keys(m.ALAN).length ? hap(Object.fromEntries(Object.entries(m.ALAN).map(([k, a]) => [k, a.ad])), W.alan, T('ui.alanSec')) : ''; $('#alth').innerHTML = hap({ ist: T('ui.istasyon'), irtifa: T('ui.irtifa'), of: T('ui.karisim'), pc: T('ui.odaBasinci') }, W.alt, T('ui.altGrafik')); $('#s5').setAttribute('aria-label', T('ui.kesitAd')); $('#parca').setAttribute('aria-label', T('ui.motorBolumu')); if (m && !m.ALAN[W.alan]) W.alan = Object.keys(m.ALAN)[0] || 'q'; probYaz(); secYaz(); sagYaz(); alanSec(W.alan); if (W.alt !== 'ist') altYaz(); dugmeYaz(); bayatYaz(); adYaz(); gorYaz(); }
function dugmeYaz() { const b = $('#hesapla'); b.textContent = calisiyor ? T('ui.hesaplaniyor') : T('ui.hesapla'); b.disabled = !!calisiyor; }

/* ---------- bayat sonuç: gönderilecek gövde son hesabınkinden farklıysa ---------- */
function bayatYaz() {
  const nz = $('#nozzle_type'); if (nz) F.not('nozzle_type', nz.value === 'aerospike' || nz.value === 'dual_bell' ? T('ui.sv.konturNot') : '');
  $$('.al.dg').forEach(e => e.classList.remove('dg')); const k = $('#bayat'); if (!sonGovde) { k.innerHTML = ''; E.classList.remove('bayat'); return; }
  const y = JSON.parse(JSON.stringify(F.govde())), e = sonGovde, d = [...new Set([...Object.keys(e), ...Object.keys(y)])].filter(a => JSON.stringify(e[a]) !== JSON.stringify(y[a])); E.classList.toggle('bayat', d.length > 0); if (!d.length) { k.innerHTML = ''; return; }
  d.forEach(a => { const q = document.getElementById(a); if (q && q.closest('.al')) q.closest('.al').classList.add('dg'); }); const yaz = (a, v) => v === undefined ? T('ui.bos') : say(v) ? nfs(v) + (F.alanBirimi(a) ? ' ' + F.alanBirimi(a) : '') : v, cum = a => (typeof (e[a] === undefined ? y[a] : e[a]) === 'number') ? TF('ui.bayatYerine', { ad: F.alanAdi(a), eski: yaz(a, e[a]), yeni: yaz(a, y[a]) }) : TF('ui.bayatDegisti', { ad: F.alanAdi(a) });
  const w = document.createElement('div'); w.className = 'bayatlik'; w.setAttribute('role', 'status'); w.innerHTML = IK.uyari; const s = document.createElement('span'), b = document.createElement('b'); b.textContent = T('ui.bayat'); s.append(b, ' ' + d.slice(0, 2).map(cum).join('; ') + (d.length > 2 ? '; ' + TF('ui.bayatDaha', { n: d.length - 2 }) : '') + '.'); const g = document.createElement('button'); g.textContent = T('ui.geriAl'); g.onclick = () => { F.anligaDon(sonAnlik); }; w.append(s, g); k.replaceChildren(w);
}

/* ---------- hesap ---------- */
function retYaz(g, durum) {
  const k = $('#ret'); $$('.al.hatali').forEach(e => { e.classList.remove('hatali'); $('input,select', e).removeAttribute('aria-invalid'); }); $$('small[data-ret]').forEach(e => e.remove()); k.hidden = !g; if (!g) return;
  /* eski sayfanın çözücüsü: _liquidRetMetni + HRMAReject.metni; alan notları: _liquidRetAlanNotlari */
  if (/open-cycle propellant ledger/.test(String(g.error || ''))) g = { __metin: T('ui.sv.dongu') };   /* çözücünün İngilizce iç cümlesi: ne olduğu ve ne yapılacağı ekranın dilinde */
  const q = Object.assign({}, g), kod = typeof g.error_code === 'string' && g.error_code ? g.error_code : (typeof g.message === 'string' && g.message && typeof g.error === 'string' && /^[a-z0-9_]+$/.test(g.error) ? g.error : ''); if (kod && (!q.status || q.status === 'error')) q.status = kod; if (typeof q.message === 'string' && q.message) q.message = SRV(q.message); else if (typeof q.error === 'string' && q.error) q.error = SRV(q.error);
  const metin = g.__metin || (window.HRMAReject && window.HRMAReject.metni ? window.HRMAReject.metni(q, durum) : q.message || q.error || 'HTTP ' + durum), kayit = []; const ek = f => { if (f && typeof f.field === 'string' && f.field && !kayit.some(x => x.field === f.field)) kayit.push(f); };
  (Array.isArray(g.invalid_fields) ? g.invalid_fields : []).forEach(f => ek(f && typeof f === 'object' ? f : { field: f })); if (typeof g.field === 'string') ek({ field: g.field, accepted_range: g.accepted_range, unit: g.unit }); (Array.isArray(g.missing_fields) ? g.missing_fields : []).forEach(a => ek({ field: a, reason: 'not_supplied' }));
  /* eksik alanlar adıyla geldiyse onları isteyen seçim (çevrim) ayrıca hatalı gösterilmez */
  if ((Array.isArray(g.missing_fields) ? g.missing_fields : []).some(a => document.getElementById(a))) for (let i = kayit.length - 1; i >= 0; i--) if (!g.missing_fields.includes(kayit[i].field) && kayit[i].params && Array.isArray(kayit[i].params.missing)) kayit.splice(i, 1);
  /* sıfır ya da eksi itkiyi sunucu alan adı ve sınır vermeden reddeder: kutu yine işaretlenir */
  if (!kayit.length && durum === 400) { const e = $('#thrust'); if (e && e.value !== '' && !(Number(e.value) > 0)) ek({ field: 'thrust', reason: 'not_positive' }); }
  const h = document.createElement('h2'); h.textContent = T('ui.ret'); const p = document.createElement('p'); p.textContent = kodsuz(metin); k.replaceChildren(h, p); const cumle = [];
  kayit.forEach(f => { const e = document.getElementById(f.field), a = f.accepted_range, bz = f.reason === 'not_a_number', art = f.reason === 'not_positive', lo = Array.isArray(a) ? a[0] : f.min, hi = Array.isArray(a) ? a[1] : f.max, bosta = !bz && f.reason !== 'not_supplied' && !!e && e.type === 'number' && e.value === '' && !e.validity.badInput && say(lo) && say(hi), tek = bosta ? TF('ui.ret.bosAralik', { ad: F.alanAdi(f.field), lo: nfs(lo), hi: nfs(hi) + ((f.unit || F.alanBirimi(f.field)) ? ' ' + (f.unit || F.alanBirimi(f.field)) : '') }) : art ? TF('ui.ret.arti', { ad: F.alanAdi(f.field), g: TF('ui.ret.girilen', { v: nfs(Number(e.value)) }) }) : alanCumlesi({ ad: F.alanAdi(f.field), birim: f.unit ? String(f.unit) : F.alanBirimi(f.field), bos: f.reason === 'not_supplied', bozuk: bz, v: e && e.value !== '' ? Number(e.value) : null, lo, hi }), n = bz || art || bosta ? tek : f.reason === 'not_supplied' ? T('liq.msg.reject_field_required') : Array.isArray(a) && a.length === 2 && a.every(say) ? TF('liq.msg.reject_field_range', { lo: nfs(a[0]), hi: nfs(a[1]), unit: f.unit ? String(f.unit) : '' }) : say(f.min) && say(f.max) ? TF('liq.msg.reject_field_range', { lo: nfs(f.min), hi: nfs(f.max), unit: f.unit ? String(f.unit) : '' }) : say(f.min) ? TF('liq.msg.reject_field_min', { min: nfs(f.min) }) : T('liq.msg.reject_field_generic'); if (!e || !e.closest('.al')) return; e.closest('.al').classList.add('hatali'); e.setAttribute('aria-invalid', 'true'); F.not(f.field, n, 'ret'); const b = document.createElement('button'); b.type = 'button'; b.className = 'retalan'; cumle.push(bosta ? '' : tek);   /* boş kutu: neden istendiğini sunucunun cümlesi söyler */ b.textContent = tek || `${F.alanAdi(f.field)}: ${n}`; b.onclick = () => F.alanaGit(f.field); k.append(b); }); if (cumle.length && cumle.every(Boolean)) { p.title = p.textContent; p.textContent = ozetCumlesi(cumle); if (cumle.length === 1) $('.retalan', k).textContent = F.alanAdi(kayit.find(f => document.getElementById(f.field)).field); }
  const ilk = kayit.find(f => document.getElementById(f.field)); if (ilk) F.alanaGit(ilk.field);
}
/* CAD planı sayılardan sonra gelir: sonuç bekletilmez, kesit plan gelince katı olur */
async function planGetir(y) {
  let plan = null, neden = ''; try { const c = await fetch('/api/ui/cad-plan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ motor_type: 'liquid', results: y }) }), d = await c.json(); if (c.ok && d.status === 'ok') plan = d; else neden = SRV(d.message || d.status || 'HTTP ' + c.status); } catch (e) { neden = e.message; }
  if (!m || m.y !== y) return; if (!plan) { m.planNeden = neden; planDurumu(m); tost(TF('ui.cadYok', { neden }), 8000); return; } m = modelKur(y, m.govde, plan); W.s.motor(motorKaydi(m)); hepsi();
}
function sonucuKoy(y, govde) { sonGovde = govde; m = modelKur(y, sonGovde, null); W.ist = m.M && m.M.ist.length ? Math.min(24, m.M.ist.length - 1) : 0; W.s.motor(null); window.currentResults = y; if (window.FlightHandoff) window.FlightHandoff.publish(y, { motor_type: 'liquid' }); if (m.M) planGetir(y); }
async function hesapla() {
  if (calisiyor) return; const t = $('.tost'); if (t) t.hidden = true; const bozuk = bozukKutular(); if (bozuk.length) { retYaz({ __metin: ' ', invalid_fields: bozuk.map(e => ({ field: e.id, reason: 'not_a_number' })) }, 0); return; } calisiyor = 1; dugmeYaz(); if (!m) s5Ciz(); const g = F.govde(), metin = JSON.stringify(g), an = F.anlik();
  try {
    let r, y = null; try { r = await fetch('/calculate_liquid', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: metin }); } catch (e) { retYaz({ __metin: TF('ui.baglantiYok', { neden: e.message }) }, 0); return; }
    try { y = await r.json(); } catch (e) { y = null; } if (!y || typeof y !== 'object') { retYaz({ __metin: 'HTTP ' + r.status }, r.status); return; } if (!r.ok || y.error) { retYaz(y, r.status); return; } retYaz(null);
    sonAnlik = an; import('./analiz/devir.js').then(d => d.devret('liquid', proje, JSON.parse(metin), y)).catch(() => {}); sonucuKoy(y, JSON.parse(metin));
  } finally { calisiyor = 0; hepsi(); }
}

/* ---------- proje ---------- */
function ozetKur() { // project_bar.js serializeResultsSummary (sıvı kolu); yalnız güncel sonuç için
  if (!m || E.classList.contains('bayat')) return null; const y = m.y, o = {}, put = (k, v) => { if (say(v)) o[k] = v; }, da = y.design_ambient; put('thrust_N', y.thrust); if (da && da.is_sea_level === false) { put('isp_s', y.isp_design_ambient); if ('isp_s' in o) { o.isp_basis = 'design_ambient'; if (typeof da.mode === 'string') { o.isp_ambient_mode = da.mode; put('isp_ambient_pressure_bar', da.pressure_bar); put('isp_ambient_altitude_m', da.altitude_m); } else o.isp_basis = 'design_point'; } } else { put('isp_s', y.isp_sea_level); if ('isp_s' in o) o.isp_basis = 'sea_level'; }
  put('isp_vacuum_s', y.isp_vacuum); put('chamber_pressure_bar', y.chamber_pressure); put('total_impulse_Ns', ((y.openrocket || {}).motor_summary || {}).total_impulse); if (!('total_impulse_Ns' in o) && y.burn_time_source === 'not_supplied') o.burn_time_source = 'not_supplied'; if (!Object.keys(o).length) return null; o.computed_with_version = document.documentElement.dataset.surum; return o;
}
/* Açılan projedeki, bu sayfanın bilmediği alanlar (yörünge, analiz güvertesi, uçuş kurulumu) aynen geri yazılır */
function belgeKur(ad) { const g = (belge && belge.inputs) || {}, inputs = Object.assign({}, g, { fields: Object.assign({}, g.fields || {}, F.alanlariOku(), $('#ekran').dataset.hedef == null ? {} : { hrma_ai_goal: $('#ekran').dataset.hedef }) }), p = { format: 'hrma-project', format_version: 1, motor_type: 'liquid', name: ad, inputs }; if (belge && belge.description) p.description = belge.description; const o = ozetKur(); if (o) p.results_summary = o; return p; }
async function kaydetAd(ad, uzerine) {
  const b = belgeKur(ad); try { await P.kaydet(ad, b, uzerine); belge = b; proje = ad; kirli = false; adYaz(); if (m && !E.classList.contains('bayat')) import('./analiz/devir.js').then(d => d.devret('liquid', ad, F.govde(), m.y)).catch(() => {}); /* analizler kayıtlı adı görsün */ try { history.replaceState(null, '', '/yeni/sivi?project=' + encodeURIComponent(ad) + location.hash); } catch (e) { /* adres değişmez */ } tost(TF('ui.kaydedildi', { ad })); }
  catch (e) { if (e.status === 409 && !uzerine) { if (await pencere({ baslik: T('ui.farkliKaydet').replace('…', ''), metin: TF('ui.uzerineYaz', { ad }), dugmeler: [{ ad: T('ui.vazgec'), deger: null }, { ad: T('ui.uzerineYazDugme'), ana: true, deger: 1 }] })) return kaydetAd(ad, true); return; } tost(TF('ui.kaydedilemedi', { neden: e.message }), 8000); }
}
const birakilsinMi = async () => !kirli || !!await pencere({ baslik: T('ui.degisiklikVar'), dugmeler: [{ ad: T('ui.vazgec'), deger: null }, { ad: T('ui.degisiklikAt'), ana: true, deger: 1 }] });
const git = u => { kirli = false; location.href = u; };
const IS = {
  kaydet: () => proje ? kaydetAd(proje, true) : IS.farkli(), farkli: async () => { const a = await P.adSor(proje || ''); if (a) kaydetAd(a, a === proje); },
  ara: async () => { const g = motorGereksinimi(m.y, { safety_factor: +$('#safety_factor').value || undefined, liquid_combustion_efficiency_pct: +$('#combustion_efficiency').value || undefined }); if (await birakilsinMi()) git(gereksinimAdresi(g)); },
  ac: async () => { const p = await P.projeAcPenceresi(); if (p && await birakilsinMi()) git(P.adresi(p.motor_type, p.name)); }, yeni: async () => { if (await birakilsinMi()) git('/yeni'); }, sifirla: async () => { if (await pencere({ baslik: T('ui.sb.sifirlaBas'), metin: T('ui.sb.sifirlaMetin'), dugmeler: [{ ad: T('ui.vazgec'), deger: null }, { ad: T('ui.sb.sifirlaDugme'), ana: true, deger: 1 }] })) git('/yeni/sivi'); }, eski: async () => { if (await birakilsinMi()) git('/liquid' + (proje ? '?project=' + encodeURIComponent(proje) : '')); }
};
/* Analizler'den ya da Uçuş'tan dönüş: form ve son hesap bırakıldığı gibi */
async function oturumdan(ad) {
  const o = await O.al('liquid', ad); if (!o) return false; belge = o.belge; const f = (belge.inputs || {}).fields || {}; F.alanlariYaz(f); if (typeof f.hrma_ai_goal === 'string') E.dataset.hedef = f.hrma_ai_goal; proje = o.proje || null; kirli = o.kirli; adYaz(); if (o.son) { sonAnlik = (o.ek || {}).anlik || F.anlik(); sonucuKoy(o.son.sonuc, o.son.govde); hepsi(); } return true;
}
async function projeYukle(ad) {
  try { const d = await P.yukle(ad), b = d.project || {}; if (b.motor_type && b.motor_type !== 'liquid' && P.YOL[b.motor_type]) { git(P.adresi(b.motor_type, ad)); return; } belge = b; F.alanlariYaz((b.inputs || {}).fields || {}); if (typeof ((b.inputs || {}).fields || {}).hrma_ai_goal === 'string') $('#ekran').dataset.hedef = b.inputs.fields.hrma_ai_goal; proje = b.name || ad; kirli = false; adYaz(); if (!m) s5Ciz();   /* boş sahnenin cümlesi proje açıkken değişir */
    const u = (d.warnings || []).map((w, i) => { const k = (d.warning_records || [])[i]; return k && k.code && window.I18N.has(k.code) ? String(T(k.code)).replace(/\{(\w+)\}/g, (t, n) => k.params && n in k.params ? String(k.params[n]) : t) : SRV(w); }).filter(Boolean); if (u.length) pencere({ baslik: T('ui.projeUyari'), metin: u.join(' '), dugmeler: [{ ad: T('ui.tamam'), ana: true, deger: 1 }] }); else tost(TF('ui.acildi', { ad: proje })); }
  catch (e) { tost(TF('ui.acilamadi', { neden: e.message }), 8000); }
}

/* ---------- kuruluş ---------- */
export async function kur(sema, arma) {
  iskelet(); armaCiz(arma); F.formKur($('#form'), sema);
  W.s = new KesitSahne($('#s5'), { bakis: () => ({ yaw: 0, pitch: 0, uzak: 3000, orto: W.h / W.k, hx: (W.w / 2 - W.x0) / W.k, hy: (W.cy - W.h / 2) / W.k, hz: 0 }) }); hepsi();
  E.addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; if (b.id === 'hesapla') hesapla(); if (b.dataset.is) IS[b.dataset.is](); if (b.dataset.p) secim(b.dataset.p); if (b.dataset.gr) { const p = { enjektor: 'enj', oda: 'oda', sogutma: 'sog', nozul: 'irak' }[b.dataset.gr]; if (p && b.getAttribute('aria-expanded') === 'true') secim(p); }
    if (b.dataset.bolum) { location.hash = '#sonuc'; gorYaz(); if (GV.sonuc) GV.sonuc.sec(b.dataset.bolum); }
    if (b.dataset.an) ({ isil: () => { secim('sog'); alanSec('q'); }, yapi: () => secim('cid'), basarim: () => $('#alth [data-k=irtifa]').click(), cea: () => $('#ceak').scrollIntoView({ block: 'nearest' }), uyari: () => { const d = $('#uyk details'); if (d) d.open = true; $('#uyk').scrollIntoView({ block: 'nearest' }); } })[b.dataset.an](); });
  hapBagla($('#ah5'), alanSec); hapBagla($('#alth'), k => { W.alt = k; altYaz(); });
  let bt; const degisti = () => { clearTimeout(bt); bt = setTimeout(bayatYaz, 60); }; $('.sol').addEventListener('input', e => { if (e.isTrusted) { kirli = true; adYaz(); } degisti(); }); $('.sol').addEventListener('change', e => { if (e.isTrusted) { kirli = true; adYaz(); } degisti(); }); document.addEventListener('ui:form-degisti', degisti); document.addEventListener('ui:form-yazildi', () => { kirli = true; adYaz(); }); $('.sol').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('input')) { e.preventDefault(); hesapla(); } });
  const k = $('#s5'); k.addEventListener('pointermove', e => { const M = m && m.M; if (!M || !W.X || !M.ist.length) return; const x = (e.clientX - k.getBoundingClientRect().left - W.x0) / W.k; if (x < M.Lc) return; let b = 0, d = 1e9; M.ist.forEach((s, i) => { const q = Math.abs(s.x - x); if (q < d) { d = q; b = i; } }); istSec(b); });
  k.addEventListener('click', e => { const M = m && m.M; if (!M || !W.X) return; const x = (e.clientX - k.getBoundingClientRect().left - W.x0) / W.k; secim(x < 0 ? 'enj' : x < M.Lc ? 'oda' : Math.abs(x - M.xT) < 9 ? 'bogaz' : x < M.xT ? 'yak' : 'irak'); });
  let w0 = 0, h0 = 0; new ResizeObserver(() => { if (k.clientWidth === w0 && k.clientHeight === h0) return; w0 = k.clientWidth; h0 = k.clientHeight; s5Ciz(); if (W.alt === 'ist') altYaz(); }).observe(k);
  const gecis = O.gecisBagla(E); addEventListener('beforeunload', e => { if (kirli && !gecis()) { e.preventDefault(); e.returnValue = ''; } }); addEventListener('pagehide', () => { bayatYaz(); const bayat = E.classList.contains('bayat'); O.sakla('liquid', proje, kirli, belgeKur(proje || ''), { hesapli: !!m, bayat, anlik: bayat ? sonAnlik : null }); });
  window.I18N.onChange(() => { const u = $('.ust'), t = document.createElement('template'); t.innerHTML = ust(); u.replaceWith(t.content.firstElementChild); armaCiz(arma); if (m) m = modelKur(m.y, m.govde, m.plan); F.dilDegisti(); for (const k in GV) { const g = GV[k], q = g.kay || (g.k && g.k.kay); if (q) SAHNE.cikar(q); delete GV[k]; } ['#gCad', '#gAtes', '#gSonuc'].forEach(k => { const e = $(k), y = e.cloneNode(false); e.replaceWith(y); }); hepsi(); });
  addEventListener('hashchange', gorYaz);
  const ad = new URLSearchParams(location.search).get('project'); if (!await oturumdan(ad) && ad) await projeYukle(ad); { const d = await import('./analiz/devir.js').then(m => m.uygulamayiAl('liquid', ad)).catch(() => null); if (d) { F.alanlariYaz(Object.assign(F.alanlariOku(), Object.fromEntries(Object.entries(d).map(([k, v]) => [k, v === null ? '' : v])))); if (Object.keys(d).length) { kirli = true; adYaz(); } hesapla(); } } document.documentElement.dataset.hazir = '1';
  /* CAD katmanının ilk yüklenişi ~6 s sürer; form doldurulurken arkada açılsın (boş gövde: plan kurulmaz) */
  setTimeout(() => { if (!m && !calisiyor) fetch('/api/ui/cad-plan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"motor_type":"liquid","results":{}}' }).catch(() => {}); }, 1500);
}
import('./ai/ai.js');   /* yapay zekâ paneli: üst çubuktaki düğme ve sağdan açılan panel */
