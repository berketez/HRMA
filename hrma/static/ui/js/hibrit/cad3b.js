/* 3B model ve Ateşleme: ortak bileşenlerin hibrit karşılıkları.
   Ortak Cad ve Ates sınıfları motor kaydını sivi_veri.js'ten kurar; burada
   yalnız kayıt kaynağı değişir (yama önerisi: V310/arayuz-hibrit/YAMALAR.md).
   Ateşlemenin ikinci kipi "Yanma": kesik motor, yanıtın zaman serisiyle. */
import { $, $$, T, TF, RAD, sakin, nf, esc, say, hap, hapBagla } from '../cekirdek.js';
import { R3, SAHNE } from '../sahne.js';
import { Motor, Bakis, isikKur, mlzAnahtar } from '../motor.js';
import { Cad, doldur } from '../cad.js';
import { tamGiydir } from '../montaj.js';
import { Ates } from '../ates.js';
import { grafik } from '../grafik.js';
import { motorKaydi, modelKur, sayi, rampa } from './veri.js';
import { portYaz, webAni, astarlar } from './tane.js';
import * as F from './form.js';
import { gonder } from './ek.js';
import { CamTank } from './tank3b.js';
const THREE = window.THREE;

/* Isı haritası: gaz tarafı ısı akısı. Boğaz ve oda değeri yanıtın Bartz çözümü
   (heat_transfer_analysis.gas_side_analysis), nozul boyunca dağılım Bartz'ın
   alan oranı üssü q ∝ (A_t/A)^0,9 (eski 3B güvertenin bağıntısı). Yakıt yüzü
   boyanmaz: orada ısı akısı bu bağıntıdan gelmez. */
