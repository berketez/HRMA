/* Açılış (/yeni): üç motor türü, son projeler, başka başlangıçlar.
   Kutulardaki motorlar, ürünle gelen üç örnek projenin CAD planıdır
   (veri/ornek_cad.json; üreten tests/ui/ornek_cad_uret.py). Üstüne gelinen motor
   kendi çıkış durumuyla ateşlenir; ekranda tek WebGL bağlamı vardır. */
import { $, $$, T, TF, SRV, RAD, sakin, esc, ustBar, armaCiz, tost } from './cekirdek.js';
import { R3, SAHNE } from './sahne.js';
import { Motor, Bakis, isikKur, MLZ, mlzAnahtar } from './motor.js';
import * as P from './proje.js';
import { gokyuzu } from './gokyuzu.js';
const THREE = window.THREE, E = $('#ekran'), TUR = [['hibrit', 'hybrid'], ['kati', 'solid'], ['sivi', 'liquid']], TERS = { hybrid: 'hibrit', solid: 'kati', liquid: 'sivi' };
const GIR = { hibrit: '/yeni/hibrit', kati: '/yeni/kati', sivi: '/yeni/sivi' };
const EY = { ac: '<path d="M2.5 14.5v-10h5l1.6 2h8.4v8Z"/>', cad: '<path d="M10 2.6 16.6 6v8L10 17.4 3.4 14V6Z"/><path d="M3.6 6.1 10 9.4l6.4-3.3M10 9.4v7.8"/>', bos: '<path d="M5 2.6h6.6L15 6v11.4H5Z"/><path d="M10 8.4v5M7.5 10.9h5"/>', tasarim: '<path d="M3 3v14h14"/><circle cx="7.4" cy="12.4" r="1.5"/><circle cx="11" cy="8.6" r="1.5"/><circle cx="15.4" cy="5" r="1.5"/>' };
/* kutu kamerası: s soğuk duruş, a ateşlenince; arası yumuşak */
const KB3 = {
  hibrit: { s: { yaw: 46, pitch: 15, roll: -9, uzak: 1600, hx: 498, sy: -.1 }, a: { yaw: 38, pitch: 13, roll: -9, uzak: 2080, hx: 660, sy: -.1 } },
  kati: { s: { yaw: 46, pitch: 15, roll: -9, uzak: 1030, hx: 306, sy: -.1 }, a: { yaw: 38, pitch: 13, roll: -9, uzak: 1360, hx: 410, sy: -.1 } },
  sivi: { s: { yaw: 44, pitch: 12, roll: -6, uzak: 1370, hx: 322, sy: -.09 }, a: { yaw: 36, pitch: 11, roll: -6, uzak: 1900, hx: 490, sy: -.09 } }
};
class KutuSahne {
  constructor(kutu, kayit) {
    this.kutu = kutu; const tur = this.tur = kayit.tur; this.el = $('.ks', kutu); this.sogukT = $('.soguk', kutu); this.g = this.e = this.on = 0; this.acik = false; this.sahne = new THREE.Scene(); const m = this.motor = new Motor(kayit, { tarama: 0 }); this.sahne.add(m.grup); isikKur(this.sahne, m); m.patlat(0); if (tur !== 'sivi') { m.kes(0); m.butun(['nozzle_housing', 'forward_closure']); m.jet.icGuc = tur === 'kati' ? .4 : .16; m.ort.uKorG.value = tur === 'kati' ? .22 : .02; m.jet.icT = tur === 'kati' ? .72 : .42; } m.jet.ayar(1.01325);
    SAHNE.ekle(this);
  }
  get agirlik() { return this.acik ? 1e3 : this.g > .004 || this.e > .004 ? 1 : 0; }
  canli() { return this.acik ? !sakin.matches || this.g < 1 : this.agirlik > 0; }
  ac(a) { if (a === this.acik) return; this.acik = a; this.kutu.classList.toggle('yanik', a); if (a && this.g < .05) { this.on = 0; R3.r.shadowMap.needsUpdate = true; } this.kirli = true; }
  kare(dt, t, W, H) {
    const h = this.acik ? 1 : 0; if (sakin.matches) { this.g = this.e = h; this.on = 1; } else { this.g += (h - this.g) * (1 - Math.exp(-dt / (h ? .13 : .1))); this.e += (h - this.e) * (1 - Math.exp(-dt / .2)); this.on = Math.min(1, this.on + dt / .34); }
    if (Math.abs(this.g - h) < .003) this.g = h; if (Math.abs(this.e - h) < .003) this.e = h; this.motor.ates(this.g, dt, this.on); this.resim(W, H);
  }
  resim(W, H) {
    const { s, a } = KB3[this.tur], e = this.e, q = k => (s[k] || 0) + ((a[k] || 0) - (s[k] || 0)) * e, o = W / H, u = Math.max(1, (.98 / o) ** .9), b = { yaw: q('yaw') * RAD, pitch: q('pitch') * RAD, roll: q('roll') * RAD, uzak: q('uzak') * u, hx: q('hx'), hy: 0, hz: 0, fov: 28, sx: q('sx'), sy: q('sy') }; if (!this.b) this.b = new Bakis(b); else Object.assign(this.b, b);
    R3.ciz({ sahne: this.sahne, kam: this.b.kam(W, H), jet: this.motor.jet, poz: 1.12, bloom: .25 + .3 * this.g });
  }
  uyan() { this.sogukT.style.visibility = 'hidden'; }
  /* başka kutu ateşlenince bu kutunun son karesi soğuk görüntüye çözülür */
  birak() { const c = document.createElement('canvas'); c.className = 'sicak'; c.width = R3.cv.width; c.height = R3.cv.height; this.resim(c.width, c.height); c.getContext('2d').drawImage(R3.cv, 0, 0); R3.cv.remove(); this.sogukT.style.visibility = ''; if (this.g > .01) { this.el.append(c); requestAnimationFrame(() => requestAnimationFrame(() => c.classList.add('git'))); setTimeout(() => c.remove(), 420); } this.g = this.e = 0; }
  foto() { // soğuk duruşun duruk karesi: canlı karenin g = 0 hâli
    const w = this.el.clientWidth, h = this.el.clientHeight; if (!w || !h) return; const q = SAHNE.oran(w, h), W = Math.round(w * q), H = Math.round(h * q), g = this.g, e = this.e; this.g = this.e = 0; this.motor.ates(0, 0, 0); R3.boyut(W, H, 1); R3.r.shadowMap.needsUpdate = true; this.resim(W, H); const t = this.sogukT; t.width = W; t.height = H; t.getContext('2d').drawImage(R3.cv, 0, 0); this.g = g; this.e = e; kucukler(this.tur, t);
  }
}
const KKES = { hibrit: [.02, .16, .96], kati: [.02, .16, .96], sivi: [.02, .17, .96] };
function kucukler(tur, t) { $$(`canvas[data-kucuk=${tur}]`).forEach(k => { k.width = 176; k.height = 112; const [a, b, c] = KKES[tur], W = t.width, H = t.height; k.getContext('2d').drawImage(t, a * W, b * H, c * W, c * W * 112 / 176, 0, 0, 176, 112); }); }
/* WebGL yoksa: CAD profillerinin düz kesit çizimi */
const profilSvg = k => { const L = k.parcalar, x = L.flatMap(p => p.geometry.profile_rz_mm.map(q => q[0])), R = Math.max(...L.flatMap(p => p.geometry.profile_rz_mm.map(q => q[1]))), a = Math.min(...x), b = Math.max(...x); return `<svg class="soguk" viewBox="${a - 60} ${-R * 1.5} ${b - a + 120} ${R * 3}" aria-hidden="true">${L.map(p => [1, -1].map(s => `<path d="M${p.geometry.profile_rz_mm.map(q => q[0] + ' ' + q[1] * s).join('L')}Z" fill="${MLZ[mlzAnahtar(p)].renk}"/>`).join('')).join('')}</svg>`; };

