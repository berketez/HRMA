/* 3B model ve Ateşleme görünümleri (katı).
   Ortak bileşenler sıvı motora bağlı iki noktada katıya uymuyor: motor kaydını
   sivi_veri.js kurar (tur: 'sivi') ve Ates ekranı zamanla değişen motoru
   bilmez. 3B model ortak sınıftan türetilir; ateşleme aynı Motor, jet ve sahne
   parçalarıyla burada kurulur. Ortak dosyalara önerilen yama kanıt dizinindedir. */
import { $, T, TF, RAD, sakin, nf, esc, say } from '../cekirdek.js';
import { R3, SAHNE } from '../sahne.js';
import { Motor, Bakis, isikKur, mlzAnahtar } from '../motor.js';
import { Cad, doldur } from '../cad.js';
import { tamGiydir } from '../montaj.js';
import { jetDurumu } from '../jet.js';
import { grafik } from '../grafik.js';
import { motorKaydi, ara, ornek, yol, barutAdi } from './veri.js';
const THREE = window.THREE;

/* plan adı → ekran adı: segment sayısı motora göre değişir, sözlüğe çalışma anında yazılır */
export function segmentAdlari(plan) {
  const l = plan.parts.map(p => /^grain_segment_(\d+)_of_(\d+)$/.exec(p.name)).filter(Boolean);
  if (!l.length) return;
  const d = {};
  for (const dil of ['en', 'tr']) d[dil] = Object.fromEntries(l.map(m => ['ui.m.' + m[0], dil === 'tr' ? `Tane ${m[1]}/${m[2]}` : `Grain segment ${m[1]}/${m[2]}`]));
  window.I18N.register(d, 'kati/segment');
}
const sira = p => ({ closure: 0, propellant: 1, thermal: 2, case: 3, nozzle_housing: 4 })[p.rol] ?? 5;
/* patlatma sırası parça rolünden: ortak sıra listesi yalnız üç segmentli BATES'i bilir */
function patlat(t) {
  if (this.pt === t) return;
  this.pt = t;
  const S = this.parca.filter(p => p.goster).sort((a, b) => sira(a) - sira(b) || a.x0 - b.x0 || b.r1 - a.r1), bos = this.R * .55;
  this.parca.forEach(p => { p.yer = null; });
  let x = 0, a = 1e9, b = -1e9;
  S.forEach(p => { p.yer = x - p.x0; x += p.x1 - p.x0 + bos; });
  const orta = (this.x0 + this.x1) / 2 - (x - bos) / 2;
  this.parca.forEach(p => { p.kay = (p.yer == null ? 0 : p.yer + orta) * t; p.kok.position.x = p.kay; if (p.goster) { a = Math.min(a, p.x0 + p.kay); b = Math.max(b, p.x1 + p.kay); } });
  this.g0 = a; this.g1 = b; R3.r.shadowMap.needsUpdate = true;
}

export class KatiCad extends Cad {
  yukle(m) {                             /* Cad.yukle ile aynı adımlar; kayıt katı motorun */
    if (this.m === m) return;
    this.m = m; this.secili = null;
    const k = motorKaydi(m);
    if (this.motor) { this.sahne.remove(this.motor.grup); this.motor.grup.traverse(n => { if (n.geometry) n.geometry.dispose(); }); this.motor = null; }
    if (k) segmentAdlari(m.plan);
    this.liste = k ? k.parcalar.map(p => ({ ad: p.name, id: p.id, mk: mlzAnahtar(p), veri: Object.assign({}, p, p.role === 'propellant' && p.density_kg_m3 == null && say(m.y.density) ? { density_kg_m3: m.y.density, material_name: barutAdi(p.material && p.material.key) } : {}), g: 1 })) : [];   /* barutun yoğunluğu malzeme kaydında değil yanıttadır */
    if (k && !R3.yok) {
      const q = this.motor = new Motor(k);
      q.patlat = patlat; q.kenarli = true; this.sahne.add(q.grup);
      if (this.isik) this.sahne.remove(this.isik);
      this.isik = isikKur(this.sahne, q, { ana: 1, sol: (q.x1 - q.x0) * 1.1 });
      this.zemin(); q.ates(0, 0, 0); q.pt = null; q.patlat(this.pt); q.d = NaN; this.kesUyg(); q.kip(this.kip); this.sigdir();
    }
    this.agac(); this.sag(); this.ciz();
  }
  sag() {
    super.sag();
    const e = $('#csag', this.E), m = this.m;
    if (!m || !this.liste.length || this.secili) return;
    $('h3', e).textContent = T('ui.kati');
    /* plan, daire dışı portu ve uçtan yanan taneyi düz delikle çizer */
    if ((m.y.grain_design || {}).grain_type !== 'bates') { const p = document.createElement('p'); p.className = 'not1 vurgu'; p.textContent = T('ui.kt.planTane'); $('.dl', e).after(p); }
  }
}