export function isiHaritasi(m) {
  const g = 'heat_transfer_analysis.gas_side_analysis.', qT = sayi(m.m, g + 'throat_heat_flux'), qC = sayi(m.m, g + 'chamber_heat_flux'), K = m.K; if (!K || qT == null || qC == null || !(qT > 0) || !(qC > 0)) return null;
  const q = x => x < K.xg ? qC : qT * (K.Rt / Math.max(K.r(x), K.Rt)) ** 1.8, xs = Array.from({ length: 200 }, (_, i) => K.xg + (K.L - K.xg) * i / 199), min = Math.min(qC, ...xs.map(q)), max = Math.max(qT, qC), t = v => (Math.log(v) - Math.log(min)) / (Math.log(max) - Math.log(min) || 1);
  return { q, min, max, renk: x => rampa('sicak', t(q(x))), ic: sayi(m.m, 'heat_transfer_analysis.wall_analysis.inner_temperature'), dis: sayi(m.m, 'heat_transfer_analysis.wall_analysis.outer_temperature'), ref: sayi(m.m, g + 'reference_wall_temperature') };
}
/* nozulun gaza bakan yüzü: CAD planının iç konturunda duran ve içe bakan köşeler */
function nozulIcYuz(motor, K) { const p = motor.parca.find(q => q.ad === 'nozzle_housing'), g = p && p.mesh.geometry; if (!g) return; const v = g.getAttribute('position'), n = g.getAttribute('normal'), s = g.getAttribute('aS'); for (let i = 0; i < v.count; i++) { const y = v.getY(i), z = v.getZ(i), r = Math.hypot(y, z) || 1; if ((n.getY(i) * y + n.getZ(i) * z) / r < -.2 && Math.abs(r - K.r(v.getX(i))) < K.t * .4) s.setX(i, 1); } s.needsUpdate = true; }
/* ikinci seçenek: yanıtın sıcaklık istasyonları (nozzle_flow_quasi1d.stations.temperature_K) */
export const sicaklikHaritasi = m => { const A = m.ALAN && m.ALAN.T; return A ? { min: A.min, max: A.max, renk: x => A.renk(A.deger(x)) } : null; };
const akiYaz = v => v >= 1e6 ? nf(v / 1e6, 2) + ' MW/m²' : nf(v / 1e3) + ' kW/m²';
export class HibritCad extends Cad {
  constructor(E) {
    super(E); this.isiAcik = false; const h = document.createElement('div'), l = document.createElement('div'), p = document.createElement('div'); h.className = 'hap cda'; h.setAttribute('role', 'group'); h.setAttribute('aria-label', T('ui.h.cd.araclar'));
    h.innerHTML = `<button data-h="isi" aria-pressed="false">${esc(T('ui.h.cd.isi'))}</button><button data-h="tasarim" aria-pressed="false">${esc(T('ui.h.cd.tasarim'))}</button>`; $('.alt3', E).append(h); l.className = 'isig'; l.hidden = true; p.className = 'tkip'; p.hidden = true; $('.gor3', E).append(l, p); this.isiE = l; this.tasE = p; this.hB = h;
    h.addEventListener('click', e => { const b = e.target.closest('[data-h]'); if (!b) return; if (b.dataset.h === 'isi') this.isi(!this.isiAcik); else this.tasarim(this.tasE.hidden); });
  }
  dugmeler() { const q = this.m && (isiHaritasi(this.m) || sicaklikHaritasi(this.m)), a = $('[data-h=isi]', this.hB), b = $('[data-h=tasarim]', this.hB); a.disabled = !q; a.title = q ? '' : T(this.m ? 'ui.h.cd.isiYok' : 'ui.henuzHesapYok'); b.disabled = !this.m; a.setAttribute('aria-pressed', this.isiAcik); b.setAttribute('aria-pressed', !this.tasE.hidden); }
  isi(ac) {
    const m = this.m, h = m ? { aki: isiHaritasi(m), T: sicaklikHaritasi(m) } : {}, k = this.motor, L = this.isiE; let tur = h[this.isiTur] ? this.isiTur : h.aki ? 'aki' : 'T'; const q = h[tur]; ac = ac && !!q; this.isiAcik = ac; L.hidden = !ac;
    if (k) { if (ac && !k.astarli) { astarlar(k); nozulIcYuz(k, m.K); k.astarli = 1; } const t = k.parca.find(p => p.ad === 'fuel_grain'), a = t && t.mesh.geometry.getAttribute('aS'); if (a) { if (!t.sicak) t.sicak = a.array.slice(); a.array.set(ac && tur === 'aki' ? new Float32Array(a.array.length) : t.sicak); a.needsUpdate = true; } k.alan(ac ? q.renk : null); }
    if (ac) {
      L.dataset.tur = tur; L.innerHTML = '<div class="hap" role="group"></div><i></i><div class="uc"><span data-min></span><span data-max></span></div><p></p><p></p>'; const hp = $('.hap', L), p = $$('p', L); hp.setAttribute('aria-label', T('ui.h.cd.isi'));
      [['aki', 'ui.h.cd.isiAki'], ['T', 'ui.h.cd.isiT']].filter(x => h[x[0]]).forEach(([k2, ad]) => { const b = document.createElement('button'); b.type = 'button'; b.dataset.tur = k2; b.textContent = T(ad); b.setAttribute('aria-pressed', k2 === tur); b.onclick = () => { this.isiTur = k2; this.isi(true); }; hp.append(b); });
      const yz = tur === 'aki' ? akiYaz : v => nf(v) + ' K'; $('[data-min]', L).textContent = yz(q.min); $('[data-max]', L).textContent = yz(q.max); $('i', L).style.background = `linear-gradient(90deg,${[0, .2, .4, .6, .8, 1].map(t => `rgb(${rampa('sicak', t).map(Math.round).join(',')})`).join(',')})`;
      if (tur === 'aki') { p[0].textContent = q.ref != null ? TF('ui.h.cd.ref', { v: nf(q.ref) }) : ''; p[1].textContent = q.ic != null && q.dis != null ? TF('ui.h.cd.cidar', { a: nf(q.ic), b: nf(q.dis) }) : ''; } else p[0].textContent = T('ui.h.cd.isiTNot');
    }
    this.dugmeler(); this.ciz();
  }
  /* Tasarım kipi: üç kaydırak → /api/quick-geometry → 3B önizleme; çözücü
     kabul ederse değer forma yazılır (eski güvertenin kuralı, formaYazDesign) */
  tasarim(ac) {
    const m = this.m; this.tasE.hidden = !ac || !m; this.dugmeler(); if (this.tasE.hidden) return; const g = F.govde(), D = m.dc, E0 = m.eps, L0 = say(g.l_star) ? g.l_star : 1; if (!(D > 0) || !(E0 > 0)) { this.tasE.textContent = T('ui.d.yok'); return; } const sk = (v, a, b) => Math.min(Math.max(v, a), b);
    const S = [['chamber_diameter_input', 'ui.ha.chamber_diameter_input', D * .6, D * 1.4, D, 1, ' mm'], ['l_star', 'ui.ha.l_star', .4, 3, sk(L0, .4, 3), 2, ' m'], ['expansion_ratio', 'ui.ha.expansion_ratio', 2, 30, sk(E0, 2, 30), 1, '']];
    this.tasE.innerHTML = S.map(([k, a], i) => `<label class="sur"><div><span>${esc(T(a))}</span><b></b></div><input class="kaydir" type="range" min="0" max="1000" data-i="${i}" id="tk_${k}"></label>`).join('') + '<p role="status"></p>'; const r = $$('input', this.tasE), d = $('p', this.tasE), deger = i => S[i][2] + (S[i][3] - S[i][2]) * r[i].value / 1000, yaz = () => r.forEach((e, i) => { doldur(e); $('b', e.closest('label')).textContent = nf(deger(i), S[i][5]) + S[i][6]; });
    r.forEach((e, i) => { e.value = Math.round((S[i][4] - S[i][2]) / (S[i][3] - S[i][2]) * 1000); }); yaz(); d.textContent = T('ui.h.cd.tasNot'); const oynadi = new Set(); /* dokunulmayan ölçü formdaki gibi kalır: hesaplanan çapı sabit girdi diye göndermek çözücüyü boşuna reddettirir */ let z = 0, mesgul = false, tekrar = false;
    const iste = async () => { if (mesgul) { tekrar = true; return; } mesgul = true; d.className = ''; d.textContent = T('ui.hesaplaniyor'); try { const v = Object.fromEntries(S.map(([k], i) => [k, deger(i)]).filter((_, i) => oynadi.has(i))), b = Object.assign({}, F.govde(), v), y = await gonder('/api/quick-geometry', JSON.stringify(b)); if (!y.motor) throw new Error(T('ui.d.yok')); Object.entries(v).forEach(([k, x]) => window.formaYazDesign(k, x)); document.dispatchEvent(new CustomEvent('ui:form-yazildi')); document.dispatchEvent(new CustomEvent('ui:form-degisti'));
      const plan = await gonder('/api/ui/cad-plan', JSON.stringify({ motor_type: 'hybrid', results: Object.assign({ fuel_type: b.fuel_type }, y.motor) })); if (this.tasE.hidden || !this.E.isConnected) return; const on = modelKur({ motor: y.motor }, b, plan), ac2 = this.isiAcik; this.goster(on); if (ac2) this.isi(true); d.textContent = TF('ui.h.cd.onizleme', { f: nf(y.motor.thrust), i: nf(y.motor.isp, 1) }); } catch (e) { d.className = 'hata'; d.textContent = String(e.message || e); } finally { mesgul = false; if (tekrar) { tekrar = false; iste(); } } };
    r.forEach((e, i) => { e.oninput = () => { oynadi.add(i); yaz(); clearTimeout(z); z = setTimeout(iste, 450); }; });
  }
  yukle(m) { if (this.asil === m && this.asil !== undefined) return; this.asil = m; this.tasE.hidden = true; const a = this.isiAcik; this.goster(m); this.isi(a); }
  goster(m) {
    if (this.m === m) return; this.m = m; const k = motorKaydi(m); this.secili = null;
    if (this.motor) { this.sahne.remove(this.motor.grup); this.motor.grup.traverse(n => { if (n.geometry) n.geometry.dispose(); }); this.motor = null; }
    this.liste = k ? k.parcalar.map(p => ({ ad: p.name, id: p.id, mk: mlzAnahtar(p), veri: p, g: 1 })) : [];
    if (k && !R3.yok) { const q = this.motor = new Motor(k); q.kenarli = true; if (m.K.tane && m.K.tane.duzen) portYaz(q, m.K.tane, null); this.sahne.add(q.grup); if (this.isik) this.sahne.remove(this.isik); this.isik = isikKur(this.sahne, q, { ana: 1, sol: (q.x1 - q.x0) * 1.1 }); this.zemin(); q.ates(0, 0, 0); q.pt = null; q.patlat(this.pt); q.d = NaN; this.kesUyg(); q.kip(this.kip); this.sigdir(); }
    this.agac(); this.sag(); this.ciz();
  }
  sag() { super.sag(); if (this.m && this.liste.length && !this.secili) $('#csag h3', this.E).textContent = T('ui.hibrit'); }
}

