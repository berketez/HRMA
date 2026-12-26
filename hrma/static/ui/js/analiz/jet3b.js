/* Jet ve demet: nozulun DIŞINDAKİ 3B akış (hrma/api_jet3b.py, arka plan işi).
   Nozulun içi "3B akış" kartındadır. Harita simetri düzleminin kesitidir;
   değerler sunucunun düğüm alanından okunur, sahnede yeni değer üretilmez.
   Taban bölgesi yalnız niteliktir: orada imleç sayı okumaz (A32). Yan yük
   gösterilmez, doğrulanmadı. Dudak kalınlığını sunucu CAD planından ölçer. */
import { $, T, TF, RAD, nf, say, esc, hap, hapBagla } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { AlanSahnesi, etiket, cubuk, okuma, renk } from './alan.js';
import { gonder, retMetni } from './kosu.js';
import { isYurut, alanAl, kimlik, bagla } from './is.js';
import { coz, cevir, kesit, oku } from './dilim.js';
import { ALAN } from './gorunum3b.js';
import akis3b from './akis3b.js';
import cfd from './cfd.js';
const UC = '/api/plume-jobs', BAR = 1e5, KM = 1e3, MM = 1e3, SIFIR_KM_PA = 101325, GAZ = ['P0_Pa', 'T0_K', 'gamma', 'R_J_per_kgK'];
const TAHMIN_MS = 700; /* son tuştan sonra beklenen süre; tahmin iş sürecinde ölçülür */
const S = { alan: 'mach', gor: 'harita', x: .35 }; /* seçim koşular arasında kalır */
const onda = v => { const n = parseFloat(String(v).replace(',', '.')); return isFinite(n) ? n : null; };
const sureYaz = s => s < 90 ? TF('ui.az.j.sn', { s: nf(Math.round(s / 5) * 5) }) : TF('ui.az.j.dk', { d: nf(s / 60, s < 600 ? 1 : 0) });
const enBoy = (y, v, d = 2) => `${nf(v, d)} D`, deger = q => y => (y.quantities[q] || {}).value, neden = (y, q) => T('ui.az.j.r.' + (y.quantities[q] || {}).reason);
const merkezler = y => { const c = y.case, n = c.n_nozzle, R = y.mesh.ring_radius_m; return n === 1 ? [[0, 0]] : Array.from({ length: n }, (_, i) => [R * Math.cos(2 * Math.PI * i / n), R * Math.sin(2 * Math.PI * i / n)]); };

/* nozulun iç konturu, çıkıştan ölçülü; kesildiği yerde (xs) ara nokta */
const icKontur = (y, xs) => { const K = y.mesh.wall_contour_m.map(([x, r]) => [x - y.mesh.x_exit_m, r]), i = K.findIndex(q => q[0] > xs); if (i < 1) return K; const [a, b] = [K[i - 1], K[i]]; return [[xs, a[1] + (b[1] - a[1]) * (xs - a[0]) / (b[0] - a[0])], ...K.slice(i)]; };

/* ---------- istek ---------- */
const gazAlanlari = k => akis3b.alanlar(k).filter(f => GAZ.includes(f.id));
function govde(k, v) {
  const ic = { level: 'coarse', model: 'inviscid', domain: 'full' }; gazAlanlari(k).forEach(f => { const n = say(v[f.id]) ? v[f.id] : onda(f.deger); if (n != null) ic[f.id] = n; });
  const a = akis3b.govde(k, ic), o = { nozzle_contour: a.nozzle_contour, level: v.level, duration: v.duration, n_nozzle: v.n_nozzle }; GAZ.forEach(g => { if (g in a) o[g] = a[g]; }); if (v.n_nozzle > 1) o.spacing_over_de = v.spacing; if (v.ortam === 'basinc') o.ambient_pressure_pa = say(v.basinc) ? v.basinc * BAR : null; else o.altitude_m = say(v.irtifa) ? v.irtifa * KM : null; return o;
}
const metin = (k, v) => JSON.stringify({ request: govde(k, v), motor: { motor_type: k.tur, results: (k.sonuc && k.sonuc.motor) || k.sonuc }, source_identity: kimlik(k) });
const ret = (y, kod) => { const c = y.error || (y.refused || {}).code, a = 'ui.az.j.ret.' + c; return window.I18N.has(a) ? T(a) : (y.refused || {}).message || retMetni(y, kod); };
const sayiya = (k, d) => { const v = {}; kart.alanlar(k).forEach(f => { v[f.id] = f.sec ? d[f.id] : onda(d[f.id]); }); return v; };

