/* Kesilmiş 3B motorun içinde akış alanı. Motor CAD planının katılarıdır
   (motor.js); alan aynı eksende, kesit düzleminin üstünde ya da enine kesitte
   çizilir. Renk alan değerinden gelir; ışık, gölge ve ton eğrisi rengi
   değiştirmez, bu yüzden sahnedeki renk çubuktaki renktir. */
import { T, TF, RAD, nf, esc } from '../cekirdek.js';
import { R3, SAHNE } from '../sahne.js';
import { Motor, Bakis, isikKur } from '../motor.js';
import { renk } from './alan.js';
import { kesit, duvar, oku } from './dilim.js';
import { portYaz } from '../hibrit/tane.js';
const THREE = window.THREE;
/* sahne.js son geçişindeki ton eğrisinin tersi (motor.js tersTon ile aynı bağıntı) ve sRGB → doğrusal */
const tersTon = y => { y = Math.min(.985, y); const a = 2.51 - 2.43 * y, b = .03 - .59 * y, c = -.14 * y; return (-b + Math.sqrt(b * b - 4 * a * c)) / (2 * a) / .78; };
const dogrusal = s => s <= .04045 ? s / 12.92 : Math.pow((s + .055) / 1.055, 2.4);
const BAKIS = { on: [0, 0], egik: [-26, 15] };
export const webglYok = () => !!R3.yok;
export class AkisSahnesi {
  /* o: { kayit, bloklar, xBogaz, ad, bosOku, okuEl, A() → { c, min, max, rampa }, satir(v, nokta) → html, degisti() } */
  constructor(el, o) {
    this.el = el; this.o = o; el.className = 'an-sahne an-3b'; el.innerHTML = '<svg aria-hidden="true"></svg>'; this.svg = el.firstChild; el.tabIndex = 0; el.setAttribute('role', 'img'); el.setAttribute('aria-label', o.ad); this.kip = 'boyuna'; this.d = 0; this.xs = null; this.yer = 'nozul'; [this.yaw, this.pitch] = BAKIS.egik.map(q => q * RAD); this.yak = 1;
    this.sahne = new THREE.Scene(); const m = this.m = new Motor(o.kayit, { tarama: .6 }); if (o.kayit.tane) portYaz(m, o.kayit.tane, null); this.sahne.add(m.grup); isikKur(this.sahne, m, { ana: .95 }); m.patlat(0); m.ates(0, 0, 0);
    const kay = m.xb - o.xBogaz * 1e3; this.b = o.bloklar.map(q => { const xyz = new Float32Array(q.xyz.length); for (let i = 0; i < xyz.length; i += 3) { xyz[i] = q.xyz[i] * 1e3 + kay; xyz[i + 1] = q.xyz[i + 1] * 1e3; xyz[i + 2] = q.xyz[i + 2] * 1e3; } return Object.assign({}, q, { xyz }); });
    let a = Infinity, b = -Infinity, r = 0; this.b.forEach(q => { for (let i = 0; i < q.xyz.length; i += 3) { a = Math.min(a, q.xyz[i]); b = Math.max(b, q.xyz[i]); r = Math.max(r, q.xyz[i + 1]); } }); Object.assign(this, { xa: a, xz: b, r, kay }); this.xs = m.xb;
    this.u = { lut: { value: null }, sinir: { value: new THREE.Vector2(0, 1) }, c: { value: 0 } };
    this.mat = new THREE.ShaderMaterial({ side: THREE.DoubleSide, uniforms: this.u, vertexShader: 'attribute vec3 v;varying vec3 w;void main(){w=v;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}', fragmentShader: 'precision highp float;varying vec3 w;uniform sampler2D lut;uniform vec2 sinir;uniform float c;void main(){float s=c<.5?w.x:c<1.5?w.y:w.z;float t=clamp((s-sinir.x)/max(sinir.y-sinir.x,1e-20),0.,1.);gl_FragColor=vec4(texture2D(lut,vec2((t*255.+.5)/256.,.5)).rgb,1.);}' });
    this.ag = new THREE.Mesh(new THREE.BufferGeometry(), this.mat); this.cid = new THREE.Mesh(new THREE.BufferGeometry(), this.mat); this.ag.frustumCulled = this.cid.frustumCulled = false; this.sahne.add(this.ag, this.cid);
    this.cid.geometry = this.geo(duvar(this.b, (y, z) => z <= 0)); this.cid.scale.set(1, .994, .994); /* motorun iç yüzüyle çakışmasın; yalnız çizim */ this.cid.visible = false; this.boya(); this.kesUyg(); this.kay3 = SAHNE.ekle({ el, canli: () => false, kare: (dt, t, W, H) => this.kare(W, H) }); this.bagla();
  }
  geo(k) { const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(k.p, 3)); g.setAttribute('v', new THREE.BufferAttribute(k.v, 3)); return g; }
  boya() { const A = this.o.A(), v = new Float32Array(256 * 4); for (let i = 0; i < 256; i++) v.set([...renk(A.rampa, i / 255).map(q => tersTon(dogrusal(q / 255))), 1], i * 4); if (this.u.lut.value) this.u.lut.value.dispose(); this.u.lut.value = R3.veri(v, 256, 1); this.u.sinir.value.set(A.min, A.max); this.u.c.value = A.c; this.ciz(); }
  /* kesit düzlemi: boyuna z = d (motorla birlikte), enine x = xs (motor z = 0'da kesik) */
  kesUyg() { const en = this.kip === 'enine', e = en ? 0 : 2, d = en ? this.xs : this.d; this.k = kesit(this.b, { e, d }); this.ag.geometry.dispose(); this.ag.geometry = this.geo(this.k); this.ag.position.set(0, 0, en ? 0 : .03); this.cid.visible = en; this.m.kes(en ? 0 : Math.max(-this.m.R * .98, Math.min(this.m.R * .98, this.d))); this.ciz(); }
  kipYap(k) { this.kip = k; if (k === 'enine') [this.yaw, this.pitch] = [-46 * RAD, 15 * RAD]; else [this.yaw, this.pitch] = BAKIS.egik.map(q => q * RAD); this.kesUyg(); }
  bak(k) { [this.yaw, this.pitch] = BAKIS[k].map(q => q * RAD); this.yak = 1; this.ciz(); }
  /* sürgü 0–1 → düzlem; dönen: ekranda yazılacak konum [mm] (x boğazdan) */
  konum(t) { if (this.kip === 'enine') this.xs = this.xa + (this.xz - this.xa) * Math.max(.002, Math.min(.998, t)); else this.d = this.r * (1 - 2 * t) * .98; this.kesUyg(); return this.kip === 'enine' ? this.xs - this.m.xb : this.d; }
  oran() { return this.kip === 'enine' ? (this.xs - this.xa) / (this.xz - this.xa) : (1 - this.d / this.r / .98) / 2; }
  ciz() { if (this.kay3) this.kay3.kirli = true; }
  /* akış alanı motorun çoğunu kaplıyorsa (portların içi) motorun tamamı çerçevelenir: uçlar kesik kalıyordu */
  butun() { return this.yer === 'motor' || this.xz - this.xa > .6 * (this.m.x1 - this.m.x0); }
  aralik() { const m = this.m; return this.butun() ? [m.x0, m.x1, m.R] : [Math.max(m.x0, this.xa - this.r * .7), this.xz, Math.max(this.r + m.et, ...m.kontur.map(q => q[1] + m.et))]; }
  /* bakılan parça (sınırlayan silindir) görüntüye tam oturur: köşeler izdüşürülür, uzaklık ve kayma düzeltilir */
  kamera(W, H) {
    const [x0, x1, R] = this.aralik(), q = { yaw: this.yaw, pitch: this.pitch, uzak: (x1 - x0 + 2 * R) * 2.6, hx: (x0 + x1) / 2, hy: 0, hz: 0, fov: 20, sx: 0, sy: 0 }, N = []; for (const x of [x0, x1]) for (let i = 0; i <= 8; i++) { const a = Math.PI + i * Math.PI / 8, /* yarım kabuk: kesilen yarı görünmez */ r = x === x0 && !this.butun() ? this.icDis(x0) : R; N.push(new THREE.Vector3(x, r * Math.cos(a), r * Math.sin(a))); } if (!this.g) this.g = new Bakis(q);
    const alt = 34 / this.el.clientHeight * 2; let kutu; for (let n = 0; n < 4; n++) { Object.assign(this.g, q); const c = this.g.kam(W, H); kutu = [9, -9, 9, -9]; N.forEach(v => { const p = v.clone().project(c); kutu = [Math.min(kutu[0], p.x), Math.max(kutu[1], p.x), Math.min(kutu[2], p.y), Math.max(kutu[3], p.y)]; }); q.uzak *= Math.max((kutu[1] - kutu[0]) / 1.9, (kutu[3] - kutu[2]) / (1.9 - alt)); }
    q.sx = -(kutu[0] + kutu[1]) / 4; q.sy = (kutu[2] + kutu[3]) / 4 - alt / 4; /* setViewOffset: artı sy görüntüyü aşağı kaydırır; motor yukarı alınır, altta ölçü yazılarına yer kalır */ q.uzak /= this.yak; Object.assign(this.g, q); return this.g.kam(W, H);
  }
  /* x istasyonundaki en büyük dış yarıçap (bakış kutusu için) */
  icDis(x) { let r = 0; this.m.parca.forEach(p => { if (x >= p.x0 - 1 && x <= p.x1 + 1) r = Math.max(r, p.r1); }); return Math.min(r || this.m.R, Math.max(this.r + this.m.et, this.m.kontur[0][1] + this.m.et)); }
  kare(W, H) { R3.ciz({ sahne: this.sahne, kam: this.kamera(W, H), jet: null, poz: 1, bloom: 0 }); this.ust(); }
  iz(x, y, z) { return this.g.iz(new THREE.Vector3(x, y, z), this.el.clientWidth, this.el.clientHeight); }
  /* boğaz ve çıkış ölçüsü; sahnenin altında, birbirine değmeden */
  ust() {
    const W = this.el.clientWidth, H = this.el.clientHeight, m = this.m, k = m.kontur, rt = Math.min(...k.map(q => q[1])), re = k[k.length - 1][1]; let s = '', son = Infinity; const L = [[m.x1, re, T('ui.az.cikis')], [m.xb, rt, T('ui.p.bogaz')]];
    for (const [x, r, ad] of L) { const b = this.iz(x, -r - m.et, 0), g = 118, yazi = `<tspan>${esc(ad)}</tspan> <tspan class="b">Ø${nf(r * 2, 1)} mm</tspan>`, tx = Math.max(g / 2 + 4, Math.min(W - g / 2 - 6, b[0], son - g)); if (tx < g / 2) continue; son = tx; s += `<path d="M${b[0].toFixed(1)} ${(b[1] + 4).toFixed(1)}L${tx.toFixed(1)} ${(H - 24).toFixed(1)}" stroke="rgba(222,238,244,.42)"/><text x="${tx.toFixed(1)}" y="${H - 8}" text-anchor="middle">${yazi}</text>`; }
    this.svg.setAttribute('viewBox', `0 0 ${W} ${H}`); this.svg.innerHTML = s + '<g class="an-im"></g>'; if (this.im) this.isaret();
  }
  isaret() { const g = this.svg.querySelector('.an-im'); if (!g) return; if (!this.im) { g.innerHTML = ''; return; } const p = this.iz(...this.im); g.innerHTML = `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="4.5" fill="none" stroke="#000" stroke-width="3.5"/><circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="4.5" fill="none" stroke="#fff" stroke-width="1.6"/>`; }
  /* imleç ışını kesit düzlemiyle kesişir; değer çizilen üçgenden okunur */
  imle(px, py) {
    const en = this.kip === 'enine', v = new THREE.Vector2(px / this.el.clientWidth * 2 - 1, 1 - py / this.el.clientHeight * 2), R = new THREE.Raycaster(); if (!this.g) return null; R.setFromCamera(v, this.g.p); const n = new THREE.Vector3(en ? 1 : 0, 0, en ? 0 : 1), h = R.ray.intersectPlane(new THREE.Plane(n, -(en ? this.xs : this.d)), new THREE.Vector3()); const q = h && oku(this.k, en ? 0 : 2, en ? h.y : h.x, en ? h.z : h.y); this.im = q ? [h.x, h.y, h.z] : null; this.isaret();
    if (!q) { this.o.okuEl.textContent = this.o.bosOku; return null; } const nokta = { x: h.x - this.m.xb, r: Math.hypot(h.y, h.z) }; this.o.okuEl.innerHTML = this.o.satir(q, nokta); return { v: q, nokta };
  }
  bagla() {
    const e = this.el; let b = null; e.onpointerdown = k => { if (k.button) return; b = [k.clientX, k.clientY, this.yaw, this.pitch]; e.setPointerCapture(k.pointerId); }; e.onpointermove = k => { if (b) { this.yaw = b[2] - (k.clientX - b[0]) * .0065; this.pitch = Math.max(-1.5, Math.min(1.5, b[3] + (k.clientY - b[1]) * .0065)); this.ciz(); return; } const r = e.getBoundingClientRect(); this.imle(k.clientX - r.left, k.clientY - r.top); }; e.onpointerup = e.onpointercancel = () => { b = null; }; e.onpointerleave = () => { this.im = null; this.isaret(); this.o.okuEl.textContent = this.o.bosOku; };
    /* sayfa kaydırması çalınmaz: yakınlaştırma Ctrl/⌘ + tekerlek, iki parmak kıstırma ya da + / − */
    e.addEventListener('wheel', k => { if (!k.ctrlKey && !k.metaKey) return; k.preventDefault(); this.yakin(Math.exp(-k.deltaY * .004)); }, { passive: false }); e.ondblclick = () => { this.yak = 1; this.ciz(); };
    e.onkeydown = k => { const a = 6 * RAD, y = { ArrowLeft: [-a, 0], ArrowRight: [a, 0], ArrowUp: [0, a], ArrowDown: [0, -a] }[k.key]; if (y) { k.preventDefault(); this.yaw += y[0]; this.pitch = Math.max(-1.5, Math.min(1.5, this.pitch + y[1])); this.ciz(); } else if (k.key === '+' || k.key === '=') this.yakin(1.15); else if (k.key === '-') this.yakin(1 / 1.15); };
  }
  yakin(k) { this.yak = Math.max(.4, Math.min(8, this.yak * k)); this.ciz(); }
  birak() { SAHNE.cikar(this.kay3); this.m.grup.traverse(n => { if (n.geometry) n.geometry.dispose(); }); this.ag.geometry.dispose(); this.cid.geometry.dispose(); if (this.u.lut.value) this.u.lut.value.dispose(); this.mat.dispose(); }
}