const OYNAT = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 2.5v11l9-5.5Z" fill="currentColor"/></svg>', DUR = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.5h3v11H4ZM9 2.5h3v11H9Z" fill="currentColor"/></svg>';
const HIZ = [1, 2, 4, .5];
export const zamanCubugu = (id, etk, hiz = false) => `<button class="dugme-k zoy" type="button" data-oynat aria-label="${esc(T('ui.h.oynat'))}">${OYNAT}</button><input class="kaydir" type="range" id="${id}" min="0" max="1" step="1" value="0" aria-label="${esc(etk)}"><output></output>${hiz ? `<button class="zoh" type="button" data-hiz title="${esc(T('ui.h.oynatHizi'))}" aria-label="${esc(T('ui.h.oynatHizi'))}">1×</button>` : ''}`;
/* Zaman sürgüsü: her durak yanıtın bir örneğidir (ara değer yok). Oynatma gerçek zamandadır; hız düğmesi yalnız gösterimi hızlandırır. */
export class ZamanSurgusu {
  constructor(kap, Z, onSec) { this.k = kap; this.Z = Z; this.f = onSec; this.i = 0; this.r = $('input', kap); this.b = $('[data-oynat]', kap); this.o = $('output', kap); this.r.max = Z.t.length - 1; this.r.oninput = () => { this.dur(); this.sec(+this.r.value); }; this.b.onclick = () => this.oyna ? this.dur() : this.baslat(); this.kat = 1; const h = $('[data-hiz]', kap); if (h) { h.textContent = '1×'; h.onclick = () => { this.kat = HIZ[(HIZ.indexOf(this.kat) + 1) % HIZ.length]; h.textContent = nf(this.kat, this.kat % 1 ? 1 : 0) + '×'; if (this.oyna) this.baslat(); }; } this.sec(0); }
  sec(i) { this.i = Math.max(0, Math.min(this.Z.t.length - 1, i)); this.r.value = this.i; doldur(this.r); const t = nf(this.Z.t[this.i], 2) + ' s'; this.o.textContent = t; this.r.setAttribute('aria-valuetext', t); this.f(this.i); }
  baslat() { if (this.i >= this.Z.t.length - 1) this.sec(0); this.oyna = true; this.b.innerHTML = DUR; this.b.setAttribute('aria-label', T('ui.h.durdur')); const no = this.kosu = (this.kosu || 0) + 1, t0 = performance.now(), z0 = this.Z.t[this.i]; const a = t => { if (!this.oyna || this.kosu !== no || !this.k.isConnected) return; const z = z0 + (t - t0) / 1000 * this.kat; let i = this.i; while (i < this.Z.t.length - 1 && this.Z.t[i + 1] <= z) i++; if (i !== this.i) this.sec(i); if (i >= this.Z.t.length - 1) return this.dur(); requestAnimationFrame(a); }; requestAnimationFrame(a); }
  dur() { this.oyna = false; this.b.innerHTML = OYNAT; this.b.setAttribute('aria-label', T('ui.h.oynat')); }
}