let KUTU = [], CAD = null;
const sayfa = () => `${ustBar()}<main class="ev"><header class="kahraman"><h1>HRM<i>A</i></h1><p>${esc(T('ui.slogan'))}</p></header><div class="kutular" role="group" aria-label="${esc(T('ui.motorSec'))}">${TUR.map(([k]) => `<a class="kutu" data-tur="${k}" href="${GIR[k]}" aria-label="${esc(TF('ui.motor', { ad: T('ui.' + k), alt: T(`ui.${k}Alt`) }))}"><span class="ks"><canvas class="soguk"></canvas></span><span class="ky"><b>${esc(T('ui.' + k))}</b><span>${esc(T(`ui.${k}Alt`))}</span></span></a>`).join('')}</div>
<div class="altb"><section aria-labelledby="spb"><h2 id="spb">${esc(T('ui.sonProjeler'))}</h2><div id="sp"></div></section><section class="eyl" aria-label="${esc(T('ui.baska'))}">${[['ac', 'ui.projeAc'], ['cad', 'ui.cadAl'], ['bos', 'ui.bosProje'], ['tasarim', 'ui.tasarimUzayi']].map(a => `<button data-eyl="${a[0]}"><svg viewBox="0 0 20 20" aria-hidden="true">${EY[a[0]]}</svg>${esc(T(a[1]))}</button>`).join('')}</section></div><footer>HRMA ${esc(document.documentElement.dataset.surum)}</footer></main>`;