/* ---------- simetri düzlemi haritası ---------- */
/* üçgenler piksel piksel, köşe değerlerinin doğrusal ara değeriyle boyanır */
function boya(c, D, K, ch, A, dpr) {
  const w = Math.round(D.W * dpr), h = Math.round(D.H * dpr), g = c.createImageData(w, h), px = g.data, L = Array.from({ length: 256 }, (_, i) => renk(A.rampa, i / 255)), { p, v } = K, s = 255 / ((A.max - A.min) || 1);
  for (let i = 0; i < p.length; i += 9) {
    const x0 = D.X(p[i]) * dpr, y0 = D.Y(p[i + 1]) * dpr, x1 = D.X(p[i + 3]) * dpr, y1 = D.Y(p[i + 4]) * dpr, x2 = D.X(p[i + 6]) * dpr, y2 = D.Y(p[i + 7]) * dpr, M = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0); if (Math.abs(M) < 1e-9) continue;
    const xa = Math.max(0, Math.floor(Math.min(x0, x1, x2) - .5)), xb = Math.min(w - 1, Math.ceil(Math.max(x0, x1, x2) - .5)), ya = Math.max(0, Math.floor(Math.min(y0, y1, y2) - .5)), yb = Math.min(h - 1, Math.ceil(Math.max(y0, y1, y2) - .5)), a = v[i + ch], b = v[i + 3 + ch], d = v[i + 6 + ch];
    for (let y = ya; y <= yb; y++) for (let x = xa; x <= xb; x++) { const qx = x + .5 - x0, qy = y + .5 - y0, u = (qx * (y2 - y0) - (x2 - x0) * qy) / M, t = ((x1 - x0) * qy - qx * (y1 - y0)) / M; if (u < -.002 || t < -.002 || u + t > 1.002) continue; const r = L[Math.max(0, Math.min(255, Math.round((a * (1 - u - t) + b * u + d * t - A.min) * s)))], o = (y * w + x) * 4; px[o] = r[0]; px[o + 1] = r[1]; px[o + 2] = r[2]; px[o + 3] = 255; }
  } c.putImageData(g, 0, 0);
}
/* renk aralığı nozulun DIŞINDAN: oda basıncı jetin düzenini tek renge ezerdi */
function aralik(K, xUst, ch) { let a = Infinity, b = -Infinity; for (let i = 0; i < K.p.length; i += 3) { if (K.p[i] < 0 || K.p[i] > xUst) continue; const v = K.v[i + ch]; if (v < a) a = v; if (v > b) b = v; } return [a, b]; }

/* ---------- 3B görünüm ---------- */
/* sahne.js son geçişindeki ton eğrisinin tersi ve sRGB → doğrusal: sahne3b.js ile aynı
   bağıntı (orada dışa verilmiyor), böylece sahnedeki renk çubuktaki renktir. */