export class HibritAtes extends Ates {
  constructor(E) {
    super(E); this.kip = 'irtifa'; const c = $('.cerceve', E), s = document.createElement('div'); s.className = 'solb'; c.append(s); this.sb = s; const u = document.createElement('div'); u.className = 'ucg yng'; u.hidden = true;
    u.innerHTML = `<div class="atesk"><div class="ates"><div class="ustu"><div class="irt"><span>${esc(T('ui.h.yanmaAni'))}</span><output data-t></output></div></div><div class="zcb">${zamanCubugu('yzaman', T('ui.h.yanmaAni'), true)}</div><div class="hal"><b data-yhal></b></div><dl class="deger" data-yd></dl><p class="not1">${esc(T('ui.h.yanmaNot'))}</p></div></div><div class="ikig"><figure><h3></h3><div class="oku"></div><div data-y="0"></div></figure><figure><h3></h3><div class="oku"></div><div data-y="1"></div></figure></div>`; $('.ucg', E).after(u); this.yu = u;
  }
  kipYaz(k) { this.kip = k; this.san = ''; if (this.sv) this.sv.innerHTML = ''; $('.ucg:not(.yng)', this.E).hidden = k === 'yanma'; this.yu.hidden = k !== 'yanma'; $('.anlat>p', this.E).textContent = T(k !== 'yanma' ? 'ui.at.ne' : this.hm && this.hm.Z && this.hm.Z.pt ? 'ui.h.yanmaNe' : 'ui.h.yanmaNeReg'); $$('.solb button', this.E).forEach(b => b.setAttribute('aria-pressed', b.dataset.k === k)); if (this.zs) this.zs.dur(); if (this.hm) this.kur(); }
  yukle(m) {
    if (this.hm === m) return; this.hm = m; const k = motorKaydi(m); if (this.motor) this.motor.grup.traverse(n => { if (n.geometry) n.geometry.dispose(); }); this.motor = null; this.kayit = k;
    this.sat = m ? m.irtifa.map(a => ({ altitude: a.altitude, pressure: a.pressure, thrust: a.thrust, specific_impulse: a.isp })) : []; const v = !!(m && m.cikis && this.sat.length > 1 && (k || R3.yok)), Z = m && m.Z; $('#atBos', this.E).hidden = v;
    ['.ucg', '.anlat', '.solb'].forEach(q => $$(q, this.E).forEach(e => { e.style.visibility = v ? '' : 'hidden'; })); if (!v) { $('#atBos', this.E).innerHTML = `<b>${esc(T(m ? 'ui.verilmedi' : 'ui.henuzHesapYok'))}</b><span>${esc(T(m ? 'ui.at.yok' : 'ui.henuzHesapNot'))}</span>`; if (this.kay) this.kay.kirli = true; return; }
    this.m = { cikis: m.cikis, SERI: { irtifa: { x: this.sat.map(a => a.altitude / 1000), itki: this.sat.map(a => say(a.thrust) ? a.thrust / 1000 : null), isp: this.sat.map(a => say(a.specific_impulse) ? a.specific_impulse : null) } } };
    this.ust = Math.min(100, this.sat[this.sat.length - 1].altitude / 1000); const d = [0, 5, 10, 20, 50, 100].filter(q => q <= this.ust); $('.skala', this.E).innerHTML = d.map((q, i) => `<i style="left:${Math.sqrt(q / this.ust) * 100}%">${q}${i === d.length - 1 ? ' km' : ''}</i>`).join('');
    this.sb.innerHTML = Z && Z.pc ? hap({ irtifa: T('ui.irtifa'), yanma: T('ui.h.yanma') }, this.kip, T('ui.h.atesKip')) : ''; if (this.sb.firstChild) hapBagla(this.sb.firstChild, a => this.kipYaz(a)); else this.kip = 'irtifa'; if (this.zs) { this.zs.dur(); this.zs = null; } this.kipYaz(this.kip);
  }
  /* seçili kipin sahnesi: irtifada bütün motor, yanmada z = 0 kesiti */
  kur() {
    const m = this.hm, k = this.kayit, y = this.kip === 'yanma'; if (this.motor) this.motor.grup.traverse(n => { if (n.geometry) n.geometry.dispose(); }); this.motor = null; if (this.tank3) this.tank3.birak(); this.tank3 = null; this.sy = this.sp = 0;
    if (k && !R3.yok) { this.sahne = new THREE.Scene(); const q = this.motor = new Motor(k, { tarama: y ? .7 : .5 }); if (!y) tamGiydir(q, k.parcalar); this.sahne.add(q.grup); isikKur(this.sahne, q, y ? { ana: .95 } : {}); q.patlat(0); if (y) { q.gazTam = q.xg; q.kes(0); q.jet.icGuc = .2; q.jet.icT = .38; q.ort.uKorG.value = .02; const g = m.K.tane; q.jet.ic.r = x => g && this.port && x >= g.a && x <= g.b ? (g.duzen ? Math.max(.01, (g.duzen.dimensions.center_diameter_mm || 0) / 2 + (this.web && this.web.center || 0)) : this.port / 2) : q.icR(x); } const tz = m.Z; if (y && tz && tz.tankBoy && tz.tankCap && tz.duzey) { this.tank3 = new CamTank(tz.tankBoy * 1000, tz.tankCap * 1000, q.x0, q.R + 46 + tz.tankCap * 500); this.sahne.add(this.tank3.grup); } this.g = this.genS = 0; R3.r.shadowMap.needsUpdate = true; }
    this.atesle(true); if (!y) { this.r.value = 0; doldur(this.r); this.irtifa(0); this.graf(); return; }
    this.ayrik = false; const Z = m.Z, on = i => { this.zs.dur(); this.zs.sec(i); }, g = [[Z.F, 'ui.s.itkiN', '#ffa63d', 0, 'N', 'ui.itki'], [Z.pt || Z.of, Z.pt ? 'ui.h.tankP' : 'ui.s.of', '#4fdcf0', Z.pt ? 1 : 2, Z.pt ? 'bar' : '', Z.pt ? 'ui.h.tankPKisa' : 'ui.karisim']];
    this.zs = new ZamanSurgusu($('.zcb', this.yu), Z, i => this.an(i)); $$('.ikig figure', this.yu).forEach((f, i) => { const [s, ad, r, dd, b, bas] = g[i]; $('h3', f).textContent = T(bas); if (!s) { f.hidden = true; return; } grafik($('[data-y]', f), { x: Z.t, y: s, xl: T('ui.h.sure'), yl: T(ad), h: 176, renk: r, okuEl: $('.oku', f), sec: 0, oku: j => `${nf(Z.t[j], 2)} <span>s</span>  ${nf(s[j], dd)} <span>${b}</span>`, onSec: on }); });
  }
  an(i) {
    const Z = this.hm.Z, q = this.motor, v = k => Z[k] ? Z[k][i] : null, son = i === Z.t.length - 1; this.i = i; this.port = v('port'); this.pa = say(this.hm.m.design_ambient && this.hm.m.design_ambient.pressure_bar) ? this.hm.m.design_ambient.pressure_bar : this.sat[0].pressure;
    this.web = webAni(Z, i); if (q) { portYaz(q, this.hm.K.tane, this.port, this.web); q.jet.icYaz(); q.jet.ayar(this.pa, v('pc') / Z.pc[0]); if (this.tank3 && v('duzey') != null) this.tank3.duzey(v('duzey') / Z.tankBoy); this.kay.kirli = true; } $('[data-t]', this.yu).innerHTML = `${nf(Z.t[i], 2)}<small>s</small>`; $('[data-yhal]', this.yu).textContent = son ? T(Z.son === 'oxidizer_depleted' ? 'ui.h.sonOks' : 'ui.h.sonAdim') : T('ui.h.yanmaSuruyor');
    $('[data-yd]', this.yu).innerHTML = [['ui.itki', nf(v('F'), 0) + ' N'], ['ui.odaBasinci', nf(v('pc'), 1) + ' bar'], [this.hm.K && this.hm.K.tane && this.hm.K.tane.duzen ? 'ui.h.portHid' : 'ui.h.port', nf(v('port'), 2) + ' mm'], ['O/F', nf(v('of'), 2)], v('sivi') == null ? null : ['ui.h.sivi', nf(v('sivi'), 2) + ' kg']].filter(Boolean).map(a => `<div><dt>${esc(a[0] === 'O/F' ? a[0] : T(a[0]))}</dt><dd>${esc(a[1])}</dd></div>`).join(''); $$('.graf', this.yu).forEach(g => g._izle && g._izle(i));
  }
  /* ortak Ates.kare ile aynı ateş; kadraj motorun boyu + jetin boyuna göre (hibrit motor uzun ve incedir) */
  kareIrtifa(dt, W, H) {
    const m = this.motor, hd = this.acik && !this.ayrik ? 1 : 0; if (sakin.matches) this.g = hd; else { this.g += (hd - this.g) * (1 - Math.exp(-dt / (hd ? .11 : .16))); if (Math.abs(this.g - hd) < .002) this.g = hd; this.on = Math.min(1, this.on + dt / .32); }
    const j = m.jet, o = W / H, boy = m.x1 - m.x0; this.genS += (j.gen - this.genS) * (sakin.matches ? 1 : 1 - Math.exp(-dt / .25)); m.ates(this.g, dt, this.on); const g = this.genS, u = boy * 1.12 + j.d.de * 15 * (1 + .55 * g), b = { yaw: 17 * RAD + this.sy, pitch: 5 * RAD + this.sp, uzak: u / (2 * Math.tan(10 * RAD) * Math.min(o, 3)) * .98, hx: m.x0 + u * .47, hy: 0, hz: 0, fov: 20, sx: 0, sy: 0 };
    if (!this.b) this.b = new Bakis(b); else Object.assign(this.b, b); R3.ciz({ sahne: this.sahne, kam: this.b.kam(W, H), jet: j, poz: 1 + .55 * g, bloom: .55 });
  }
  /* tankın ve motorun yazıları; besleme hattının yolu hesaplanmadığı için kesik çizgidir */
  sema(W, H, tk) {
    if (!this.sv) { this.sv = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); this.sv.setAttribute('class', 'ysema'); $('.sim-sahne', this.E).append(this.sv); } const m = this.motor, el = this.sv.parentNode, Z = this.hm.Z, i = this.i || 0, an = [W, H, el.clientWidth, i, this.sy, this.sp, this.hm.isp].join(); if (this.san === an) return; this.san = an; if (Math.abs(this.sy) + Math.abs(this.sp) > .12) { this.sv.innerHTML = ''; return; }
    const p = (x, y) => this.b2.iz(new THREE.Vector3(x, y, 0), el.clientWidth, el.clientHeight), a = p(m.x0, 0), c = p(m.x1, 0), k = (c[0] - a[0]) / (m.x1 - m.x0), f = v => v.toFixed(1), y = (x, yy, b, t, an) => `<text class="b" x="${f(x)}" y="${f(yy)}" text-anchor="${an || 'start'}">${esc(b)}</text><text x="${f(x)}" y="${f(yy + 17)}" text-anchor="${an || 'start'}">${esc(t)}</text>`, v = q => Z[q] ? Z[q][i] : null; let s = '';
    if (tk) { const t3 = this.tank3, u1 = p(t3.x + t3.L, t3.y), al = p(t3.x + t3.L, t3.y - t3.r)[1], us = p(t3.x, t3.y + t3.r)[1]; s += `<path d="M${f(u1[0])} ${f(u1[1])}h22V${f(al + 23 * k)}H${f(a[0] - 14)}V${f(a[1])}H${f(a[0])}" fill="none" stroke="#4fdcf0" stroke-width="2" stroke-dasharray="7 5" opacity=".8"/>`; const tx = u1[0] + 40; s += y(tx, us + 18, `${nf(v('pt'), 1)} bar`, T('ui.h.tankPKisa')) + y(tx, us + 62, `${nf(v('sivi'), 2)} kg`, T('ui.h.sivi')); if (v('Tt') != null) s += y(tx, us + 106, `${nf(v('Tt'), 1)} K`, T('ui.sicaklik')); }
    const g = this.hm.K.tane, al = p(m.x0, -m.R)[1] + 34; s += y(a[0], al, `${nf(v('pc'), 1)} bar`, T('ui.odaBasinci')); if (g && v('port') != null && (p((g.a + g.b) / 2, 0)[0] - a[0]) > 150) s += y(p((g.a + g.b) / 2, 0)[0], al, `Ø${nf(v('port'), 2)} mm`, T(g.duzen ? 'ui.h.portHid' : 'ui.h.port'), 'middle'); this.sv.innerHTML = s;
  }
  kare(dt, W, H) {
    const m = this.motor; if (!m) { R3.r.setRenderTarget(null); R3.r.clear(); return; } if (this.kip !== 'yanma') return this.kareIrtifa(dt, W, H);
    const h = this.acik ? 1 : 0; if (sakin.matches) this.g = h; else { this.g += (h - this.g) * (1 - Math.exp(-dt / .11)); if (Math.abs(this.g - h) < .002) this.g = h; } m.ates(this.g, dt, 1); const o = W / H, Z = this.hm.Z, tk = this.tank3 && innerWidth > 760 ? [Z.tankBoy * 1000, Z.tankCap * 1000] : null, u = Math.max((m.x1 - m.x0) * 1.62, tk ? Math.max(tk[0] * 1.3, (m.R * 2 + tk[1] + 46) * o * 1.34) : 0), b = { yaw: 5 * RAD + this.sy, pitch: 6 * RAD + this.sp, uzak: u / (2 * Math.tan(7 * RAD) * o) * 1.02, hx: m.x0 + u * .47, hy: tk ? (tk[1] + 46) / 2 + m.R * .1 : 0, hz: 0, fov: 14 }; if (this.tank3) this.tank3.grup.visible = !!tk; if (!this.b2) this.b2 = new Bakis(b); else Object.assign(this.b2, b); R3.ciz({ sahne: this.sahne, kam: this.b2.kam(W, H), jet: m.jet, bloom: .4 }); this.sema(W, H, tk);
  }
}