/* Son projeler: /api/projects (en yeni önce). Küçük resim yalnız CAD kaydı olan örnek projelerde vardır. */
async function sonProjeler() {
  const k = $('#sp'); let l; try { l = (await P.liste()).filter(p => !p.corrupt && TERS[p.motor_type]).slice(0, 3); } catch (e) { const p = document.createElement('p'); p.className = 'acikla'; p.textContent = TF('ui.projeOkunamadi', { neden: e.message }); k.replaceChildren(p); return; }
  if (!l.length) { const p = document.createElement('p'); p.className = 'acikla'; p.textContent = T('ui.projeYok'); k.replaceChildren(p); return; }
  const t = document.createElement('table'); t.className = 'spt'; t.innerHTML = `<thead class="gizli"><tr><th>${esc(T('ui.proje'))}</th><th>${esc(T('ui.tur'))}</th><th>${esc(T('ui.itki'))}</th><th>Isp</th><th></th></tr></thead><tbody></tbody>`;
  l.forEach(p => {
    const r = document.createElement('tr'), h = () => { const d = document.createElement('td'); r.append(d); return d; }, o = P.ozet(p), tur = TERS[p.motor_type], git = P.adresi(p.motor_type, p.name); const a = h(), ornek = CAD && CAD[tur].ad === p.name; if (ornek) { const c = document.createElement('canvas'); c.dataset.kucuk = tur; a.append(c); } else { const b = document.createElement('i'); b.className = 'kbos'; a.append(b); } const s = document.createElement('span'); s.textContent = p.name; s.title = p.description || p.name; a.append(s); h().textContent = P.TURAD(p.motor_type);
    const sayi = (d, v, b, n) => { const x = document.createElement('b'); x.textContent = v; d.append(x, ' ' + b + ' '); if (n) { const m = document.createElement('small'); m.textContent = n; d.append(m); } }, F = h(), I = h(); if (o.itki) sayi(F, o.itki, 'kN', o.itkiNot); else { const m = document.createElement('small'); m.textContent = o.isp ? '' : T('ui.sonucsuz'); F.append(m); } if (o.isp) sayi(I, o.isp, 's'); I.title = o.ispNot; if (o.surum) r.title = o.surum;
    const b = document.createElement('a'); b.className = 'dug'; b.href = git; b.textContent = T('ui.ac'); b.setAttribute('aria-label', TF('ui.projeyiAc', { ad: p.name })); h().append(b); r.onclick = e => { if (!e.target.closest('a')) location.href = git; }; $('tbody', t).append(r);
  });
  k.replaceChildren(t); KUTU.forEach(s => s.sogukT.width > 300 && kucukler(s.tur, s.sogukT));
}
const EYL = {
  tasarim: () => { location.href = '/yeni/tasarim'; },
  ac: async () => { const p = await P.projeAcPenceresi(); if (p) location.href = P.adresi(p.motor_type, p.name); },
  cad: async () => { const t = await P.turSor(T('ui.cadTurSec'), T('ui.cadTurNot')); if (t) location.href = P.YOL[t] + '?cadal=1'; },
  bos: async () => { const t = await P.turSor(T('ui.bosTurSec')); if (t) location.href = P.YOL[t]; }
};
function bagla() {
  const kt = $$('.kutu', E); if (R3.yok) { kt.forEach(k => { $('.ks', k).innerHTML = profilSvg(CAD[k.dataset.tur]); }); return; }
  KUTU = kt.map(k => new KutuSahne(k, CAD[k.dataset.tur])); let uz = null, od = null; const uygula = () => { const a = uz || od; KUTU.forEach(s => s.ac(s.kutu === a)); };
  kt.forEach(k => { k.addEventListener('pointerenter', e => { if (e.pointerType !== 'touch') { uz = k; uygula(); } }); k.addEventListener('pointerleave', () => { uz = null; uygula(); }); k.addEventListener('focus', () => { if (k.matches(':focus-visible')) { od = k; uygula(); } }); k.addEventListener('blur', () => { od = null; uygula(); }); });
  const cek = () => { KUTU.forEach(s => s.foto()); SAHNE.kirlet(); }; let z; new ResizeObserver(() => { clearTimeout(z); z = setTimeout(cek, 120); }).observe($('.kutular')); cek();
}
export async function kur(cad) {
  window.I18N.onChange(() => location.reload()); // beklemeden önce: yüklenirken ayrılan sayfa da dönüşte dilini yeniler
  CAD = cad; document.title = 'HRMA'; E.innerHTML = sayfa(); gokyuzu(E); armaCiz(cad.arma); E.addEventListener('click', e => { const b = e.target.closest('[data-eyl]'); if (b) EYL[b.dataset.eyl](); }); await Promise.all([sonProjeler(), new Promise(r => requestAnimationFrame(() => { bagla(); r(); }))]); document.documentElement.dataset.hazir = '1';
}