/* ---------- Ateşleme: zaman ve ortam irtifası ---------- */
const YUV = [0, 1, 5, 10, 20, 30, 50, 100];
export class KatiAtes {
  constructor(E) {
    this.E = E; this.t = 0; this.h = 0; this.oyn = false; this.g = this.on = 0; this.sy = this.sp = 0; E.classList.add('sim', 'ksim');
    E.innerHTML = `<div class="cerceve"><div class="sim-sahne" role="img" aria-label="${esc(T('ui.at.sahne'))}"></div></div>
<div class="ucg"><div class="atesk"><div class="ates"><div class="ustu"><div class="irt"><span>${esc(T('ui.kt.zaman'))}</span><output data-t></output></div><button class="dug ana" data-a></button></div>
<input class="kaydir" data-zs type="range" min="0" max="1000" step="1" value="0" aria-label="${esc(T('ui.kt.zaman'))}"><div class="hal"><b data-hal></b><span data-pp></span></div><dl class="deger"></dl>
<label class="irtk"><span>${esc(T('ui.at.ortam'))} <output data-h></output></span><input class="kaydir" data-hs type="range" min="0" max="1000" step="1" value="0"></label><p class="not1"></p></div></div>
<div class="ikig">${['ui.kt.g.itki', 'ui.odaBasinci'].map((k, i) => `<figure><h3>${esc(T(k))}</h3><div class="oku" data-ok="${i}"></div><div data-g="${i}"></div></figure>`).join('')}</div></div>
<div class="anlat"><p>${esc(T('ui.kt.atNe'))}</p><details class="yon"><summary>${esc(T('ui.at.yontemBas'))}</summary><p>${esc(T('ui.kt.atYontem'))}</p></details></div><div class="bosluk" data-bos hidden></div>`;
    this.el = $('.sim-sahne', E); this.zs = $('[data-zs]', E); this.hs = $('[data-hs]', E);
    this.zs.oninput = () => { this.oyn = false; this.zaman(this.zs.value / 1000 * this.E1.tb); this.dugme(); };
    this.hs.oninput = () => { const v = this.hs.value / 1000, y = YUV.find(q => q <= this.ust && Math.abs(Math.sqrt(q / this.ust) * 1000 - this.hs.value) <= 5); this.h = y == null ? v * v * this.ust : y; this.yaz(); };
    $('[data-a]', E).onclick = () => { if (!this.oyn && this.t >= this.E1.tb) this.t = 0; this.oyn = !this.oyn; if (sakin.matches && this.oyn) { this.oyn = false; this.zaman(this.t < this.E1.tb / 2 ? this.E1.tb / 2 : 0); } this.dugme(); this.kirlet(); };
    if (R3.yok) SAHNE.ekle({ el: this.el }); else { this.kay = SAHNE.ekle({ el: this.el, canli: () => !!this.motor && !sakin.matches && (this.oyn || this.g > .003), kare: (dt, t, W, H) => this.kare(dt, W, H) }); this.surukle(); }
  }
  kirlet() { if (this.kay) this.kay.kirli = true; }
  dugme() { const b = $('[data-a]', this.E); b.textContent = T(this.oyn ? 'ui.kt.durdur' : 'ui.at.atesle'); b.classList.toggle('ana', !this.oyn); }
  yukle(m) {
    if (this.m === m) return;
    this.m = m; const k = motorKaydi(m);
    if (this.motor) this.motor.grup.traverse(n => { if (n.geometry) n.geometry.dispose(); });
    this.motor = null; this.oyn = false;
    this.sat = m && Array.isArray(m.y.altitude_performance) ? m.y.altitude_performance.filter(a => a && say(a.altitude) && a.pressure > 0).sort((a, b) => a.altitude - b.altitude) : [];
    const var_ = !!(m && m.cikis && m.E && m.E.p && m.pc && this.sat.length > 1), bos = $('[data-bos]', this.E);
    bos.hidden = var_; ['.ucg', '.anlat'].forEach(q => { $(q, this.E).style.visibility = var_ ? '' : 'hidden'; });
    if (!var_) { bos.innerHTML = `<b>${esc(T(m ? 'ui.verilmedi' : 'ui.henuzHesapYok'))}</b><span>${esc(T(m ? 'ui.at.yok' : 'ui.henuzHesapNot'))}</span>`; this.kirlet(); return; }
    this.E1 = m.E; this.ust = Math.min(100, this.sat[this.sat.length - 1].altitude / 1000);
    this.hiz = m.E.tb > 15 ? Math.ceil(m.E.tb / 12) : 1;   /* uzun yanış hızlandırılır; kat sayısı ekranda yazar */
    if (k && !R3.yok) { this.sahne = new THREE.Scene(); this.motor = tamGiydir(new Motor(k, { tarama: .5 }), k.parcalar); this.sahne.add(this.motor.grup); isikKur(this.sahne, this.motor); this.g = this.genS = 0; R3.r.shadowMap.needsUpdate = true; }
    this.h = 0; this.hs.value = 0; this.graf(); this.zaman(this.tepeAni()); this.dugme();
  }
  tepeAni() { const l = this.E1.F || this.E1.p; return this.E1.t[l.indexOf(Math.max(...l.filter(v => v != null)))] || this.E1.tb * .35; }
  basinc() { const h = this.h * 1000, s = this.sat; let i = 1; while (i < s.length - 1 && s[i].altitude < h) i++; const a = s[i - 1], b = s[i], f = Math.max(0, Math.min(1, (h - a.altitude) / (b.altitude - a.altitude))); return Math.exp(Math.log(a.pressure) + (Math.log(b.pressure) - Math.log(a.pressure)) * f); }
  zaman(t) { this.t = Math.max(0, Math.min(this.E1.tb, t)); this.zs.value = this.t / this.E1.tb * 1000; this.yaz(); }
  yaz() {
    const { E, E1, m, t } = this, bitti = t >= E1.tb, p = bitti ? null : ara(E1, E1.p, t), pa = this.basinc(), F = bitti ? 0 : ara(E1, E1.F, t), pcO = p == null ? 0 : p / m.pc, d = pcO > 0 ? jetDurumu(Object.assign({}, m.cikis, { pe: m.cikis.pe * pcO, pa })) : null;
    const esik = yol(m.y, 'nozzle_flow_separation.criteria.summerfield.pressure_ratio_threshold'), ayrik = !!d && say(esik) && d.pr < esik;   /* çözücünün ayrılma ölçütü; ayrık akışta bitişik jet çizilmez */
    this.yanan = !bitti && pcO > 0 && !ayrik; this.d = d;
    if (this.motor && d) this.motor.jet.ayar(pa, pcO);
    this.kirlet(); doldur(this.zs); doldur(this.hs);
    $('[data-t]', E).innerHTML = `${nf(t, 2)}<small>s</small>`; $('[data-h]', E).textContent = nf(this.h, this.h < 20 && this.h % 1 ? 1 : 0) + ' km';
    $('[data-hal]', E).textContent = d ? T(ayrik ? 'ui.at.ayrik' : 'ui.at.' + d.hal) : T('ui.kt.tukendi'); $('[data-pp]', E).textContent = d ? `pe/pa ${nf(d.pr, d.pr >= 20 ? 0 : 2)}` : '';
    const L = d && d.L, sat = [['ui.odaBasinci', p == null ? '–' : nf(p, 1) + ' bar'], ['ui.kt.itkiTas', F == null ? '–' : nf(F) + ' N'], ['ui.at.jetMach', d ? nf(d.mj, 2) : '–'], ['ui.at.sok', !d ? '–' : d.elmas < .08 ? T('ui.at.sokEsit') : d.pr > 100 ? T('ui.at.bagintiDisi') : (d.pr > 2 ? '~' : '') + nf(L) + ' mm']];
    $('.deger', E).innerHTML = sat.map(a => `<div><dt>${esc(T(a[0]))}</dt><dd>${esc(a[1])}</dd></div>`).join('');
    $('.not1', E).textContent = T(ayrik ? 'ui.at.notAyrik' : 'ui.at.not') + (this.hiz > 1 ? ' ' + TF('ui.kt.hizli', { n: this.hiz }) : '');
    const i = bitti ? this.X.length - 1 : ornek(E1, t); E.querySelectorAll('.graf').forEach(g => g._izle && g._izle(i));
  }
  graf() {
    const e = this.E1, son = e.son && e.son.t >= e.t[e.t.length - 1] ? e.son : null, X = this.X = son ? [...e.t, son.t] : e.t, g = this.E.querySelectorAll('[data-g]'), o = this.E.querySelectorAll('[data-ok]');
    [[e.F, son && son.F, T('ui.kt.y.itki'), '#ffa63d', 0, 'N'], [e.p, son && son.p, T('ui.kt.y.basinc'), '#eef3f5', 1, 'bar']].forEach(([l, s, yl, renk, d, b], i) => {
      if (!l) { g[i].className = 'gbos'; g[i].textContent = T('ui.seriYok'); return; }
      const y = son ? [...l, s] : l;
      grafik(g[i], { x: X, y, xl: T('ui.kt.zamanEks'), yl, h: 232, renk, okuEl: o[i], sec: 0, oku: j => `${nf(X[j], 2)} <span>s</span>  ${y[j] == null ? '–' : nf(y[j], d)} <span>${b}</span>`, onSec: j => { this.oyn = false; this.dugme(); this.zaman(X[j]); } });
    });
  }
  surukle() { const e = this.el; e.style.touchAction = 'pan-y'; let b = null; e.addEventListener('pointerdown', v => { b = [v.clientX, v.clientY, this.sy, this.sp]; e.setPointerCapture(v.pointerId); }); e.addEventListener('pointermove', v => { if (!b) return; this.sy = Math.max(-1.3, Math.min(.9, b[2] - (v.clientX - b[0]) * .004)); this.sp = Math.max(-.7, Math.min(.9, b[3] + (v.clientY - b[1]) * .004)); this.kirlet(); }); const s = () => { b = null; }; e.addEventListener('pointerup', s); e.addEventListener('pointercancel', s); }
  kare(dt, W, H) {
    const m = this.motor;
    if (!m) { R3.r.setRenderTarget(null); R3.r.clear(); return; }
    if (this.oyn) { this.zaman(this.t + Math.min(dt, .1) * this.hiz); if (this.t >= this.E1.tb) { this.oyn = false; this.dugme(); } }
    /* zaman durmuşken alev o anın alevidir: sürgü neredeyse orası yanar */
    const hd = this.yanan ? 1 : 0;
    if (sakin.matches || !this.oyn) { this.g = hd; this.on = 1; } else { this.g += (hd - this.g) * (1 - Math.exp(-dt / (hd ? .11 : .16))); this.on = 1; if (Math.abs(this.g - hd) < .002) this.g = hd; }
    const j = m.jet, o = W / H; this.genS += (j.gen - this.genS) * (sakin.matches ? 1 : 1 - Math.exp(-dt / .25)); m.ates(this.g, dt, this.on);
    /* kadraj: motor + görünen jet boyu ortada */
    const g = this.genS, jl = this.m.cikis.de * 14 * (1 + .9 * g), L = m.x1 + jl - m.x0;
    const b = { yaw: 21 * RAD + this.sy, pitch: 5 * RAD + this.sp, uzak: Math.max(L * 1.12 / o, m.R * 5.2 * (1 + .6 * g)) / (2 * Math.tan(10 * RAD)), hx: (m.x0 + m.x1 + jl) / 2, hy: 0, hz: 0, fov: 20, sx: 0, sy: 0 };
    if (!this.b) this.b = new Bakis(b); else Object.assign(this.b, b);
    R3.ciz({ sahne: this.sahne, kam: this.b.kam(W, H), jet: j, poz: 1 + .55 * g, bloom: .55 });
  }
}