const tersTon = y => { y = Math.min(.985, y); const a = 2.51 - 2.43 * y, b = .03 - .59 * y, c = -.14 * y; return (-b + Math.sqrt(b * b - 4 * a * c)) / (2 * a) / .78; }, dogrusal = s => s <= .04045 ? s / 12.92 : Math.pow((s + .055) / 1.055, 2.4);
async function jetSahnesi(el, o) {
  const THREE = window.THREE; if (typeof THREE === 'undefined') throw new Error(T('ui.webglYok')); const [{ R3, SAHNE }, { Bakis, isikKur }] = await Promise.all([import('../sahne.js'), import('../motor.js')]); if (R3.yok) throw new Error(T('ui.webglYok')); if (!el.isConnected) return null;
  const { y, bloklar, xs, xe, R } = o, de = y.case.exit_diameter_m, bir = 1e3, sahne = new THREE.Scene(), u = { lut: { value: null }, sinir: { value: new THREE.Vector2(0, 1) }, c: { value: 0 } }; el.className = 'an-sahne an-3b'; el.innerHTML = ''; el.tabIndex = 0; el.setAttribute('role', 'img'); el.setAttribute('aria-label', T('ui.az.j.gorsel3b'));
  const mat = new THREE.ShaderMaterial({ side: THREE.DoubleSide, uniforms: u, vertexShader: 'attribute vec3 v;varying vec3 w;varying vec3 q;void main(){w=v;q=position;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}', fragmentShader: `precision highp float;varying vec3 w;varying vec3 q;uniform sampler2D lut;uniform vec2 sinir;uniform float c;void main(){if(q.x<${(xs * bir).toFixed(3)}||length(q.yz)>${(R * bir).toFixed(3)})discard;float s=c<.5?w.x:c<1.5?w.y:w.z;float t=clamp((s-sinir.x)/max(sinir.y-sinir.x,1e-20),0.,1.);gl_FragColor=vec4(texture2D(lut,vec2((t*255.+.5)/256.,.5)).rgb,1.);}` });
  const geo = K => { const g = new THREE.BufferGeometry(), p = Float32Array.from(K.p, v => v * bir); g.setAttribute('position', new THREE.BufferAttribute(p, 3)); g.setAttribute('v', new THREE.BufferAttribute(K.v, 3)); return g; }, boyuna = new THREE.Mesh(geo(o.K), mat), enine = new THREE.Mesh(new THREE.BufferGeometry(), mat); boyuna.frustumCulled = enine.frustumCulled = false; sahne.add(boyuna, enine);
  /* nozul gövdeleri: çözülen kontur + CAD dudağı; kesit düzleminin gerisindeki yarı */
  const t = y.case.lip_thickness_m, K = icKontur(y, xs), pr = [...K, [0, de / 2 + t], [xs, de / 2 + t]].map(([x, r]) => new THREE.Vector2(r * bir, x * bir)); pr.push(pr[0].clone()); const metal = new THREE.MeshStandardMaterial({ color: 0x9aa1a8, metalness: .6, roughness: .5, side: THREE.DoubleSide, clippingPlanes: [new THREE.Plane(new THREE.Vector3(0, 0, -1), 0)] });
  const govdeler = new THREE.Group(); merkezler(y).forEach(([cy, cz]) => { const m = new THREE.Mesh(new THREE.LatheGeometry(pr, 72), metal); m.rotation.z = -Math.PI / 2; m.position.set(0, cy * bir, cz * bir); govdeler.add(m); }); sahne.add(govdeler); isikKur(sahne, { R: R * bir, x0: xs * bir, x1: xe * bir }, { ana: .95 });
  let yaw = -26 * RAD, pitch = 15 * RAD, yak = 1; const bak = new Bakis({}), kose = []; for (const x of [xs, xe]) for (let i = 0; i < 12; i++) kose.push(new THREE.Vector3(x * bir, R * bir * Math.cos(i * Math.PI / 6), R * bir * Math.sin(i * Math.PI / 6)));
  const kare = (dt, z, W, H) => { const q = { yaw, pitch, uzak: (xe - xs + 2 * R) * bir * 2.6, hx: (xs + xe) / 2 * bir, hy: 0, hz: 0, fov: 20, sx: 0, sy: 0 }; let k; for (let n = 0; n < 4; n++) { Object.assign(bak, q); const c = bak.kam(W, H); k = [9, -9, 9, -9]; kose.forEach(v => { const p = v.clone().project(c); k = [Math.min(k[0], p.x), Math.max(k[1], p.x), Math.min(k[2], p.y), Math.max(k[3], p.y)]; }); q.uzak *= Math.max((k[1] - k[0]) / 1.84, (k[3] - k[2]) / 1.76); } q.sx = -(k[0] + k[1]) / 4; q.sy = -(k[2] + k[3]) / 4; q.uzak /= yak; Object.assign(bak, q); R3.ciz({ sahne, kam: bak.kam(W, H), jet: null, poz: 1, bloom: 0 }); };
  const kayit = SAHNE.ekle({ el, canli: () => false, kare }), ciz = () => { kayit.kirli = true; };
  let b = null; el.onpointerdown = e => { if (e.button) return; b = [e.clientX, e.clientY, yaw, pitch]; el.setPointerCapture(e.pointerId); }; el.onpointermove = e => { if (!b) return; yaw = b[2] - (e.clientX - b[0]) * .0065; pitch = Math.max(-1.5, Math.min(1.5, b[3] + (e.clientY - b[1]) * .0065)); ciz(); }; el.onpointerup = el.onpointercancel = () => { b = null; }; el.ondblclick = () => { yak = 1; ciz(); };
  el.addEventListener('wheel', e => { if (!e.ctrlKey && !e.metaKey) return; e.preventDefault(); yak = Math.max(.4, Math.min(8, yak * Math.exp(-e.deltaY * .004))); ciz(); }, { passive: false }); el.onkeydown = e => { const a = 6 * RAD, q = { ArrowLeft: [-a, 0], ArrowRight: [a, 0], ArrowUp: [0, a], ArrowDown: [0, -a] }[e.key]; if (!q) return; e.preventDefault(); yaw += q[0]; pitch = Math.max(-1.5, Math.min(1.5, pitch + q[1])); ciz(); };
  return {
    boya(A) { const v = new Float32Array(1024); for (let i = 0; i < 256; i++) v.set([...renk(A.rampa, i / 255).map(q => tersTon(dogrusal(q / 255))), 1], i * 4); if (u.lut.value) u.lut.value.dispose(); u.lut.value = R3.veri(v, 256, 1); u.sinir.value.set(A.min, A.max); u.c.value = A.c; ciz(); },
    kes(x) { enine.geometry.dispose(); enine.geometry = geo(kesit(bloklar, { e: 0, d: x })); ciz(); },
    birak() { SAHNE.cikar(kayit); boyuna.geometry.dispose(); enine.geometry.dispose(); govdeler.children.forEach(m => m.geometry.dispose()); metal.dispose(); mat.dispose(); if (u.lut.value) u.lut.value.dispose(); }
  };
}

