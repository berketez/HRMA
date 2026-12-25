/* Ateşleme: hesaplanan motorun jeti, ortam irtifasıyla.
   Çıkış durumu (Me, pe, Ve, γ, T), ortam basıncı, itki ve Isp yanıtın irtifa
   satırlarındandır; satır aralarında itki ve Isp ortam basıncında doğrusaldır
   (F = Fv − pa·Ae). Jet sınırı ve şok aralığı jet.js bağıntılarından çizilir;
   parlaklık ve türbülans görseldir. */
import { $, $$, T, RAD, sakin, nf, esc, say } from './cekirdek.js';
import { bc } from './bicim.js';
import { R3, SAHNE } from './sahne.js';
import { Motor, Bakis, isikKur } from './motor.js';
import { jetDurumu, seriAra } from './jet.js';
import { grafik } from './grafik.js';
import { motorKaydi } from './sivi_veri.js';
import { doldur } from './cad.js';
import { tamGiydir } from './montaj.js';
const THREE = window.THREE, YUV = [0, 1, 5, 10, 15, 20, 30, 40, 50, 60, 70, 80, 90, 100];
const ust = u => '·10' + [...String(u)].reduce((a, c) => a + (c === '-' ? '⁻' : '⁰¹²³⁴⁵⁶⁷⁸⁹'[c]), '');
const paYaz = p => p >= .1 ? nf(p, 3) : p >= .001 ? nf(p, 4) : p > 0 ? (([m, u]) => nf(+m, 1) + ust(+u))(p.toExponential(1).split('e')) : '0', prYaz = p => p >= 20 ? nf(p) : nf(p, 2);
export class Ates {
  constructor(E) {
    this.E = E; this.h = 0; this.acik = true; this.g = this.on = 0; this.sy = this.sp = 0; E.classList.add('sim');
    E.innerHTML = `<div class="cerceve"><div class="sim-sahne" role="img" aria-label="${esc(T('ui.at.sahne'))}"></div></div><div class="ucg"><div class="atesk"><div class="ates"><div class="ustu"><div class="irt"><span>${esc(T('ui.at.ortam'))}</span><output data-h></output></div><button class="dug" data-a></button></div><input class="kaydir" type="range" min="0" max="1000" step="1" value="0" aria-label="${esc(T('ui.at.ortam'))}"><div class="skala" aria-hidden="true"></div><div class="hal"><b data-hal></b><span data-pp></span></div><dl class="deger"></dl><p class="not1"></p></div></div><div class="ikig">${['ui.at.itki', 'ui.at.isp'].map((k, i) => `<figure><h3>${esc(T(k))}</h3><div class="oku" data-ok="${i}"></div><div data-g="${i}"></div></figure>`).join('')}</div></div><div class="anlat"><p>${esc(T('ui.at.ne'))}</p><details class="yon"><summary>${esc(T('ui.at.yontemBas'))}</summary><p>${esc(T('ui.at.yontem'))}</p></details></div><div class="bosluk" id="atBos" hidden></div>`;
    this.el = $('.sim-sahne', E); this.r = $('input', E); this.r.oninput = () => { const km = (this.r.value / 1000) ** 2 * this.ust, y = YUV.find(q => q <= this.ust && Math.abs(Math.sqrt(q / this.ust) * 1000 - this.r.value) <= 4); doldur(this.r); this.irtifa((y == null ? km : y) * 1000); }; $('[data-a]', E).onclick = () => this.atesle(!this.acik); $('[data-a]', E).hidden = !!R3.yok;
    if (R3.yok) SAHNE.ekle({ el: this.el }); else { this.kay = SAHNE.ekle({ el: this.el, canli: () => !!this.motor && (this.acik ? !sakin.matches : this.g > .003), kare: (dt, t, W, H) => this.kare(dt, W, H) }); this.surukle(); }
  }
  yukle(m) {
    if (this.m === m) return; this.m = m; const k = m && motorKaydi(m); if (this.motor) this.motor.grup.traverse(n => { if (n.geometry) n.geometry.dispose(); }); this.motor = null;
    this.sat = m && Array.isArray(m.y.altitude_performance) ? m.y.altitude_performance.filter(a => a && say(a.altitude) && a.pressure > 0).sort((a, b) => a.altitude - b.altitude) : []; const var_ = !!(m && m.cikis && this.sat.length > 1 && (k || R3.yok)); $('#atBos', this.E).hidden = var_; ['.ucg', '.anlat'].forEach(q => { $(q, this.E).style.visibility = var_ ? '' : 'hidden'; }); if (!var_) { $('#atBos', this.E).innerHTML = `<b>${esc(T(m ? 'ui.verilmedi' : 'ui.henuzHesapYok'))}</b><span>${esc(T(m ? 'ui.at.yok' : 'ui.henuzHesapNot'))}</span>`; if (this.kay) this.kay.kirli = true; return; }
    this.ust = Math.min(100, this.sat[this.sat.length - 1].altitude / 1000); $('.skala', this.E).innerHTML = [0, 5, 10, 20, 50, 100].filter(q => q <= this.ust).map(q => `<i style="left:${Math.sqrt(q / this.ust) * 100}%">${q}${q === 100 ? ' km' : ''}</i>`).join('');
    if (k && !R3.yok) { this.sahne = new THREE.Scene(); this.motor = tamGiydir(new Motor(k, { tarama: .5 }), k.parcalar); this.sahne.add(this.motor.grup); isikKur(this.sahne, this.motor); this.g = this.genS = 0; R3.r.shadowMap.needsUpdate = true; } this.r.value = 0; doldur(this.r); this.atesle(true); this.irtifa(0); this.graf();
  }
  basinc(h) { const s = this.sat; let i = 1; while (i < s.length - 1 && s[i].altitude < h) i++; const a = s[i - 1], b = s[i], f = Math.max(0, Math.min(1, (h - a.altitude) / (b.altitude - a.altitude))); return Math.exp(Math.log(a.pressure) + (Math.log(b.pressure) - Math.log(a.pressure)) * f); }
  /* itki / Isp: yalnız iki komşu satırı da yayımlanmış aralıkta */
  deger(pa, k) { const s = this.sat; let i = 1; while (i < s.length - 1 && s[i].pressure > pa) i++; const a = s[i - 1], b = s[i]; return say(a[k]) && say(b[k]) ? a[k] + (b[k] - a[k]) * Math.max(0, Math.min(1, (a.pressure - pa) / (a.pressure - b.pressure))) : null; }
  irtifa(h) {
    this.h = h; const pa = this.basinc(h), d = this.d = jetDurumu(Object.assign({}, this.m.cikis, { pa })), E = this.E; if (this.motor) { this.motor.jet.ayar(pa); this.kay.kirli = true; } const F = this.deger(pa, 'thrust'), I = this.deger(pa, 'specific_impulse'), L = d.L, a = this.ayrik = F == null; /* itki yayımlanmayan irtifada nozul akışı ayrıktır (yanıtın ölçütü); bitişik jet çizilmez */
    $('[data-h]', E).innerHTML = `${nf(h / 1000, h < 2e4 ? 1 : 0)}<small>km</small>`; $('[data-hal]', E).textContent = T(a ? 'ui.at.ayrik' : 'ui.at.' + d.hal); $('[data-pp]', E).textContent = `pa ${paYaz(pa)} bar, pe/pa ${prYaz(d.pr)}`;
    $('.deger', E).innerHTML = [['cikisMach', nf(d.me, 2)], ['jetMach', a ? '–' : nf(d.mj, 2)], ['sok', a ? '–' : d.elmas < .08 ? T('ui.at.sokEsit') : d.pr > 100 ? T('ui.at.bagintiDisi') : (d.pr > 2 ? '~' : '') + (L >= 1000 ? nf(L / 1000, 2) + ' m' : nf(L) + ' mm')], ['itkiD', F == null ? '–' : bc('kN', F / 1000, 'kN')], ['ispD', I == null ? '–' : nf(I, 1) + ' s']].map(a => `<div><dt>${esc(T('ui.at.' + a[0]))}</dt><dd>${esc(a[1])}</dd></div>`).join('');
    $('.not1', E).textContent = a ? T('ui.at.notAyrik') : T('ui.at.not') + (this.m.cikis.not ? ' ' + this.m.cikis.not : '') + (d.pr > 2 ? ' ' + T('ui.at.notSok') : '') + (d.yariHam > 40 ? ' ' + T('ui.at.notAci') : ''); if (this.X) { let b = 0; this.X.forEach((x, i) => { if (Math.abs(x - h / 1000) < Math.abs(this.X[b] - h / 1000)) b = i; }); $$('.graf', E).forEach(g => g._izle && g._izle(b)); }
  }
  /* seri: çalışma alanındaki irtifa serisiyle aynı noktalar (sivi_veri.js seriler) */
  graf() { const q = this.m.SERI.irtifa, sec = q.x.map((x, i) => i).filter(i => q.x[i] <= this.ust), X = this.X = sec.map(i => q.x[i]), g = $$('[data-g]', this.E), o = $$('[data-ok]', this.E), on = i => { this.r.value = Math.sqrt(X[i] / this.ust) * 1000; doldur(this.r); this.irtifa(X[i] * 1000); };
    [[q.itki, T('ui.s.itki'), '#ffa63d', 2, 'kN'], [q.isp, T('ui.s.isp'), '#eef3f5', 1, 's']].forEach(([l, yl, renk, d, b], i) => { const y = l && sec.map(k => l[k]); if (!y || y.filter(v => v != null).length < 2) { g[i].className = 'gbos'; g[i].textContent = T('ui.seriYok'); return; } grafik(g[i], { x: X, y, xl: T('ui.s.irtifa'), yl, h: 176, renk, okuEl: o[i], sec: 0, oku: j => `${nf(X[j], 1)} <span>km</span>  ${y[j] == null ? esc(T('ui.verilmedi')) : nf(y[j], d) + ` <span>${b}</span>`}`, onSec: on }); }); }
  atesle(a) { this.acik = a; const b = $('[data-a]', this.E); b.textContent = T(a ? 'ui.at.kapat' : 'ui.at.atesle'); b.classList.toggle('ana', !a); if (sakin.matches) { this.g = a ? 1 : 0; this.on = 1; } else if (a) this.on = 0; if (this.kay) this.kay.kirli = true; }
  surukle() { const e = this.el; e.style.touchAction = 'pan-y'; let b = null; e.addEventListener('pointerdown', v => { b = [v.clientX, v.clientY, this.sy, this.sp]; e.setPointerCapture(v.pointerId); }); e.addEventListener('pointermove', v => { if (!b) return; this.sy = Math.max(-1.3, Math.min(.9, b[2] - (v.clientX - b[0]) * .004)); this.sp = Math.max(-.7, Math.min(.9, b[3] + (v.clientY - b[1]) * .004)); this.kay.kirli = true; }); const s = () => { b = null; }; e.addEventListener('pointerup', s); e.addEventListener('pointercancel', s); }
  kare(dt, W, H) {
    const m = this.motor; if (!m) { R3.r.setRenderTarget(null); R3.r.clear(); return; } const hd = this.acik && !this.ayrik ? 1 : 0; if (sakin.matches) this.g = hd; if (!sakin.matches) { this.g += (hd - this.g) * (1 - Math.exp(-dt / (hd ? .11 : .16))); if (Math.abs(this.g - hd) < .002) this.g = hd; this.on = Math.min(1, this.on + dt / .32); }
    const j = m.jet, o = W / H; this.genS = this.genS + (j.gen - this.genS) * (sakin.matches ? 1 : 1 - Math.exp(-dt / .25)); m.ates(this.g, dt, this.on); const g = this.genS, boy = m.x1 - m.x0, k = Math.max(boy / 598, m.R / 121); /* maketteki kadraj 598 mm × R 121 mm örnek motora göre; motorun boyuyla ölçeklenir */
    const b = { yaw: 21 * RAD + this.sy, pitch: 5 * RAD + this.sp, uzak: 2900 * k * (1 + .5 * g) * Math.max(1, 2.4 / o) ** .7, hx: m.x1 + (440 + 190 * g - (o < 1.6 ? 200 : 0)) * k, hy: 0, hz: 0, fov: 20, sx: 0, sy: 0 }; if (!this.b) this.b = new Bakis(b); else Object.assign(this.b, b); R3.ciz({ sahne: this.sahne, kam: this.b.kam(W, H), jet: j, poz: 1 + .55 * g, bloom: .55 });
  }
}