/* Süre alanına dokunulmadıysa: tek jet "standard", demet "long" (ucun varsayılanıyla aynı kural).
   Son kendiliğinden seçim formun değer nesnesine bağlı durur; alan ondan ayrıldıysa kullanıcınındır. */
const SURE = new WeakMap();
function sureSec(v) { const s = SURE.get(v) || { son: 'standard', elle: false }; SURE.set(v, s); if (v.duration !== s.son) s.elle = true; if (s.elle) return; const y = onda(v.n_nozzle) > 1 ? 'long' : 'standard'; if (y === s.son) return; v.duration = s.son = y; const e = $('.an-al[data-f=duration] select'); if (e) e.value = y; }

/* ---------- kart ---------- */
const kart = {
  id: 'jet3b', uc: () => UC, etiket: () => T('ui.az.j.etiket'), uygun: k => akis3b.uygun(k),
  alanlar(k) {
    const pa = onda((cfd.alanlar(k).find(f => f.id === 'P_ambient_Pa') || {}).deger), yer = pa > 0 && Math.abs(pa / SIFIR_KM_PA - 1) > .01, al = (id, o) => Object.assign({ id, ad: T('ui.az.j.f.' + id), ipucu: T('ui.az.j.i.' + id), ana: true }, o), sec = (id, l, d) => al(id, { sec: l.map(q => [q, T('ui.az.j.o.' + q)]), deger: d });
    return [al('n_nozzle', { tam: true, deger: '1' }), al('spacing', { deger: '1.5', birim: 'D' }), sec('ortam', ['irtifa', 'basinc'], yer ? 'basinc' : 'irtifa'), al('irtifa', { deger: '0', birim: 'km' }), al('basinc', { deger: String(+((pa > 0 ? pa : SIFIR_KM_PA) / BAR).toPrecision(6)), birim: 'bar' }), sec('level', ['coarse', 'medium'], 'coarse'), sec('duration', ['standard', 'long'], 'standard'), ...gazAlanlari(k)];
  },
  sakla(v) { sureSec(v); return { spacing: !(onda(v.n_nozzle) > 1), irtifa: v.ortam === 'basinc', basinc: v.ortam !== 'basinc' }; },
  govde, basla: () => [T('ui.az.basla.jet3b'), T('ui.az.j.dudakCad')],
  /* koşudan önce: hücre, bellek, süre. Sunucu ağı kurar, birkaç adımı ölçer */
  bosEk(kutu, k, v) {
    const p = document.createElement('p'), form = $('.an-form', kutu.closest('.an-bol')); p.className = 'j-tahmin'; p.setAttribute('role', 'status'); kutu.append(p); let saat = 0, kes = null, sira = 0;
    const sor = async () => { const n = ++sira; if (kes) kes.abort(); kes = new AbortController(); p.textContent = T('ui.az.j.tahminBekle'); try { const r = await gonder(UC + '/estimate', null, kes.signal, { sinir: 130000, metin: metin(k, sayiya(k, v)) }); if (n !== sira || !p.isConnected) return; const y = r.y; p.dataset.hal = r.ok ? 'tamam' : 'ret'; p.textContent = r.ok ? TF('ui.az.j.tahmin', { h: nf(y.cells), b: nf(y.memory_bytes / 1e6), s: sureYaz(y.seconds), t: nf(y.case.lip_thickness_m * MM, 2) }) : ret(y, r.kod); } catch (e) { if (n === sira && p.isConnected && !kes.signal.aborted) { p.dataset.hal = 'ret'; p.textContent = e.message; } } };
    if (form) form.addEventListener('input', () => { sira++; if (kes) kes.abort(); clearTimeout(saat); p.textContent = T('ui.az.j.tahminBekle'); saat = setTimeout(() => { if (p.isConnected) sor(); }, TAHMIN_MS); }); if (form) form.addEventListener('submit', () => { sira++; clearTimeout(saat); if (kes) kes.abort(); }); sor();
  },
  async kos(k, v, h) {
    const r = await isYurut(UC, metin(k, v), h), y = r.y || {}; if (!r.ok || y.status === 'rejected' || y.status === 'error') throw new Error(ret(y, r.kod));
    if (y.field) { h.adim(T('ui.az.is.field')); const b = coz(await alanAl(r.is.field_url, h.sinyal), y.field), xe = y.mesh.x_exit_m; b.forEach(q => { for (let i = 0; i < q.v.length; i += 3) { q.v[i + 1] /= BAR; q.xyz[i] -= xe; } }); Object.defineProperty(y, 'bloklar', { value: cevir(b, y.sectors) }); } return Object.assign(y, { motor: k });
  },
  hukum(y) {
    const q = y.quantities.first_cell_length_over_de, c = y.case; if (y.status !== 'ok') return { ton: 'uyari', metin: T('ui.az.j.h.kutle') }; if (q.reason === 'separation_expected') return { ton: 'uyari', metin: T('ui.az.j.h.ayrilma') };
    if (q.value == null) return { ton: 'uyari', metin: T('ui.az.j.h.' + q.reason) }; return { ton: 'bilgi', metin: TF('ui.az.j.h.hucre', { d: nf(q.value, 2), m: nf(q.value * c.exit_diameter_m * MM) }) };
  },
  alt(y) { const c = y.case; return TF('ui.az.j.alt' + (c.n_nozzle > 1 ? 'Demet' : ''), { n: nf(c.n_nozzle), a: nf(c.spacing_over_de, 2), o: say(c.altitude_m) ? nf(c.altitude_m / KM, 1) + ' km' : nf(c.ambient_pressure_pa / BAR, 3) + ' bar', t: nf(c.lip_thickness_m * MM, 2), h: nf(y.mesh.cells) }); },
  ozet: y => { const v = deger('first_cell_length_over_de')(y); return v == null ? '!' : enBoy(y, v); },
  sayilar(y) {
    const c = y.case, D = c.exit_diameter_m * MM, q = a => deger(a)(y), sat = (ad, a, d, b, alt) => ({ ad: T(ad), v: q(a) == null ? null : d(q(a)), b, yok: T('ui.az.j.k.' + (y.quantities[a] || {}).reason), alt: q(a) == null ? neden(y, a) : alt });
    return [sat('ui.az.j.s.hucre', 'first_cell_length_over_de', v => nf(v, 2), 'D', TF('ui.az.j.s.hucreBagin', { m: nf(q('first_cell_length_over_de') * D), p: nf(c.prandtl_pack_cell_over_de, 2) })), sat('ui.az.j.s.sinir' + (c.n_nozzle > 1 ? 'Demet' : ''), 'jet_boundary_radius_over_de', v => nf(2 * v, 2), 'D', TF('ui.az.j.s.sinirAlt', { m: nf(2 * q('jet_boundary_radius_over_de') * D), x: nf(y.jet_boundary_at_over_de, 2) })), sat('ui.az.j.s.dudak', 'lip_pressure_pa', v => nf(v / BAR, 3), 'bar', TF('ui.az.j.s.dudakAlt', { k: nf(q('lip_pressure_pa') / c.ambient_pressure_pa, 2) })),
      c.n_nozzle > 1 ? sat('ui.az.j.s.birlesme', 'jets_merge_over_de', v => nf(v, 2), 'D', T('ui.az.j.s.birlesmeAlt')) : { ad: T('ui.az.j.s.oran'), v: nf(c.expansion_ratio, 2), alt: TF('ui.az.j.s.oranAlt', { p: nf(c.exit_pressure_pa / BAR, 3) }) }];
  },
  ciz(kap, y) {
    const engel = y.field_reason ? T('ui.az.j.r.' + y.field_reason) : !y.bloklar ? T('ui.az.alanYok') : bagla(y.source_identity, y.motor); this.eksen(kap, y); if (engel) { kap.neden(engel); return; }
    const c = y.case, de = c.exit_diameter_m, dem = c.n_nozzle > 1, K = kesit(y.bloklar, { e: 2, d: 0 }), xs = -.4 * de, xe = y.mesh.jet_length_over_de * de, R = Math.min(y.mesh.ring_radius_m + 1.35 * de, Math.max(...y.bloklar.map(b => b.xyz[b.xyz.length - 2]).map(Math.abs), 1.35 * de) || 1.35 * de), A = () => { const a = ALAN[S.alan], [min, max] = aralik(K, xe, a.c); return { c: a.c, tam: T(a.tam), min, max, rampa: a.rampa, doyum: true }; };
    kap.ust.innerHTML = hap(Object.fromEntries(Object.entries(ALAN).map(([k, a]) => [k, T(a.ad)])), S.alan, T('ui.alanSec')) + hap({ harita: T('ui.az.j.harita'), uc3b: T('ui.az.j.uc3b') }, S.gor, T('ui.gorunumler')) + cubuk(A(), ALAN[S.alan].d); const [ha, hg] = kap.ust.querySelectorAll('.hap'), notYaz = () => kap.not([y.quantities.first_cell_length_over_de.reason === 'not_settled' ? T('ui.az.j.n.oturmadi') + ' ' + T('ui.az.j.n.oturmadi.' + (c.duration || 'standard')) : '', S.alan === 'temperature' ? TF('ui.az.j.n.hava', { m: nf(c.ambient_model_temperature_k), g: nf(c.air_temperature_k) }) : '', dem ? T('ui.az.j.n.taban') : '', T('ui.az.j.n.guven')].filter(Boolean).join(' '));
    let G = null, son = 0; const yeniden = () => { $('.an-cub', kap.ust).outerHTML = cubuk(A(), ALAN[S.alan].d); notYaz(); }; kap.birak(() => { son = -1; if (G) G.birak(); });
    const kur = async () => {
      const n = ++son; if (G) { G.birak(); G = null; } const eski = $('.an-3k', kap.kok); if (eski) eski.remove(); const yeni = document.createElement('div'); yeni.className = 'an-sahne'; kap.sahne.replaceWith(yeni); kap.sahne = yeni; kap.oku.textContent = '';
      if (S.gor === 'harita') { const s = this.harita(kap, y, K, { A, xs, xe, R }); G = { boya: () => s.ciz(), birak: () => s.birak() }; window.HRMAAnaliz.jet = s; return; }
      kap.oku.textContent = T('ui.az.j.ipucu3b'); try { const s = await jetSahnesi(yeni, { y, bloklar: y.bloklar, K, xs, xe, R }); if (!s) return; if (n !== son) { s.birak(); return; } G = s; } catch (e) { if (n === son) { const p = document.createElement('p'); p.className = 'an-neden'; p.textContent = e.message; yeni.replaceChildren(p); kap.oku.textContent = ''; } return; }
      G.boya(A()); const k = document.createElement('div'); k.className = 'an-3k'; k.innerHTML = `<label class="an-sur"><span>${esc(T('ui.az.j.enine'))}</span><input class="kaydir" type="range" min="0" max="1000"><b></b></label>`; yeni.after(k); const g = $('input', k), yaz = () => { S.x = g.value / 1000; const x = .02 * de + S.x * (xe - .04 * de); $('b', k).textContent = nf(x / de, 2) + ' D'; g.style.setProperty('--o', g.value / 10 + '%'); g.setAttribute('aria-label', T('ui.az.j.enine')); g.setAttribute('aria-valuetext', nf(x / de, 2) + ' D'); G.kes(x); }; g.value = Math.round(S.x * 1000); g.oninput = yaz; yaz();
    };
    hapBagla(ha, a => { S.alan = a; yeniden(); if (G) G.boya(A()); }); hapBagla(hg, a => { S.gor = a; kur(); }); notYaz(); kur();
  },
  harita(kap, y, K, { A, xs, xe, R }) {
    const c = y.case, de = c.exit_diameter_m, t = c.lip_thickness_m, dem = c.n_nozzle > 1, eks = merkezler(y).filter(q => Math.abs(q[1]) < 1e-9).map(q => q[0]), kon = icKontur(y, xs), Lh = deger('first_shock_over_de')(y);
    const govdeIci = (x, q) => x < 0 && eks.some(m => Math.abs(q - m) <= de / 2 + t), akista = (x, q) => x >= 0 || eks.some(m => { const r = Math.abs(q - m); let i = 1; while (i < kon.length - 1 && kon[i][0] < x) i++; return r <= kon[i][1]; });
    return new AlanSahnesi(kap.sahne, {
      sinir: [xs, xe], R, okuEl: kap.oku, ad: T('ui.az.j.gorsel'), bosOku: T('ui.az.imlecIpucu'),
      boya: (g, D, dpr) => { const a = A(); boya(g, D, K, a.c, a, dpr); g.save(); g.setTransform(1, 0, 0, 1, 0, 0); g.globalCompositeOperation = 'destination-in'; g.fillRect(D.X(xs) * dpr, D.Y(R) * dpr, (D.X(xe) - D.X(xs)) * dpr, (D.Y(-R) - D.Y(R)) * dpr); g.restore(); },
      ustu: D => {
        const n = v => v.toFixed(1); let s = ''; for (const m of eks) for (const i of [1, -1]) s += `<path d="${kon.map((q, k) => (k ? 'L' : 'M') + n(D.X(q[0])) + ' ' + n(D.Y(m + i * q[1]))).join('')}L${n(D.X(0))} ${n(D.Y(m + i * (de / 2 + t)))}L${n(D.X(xs))} ${n(D.Y(m + i * (de / 2 + t)))}Z" fill="#8d9399" stroke="#dfe3e6" stroke-width="1"/>`;
        const b = (y.jet_boundary_over_de || []).filter(q => q[0] >= 0 && q[0] * de <= xe), kenar = !dem || c.n_nozzle % 2 === 0 ? [1, -1] : [1]; for (const i of kenar) if (b.length > 1) s += `<path data-sinir d="${b.map((q, k) => (k ? 'L' : 'M') + n(D.X(q[0] * de)) + ' ' + n(D.Y(i * Math.min(q[1] * de, R)))).join('')}" fill="none" stroke="#fff" stroke-width="1.5" stroke-dasharray="6 4"/>`;
        if (Lh != null) for (const m of eks) s += `<path data-hucre d="M${n(D.X(Lh * de))} ${n(D.Y(m + de * .45))}V${n(D.Y(m - de * .45))}" stroke="#ffa63d" stroke-width="2"/>`;
        const cx = D.X(0), hx = Lh == null ? Infinity : D.X(Lh * de); s += etiket(D, 0, 0, T('ui.az.cikis'), `Ø${nf(de * MM, 1)} mm`, 'ust', cx < 70 ? 'start' : 'middle'); if (Lh != null) s += etiket(D, Lh * de, 0, T('ui.az.j.ilkSok'), `${nf(Lh, 2)} D`, 'alt', hx > D.W - 80 ? 'end' : 'middle'); if (b.length > 1 && D.W > 520) s += `<text x="${n(D.X(xe) - 6)}" y="${n(D.Y(Math.min(b[b.length - 1][1] * de, R)) - 8)}" text-anchor="end">${esc(T('ui.az.j.jetSiniri'))}</text>`; return s;
      },
      oku: (x, q, D) => { if (x < xs || x > xe || Math.abs(q) > R) return null; if (!akista(x, q)) return govdeIci(x, q) || !dem ? null : { x: D.X(x), y: D.Y(q), html: esc(T('ui.az.j.tabanOku')) }; const v = oku(K, 2, x, q); return v && { x: D.X(x), y: D.Y(q), html: okuma([['x', nf(x / de, 2), 'D'], ['r', nf(q / de, 2), 'D'], ...Object.values(ALAN).map(a => [T(a.ad), nf(v[a.c], a.d), a.b])]) }; }
    });
  },
  /* nozul ekseninde basınç: ilk hücrenin okunduğu eğri */
  eksen(kap, y) {
    const a = y.axis, i0 = a.x_over_de.findIndex(v => v >= 0), X = a.x_over_de.slice(i0), P = a.pressure_over_ambient.slice(i0), L = deger('first_shock_over_de')(y); if (y.status !== 'ok' || y.quantities.first_cell_length_over_de.reason === 'separation_expected') return;
    kap.altBaslik(T('ui.az.j.eksenBas')); grafik(kap.graf(), { x: X, y: P, xl: T('ui.az.j.xEksen'), yl: T('ui.az.j.pEksen'), renk: '#ffa63d', h: 190, okuEl: kap.oku2, ref: L == null ? [] : [{ x: L, ad: T('ui.az.j.ilkSok') }], oku: i => okuma([['x', nf(X[i], 2), 'D'], [T('ui.az.basinc'), nf(P[i], 2), T('ui.az.j.ortamKati')], [T('ui.mach'), nf(a.mach[i0 + i], 2)]]) });
  },
  ayrinti(y, ek) {
    const c = y.case, z = y.time, yz = v => TF('ui.az.a3.yuzde', { v: nf(100 * v, v < .001 ? 4 : 2) }), ad = { first_cell_length_over_de: 'ui.az.j.s.hucre', first_shock_over_de: 'ui.az.j.s.sok', jet_boundary_radius_over_de: 'ui.az.j.s.sinir' + (c.n_nozzle > 1 ? 'Demet' : ''), lip_pressure_pa: 'ui.az.j.s.dudak', jets_merge_over_de: 'ui.az.j.s.birlesme' };
    ek.metinler(T('ui.az.j.a.guven'), [T('ui.az.j.g.soguk'), T('ui.az.j.g.fark'), T('ui.az.j.g.sicak'), T('ui.az.j.g.taban'), T('ui.az.j.g.yan'), c.expansion_ratio < .95 ? TF('ui.az.j.g.fazla', { o: nf(c.expansion_ratio, 2), e: nf(c.separation_ratio, 2) }) : '']);
    ek.tablo(T('ui.az.j.a.oturma'), [T('ui.az.a3.olcu'), T('ui.az.j.a.degisim'), T('ui.az.j.a.sinir')], Object.entries(y.quantities).map(([k, q]) => [T(ad[k]), q.window_change_rel == null ? '–' : yz(q.window_change_rel), '≤ ' + yz(z.window_limit)]));
    ek.tablo(T('ui.az.a3.a.cozum'), [T('ui.az.a3.olcu'), T('ui.az.a3.a.deger')], [[T('ui.az.a3.a.hucre'), `${nf(y.mesh.cells)} × ${nf(y.sectors)}`], [T('ui.az.j.a.dudak'), nf(c.lip_thickness_m * MM, 2) + ' mm'], [T('ui.az.j.a.adim'), nf(z.steps)], [T('ui.az.j.a.zaman'), nf((z.settle + 2 * z.window) * z.unit_s * 1e3, 1) + ' ms'], [T('ui.az.j.a.ortalama'), nf(2 * z.window * z.unit_s * 1e3, 1) + ' ms'], [T('ui.az.j.a.yeniden'), nf(z.restarts)], [T('ui.az.j.a.kutle'), yz(Math.abs(y.mass.exit_to_inlet_rel))], [T('ui.az.j.a.bogulma'), yz(Math.abs(y.mass.to_choked_1d_rel))], [T('ui.az.j.a.sure'), sureYaz(y.timing_s.total)]]);
    const iz = z.trace.filter(q => say(q[2])); if (iz.length > 1) ek.cizim(T('ui.az.j.a.iz'), (g, ok) => grafik(g, { x: iz.map(q => q[0] * z.unit_s * 1e3), y: iz.map(q => q[1]), xl: T('ui.az.j.a.izX'), yl: T('ui.az.j.a.izY'), h: 190, okuEl: ok, ref: [{ x: z.settle * z.unit_s * 1e3, ad: T('ui.az.j.a.ortBas') }], oku: i => okuma([['t', nf(iz[i][0] * z.unit_s * 1e3, 2), 'ms'], [T('ui.az.j.ilkSok'), iz[i][1] == null ? null : nf(iz[i][1], 2), 'D']]) }));
    ek.metinler(T('ui.az.ay.modelde'), y.not_modelled.map(q => T('ui.az.j.m.' + q))); ek.metinler(T('ui.az.ay.varsayim'), [T('ui.az.j.v.tanim'), T('ui.az.j.v.sinir'), TF('ui.az.j.v.pp', { p: nf(c.prandtl_pack_cell_over_de, 2) }), c.n_nozzle > 1 ? T('ui.az.j.v.demet') : T('ui.az.j.v.dilim'), T('ui.az.j.v.hava')]);
  }
};
export default kart;
