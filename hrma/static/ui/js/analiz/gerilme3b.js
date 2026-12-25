/* 3B gerilme: motorun kendi parçaları HRMA'nın 3B sonlu eleman çözücüsüyle
   (/api/stress-jobs, hrma/api_gerilme.py). Ekran hesap yapmaz: hüküm satırları,
   programın sayısı ve alan sunucudan gelir. Alan çözücünün ağıdır; yüzey ve
   kesit düğüm değerlerinin aradeğeriyle boyanır. Işık rengi değiştirmez: sahnede
   görünen renk çubuktaki renktir. Titreşim ekranı (titresim.js) aynı sahneyi
   ve aynı iş yolunu kullanır. */
import { $, $$, T, TF, RAD, nf, say, esc, hap, hapBagla } from '../cekirdek.js';
import { R3, SAHNE } from '../sahne.js';
import { Bakis } from '../motor.js';
import { renk, cubuk, okuma } from './alan.js';
import { malzeme } from './cidar.js';
import { Durduruldu, gonder, retMetni } from './kosu.js';
import { kimlik, alanAl, bagla, bitisMetni } from './is.js';
const UC = '/api/stress-jobs', KAYIT = '/api/stress-results', ARALIK_MS = 400, KOPMA = 5, ML = () => window.I18N.lang;
export const HAL = { pass: 'iyi', warning: 'uyari', not_evaluated: 'bilgi', info: 'bilgi' };
const anahtar = (k, y) => window.I18N.has(k) ? T(k) : y;
/* küçük harfe çevrilmiş etiket (cümle içinde); kısaltmalar korunur */
const kucuk = s => /^[A-ZÇĞİÖŞÜ]{2}/.test(s) || /^\d/.test(s) ? s : s.charAt(0).toLocaleLowerCase(ML()) + s.slice(1);

/* ================= iş yolu ================= */
export function stresRet(y, kod) {
  if (y.error === 'stale_result') return T('ui.az.g3.bayat.' + y.code, y.message);
  const k = 'ui.az.g3.ret.' + ((y.refused || {}).code || y.error), p = (y.refused || y).params || {}, alan = (y.refused || y).field;
  if (window.I18N.has(k)) return TF(k, { alan: alan ? anahtar('ui.az.g3.f.' + alan, alan) : '', alt: say(p.low) ? nf(p.low, p.low % 1 ? 2 : 0) : '', ust: say(p.high) ? nf(p.high) : '' });
  return retMetni(y, kod);
}
const js = async (yol, sinyal, govde) => { const r = await fetch(yol, { method: govde === undefined ? 'GET' : 'POST', headers: govde === undefined ? {} : { 'Content-Type': 'application/json' }, body: govde === undefined ? undefined : JSON.stringify(govde), signal: sinyal }); let y; try { y = await r.json(); } catch (e) { throw new Error(TF('ui.az.yanitBozuk', { kod: r.status })); } return { ok: r.ok, kod: r.status, y }; };
/* bilinmeyen sayısı henüz belli değilse "– bilinmeyen" yazılmaz */
const adimMetni = p => { const n = (p.detail || {}).unknowns, m = TF('ui.az.g3.adim.' + p.stage, { b: nf(n) }); return say(n) ? m : m.replace(/,\s*–[^,]*/, ''); };
export async function stresKos(govde, h) {
  const b = await gonder(UC, govde, h.sinyal, { sinir: 0 }); if (b.kod !== 202) throw new Error(stresRet(b.y, b.kod));
  const a = b.y, kes = () => fetch(a.cancel_url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}', keepalive: true }); h.is(a.cancel_url); h.iptal(kes); h.sinyal.addEventListener('abort', () => { kes().catch(() => {}); }, { once: true });
  let kopuk = 0, d;
  for (;;) {
    await new Promise(t => setTimeout(t, ARALIK_MS)); if (h.sinyal.aborted) throw new Durduruldu();
    try { const r = await js(a.poll_url, h.sinyal); if (r.kod === 404) throw new Error(T('ui.az.is.kayip')); d = r.y; kopuk = 0; }
    catch (e) { if (h.sinyal.aborted) throw new Durduruldu(); if (!(e instanceof TypeError)) throw e; if (++kopuk >= KOPMA) throw new Error(TF('ui.baglantiYok', { neden: e.message })); continue; }
    const p = d.progress; if (p) h.ilerle(p.done || 0, p.total || 0, adimMetni(p)); if (d.state !== 'running') break;
  }
  if (d.state === 'cancelled') throw new Durduruldu(T('ui.az.is.durduruldu')); if (d.state !== 'done') throw new Error(bitisMetni(d));
  h.ilerle(0, 0, T('ui.az.is.field')); const s = await js(a.result_url, h.sinyal); if (!s.ok) throw new Error(stresRet(s.y, s.kod)); return alanli(s.y, a.field_url, h.sinyal);
}
const alanli = async (y, yol, sinyal) => Object.defineProperty(y, 'alan', { value: alanCoz(await alanAl(yol, sinyal), y.field) });

/* ================= ham alan ================= */
/* bayt dizisi → { dugum, eleman, govde, skaler: {id: dizi}, vektor: {id: dizi} } */
export function alanCoz(b, f) {
  if (!f || f.schema !== 'hrma-fe-field/1' || b.byteLength !== f.bytes) throw new Error(T('ui.az.alanYok')); const o = { skaler: {}, vektor: {} };
  f.arrays.forEach(a => { const n = a.count * a.width, d = a.dtype === 'f4' ? new Float32Array(b, a.offset, n) : new Uint32Array(b, a.offset, n), [t, id] = a.name.split(':'); if (id) o[t === 'scalar' ? 'skaler' : 'vektor'][id] = d; else o[{ nodes: 'dugum', elements: 'eleman', body: 'govde' }[t]] = d; }); return o;
}
/* tet10 (gmsh sırası; hrma/mesh/topology.py): yüzler ve sekiz alt dörtyüzlü */
const YUZ = [[0, 1, 2, 4, 5, 6], [0, 3, 1, 7, 9, 4], [1, 3, 2, 9, 8, 5], [2, 3, 0, 8, 7, 6]], ALT3 = [[0, 5, 3], [3, 4, 1], [5, 2, 4], [3, 5, 4]];
const ALT4 = [[0, 4, 6, 7], [1, 5, 4, 9], [2, 6, 5, 8], [3, 7, 8, 9], [6, 9, 4, 5], [6, 9, 5, 8], [6, 9, 8, 7], [6, 9, 7, 4]];
const ile = (m, x, y, z) => [m[0] * x + m[1] * y + m[2] * z, m[3] * x + m[4] * y + m[5] * z, m[6] * x + m[7] * y + m[8] * z];
const devrik = m => [m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8]];
/* Dış yüzler (alt üçgen düğümleri), k. kopya için: çizilen başka bir kopyanın
   yüzüyle çakışan yüz parçanın içindedir ve atılır. */
export function yuzey(A, kopya, gorunur, k = 0) {
  const E = A.eleman, N = A.dugum.length / 3, say3 = new Map(), n = E.length / 10;
  for (let e = 0; e < n; e++) { if (gorunur && !gorunur(A.govde[e])) continue; for (let f = 0; f < 4; f++) { const [a, b, c] = YUZ[f].slice(0, 3).map(i => E[e * 10 + i]).sort((p, q) => p - q), k3 = (a * N + b) * N + c; say3.set(k3, say3.has(k3) ? -1 : e * 4 + f); } }
  let l = [...say3.values()].filter(v => v >= 0);
  if (kopya && kopya.length > 1) {
    const X = A.dugum, or = v => { const y = YUZ[v & 3], e = (v >> 2) * 10; return [0, 1, 2].map(j => (X[E[e + y[0]] * 3 + j] + X[E[e + y[1]] * 3 + j] + X[E[e + y[2]] * 3 + j]) / 3); };
    let boy = 0; for (let i = 0; i < X.length; i++) boy = Math.max(boy, Math.abs(X[i])); const eps = boy * 2e-5, C = l.map(or), G = [0, .5].map(() => new Map());
    /* sınır yüzünün ağırlık merkezi başka bir kopyanınkine düşüyor mu (iki kaydırılmış ızgara) */
    const hucre = (p, s) => p.map(v => Math.round(v / eps + s)).join(); C.forEach((c, i) => [0, .5].forEach((s, g) => G[g].set(hucre(c, s), i)));
    const ic = new Set(), geri = devrik(kopya[k]); kopya.forEach((m, j) => j !== k && C.forEach(c => { const p = ile(geri, ...ile(m, ...c)); [0, .5].forEach((s, g) => { const i = G[g].get(hucre(p, s)); if (i !== undefined) ic.add(i); }); })); l = l.filter((_, i) => !ic.has(i));
  }
  const o = new Uint32Array(l.length * 12); let q = 0; l.forEach(v => { const y = YUZ[v & 3], e = (v >> 2) * 10; ALT3.forEach(t => t.forEach(i => { o[q++] = E[e + y[i]]; })); }); return o;
}
/* Kesit: düzlem n·x = d (kopyanın kendi çerçevesinde). Dönüş { p, v } üçgenler */
export function kesit(A, v, n, d, gorunur) {
  const X = A.dugum, E = A.eleman, N = X.length / 3, s = new Float32Array(N), p = [], w = []; for (let i = 0; i < N; i++) s[i] = n[0] * X[i * 3] + n[1] * X[i * 3 + 1] + n[2] * X[i * 3 + 2] - d;
  const ara = (a, b) => { const t = s[a] / (s[a] - s[b]); return [X[a * 3] + t * (X[b * 3] - X[a * 3]), X[a * 3 + 1] + t * (X[b * 3 + 1] - X[a * 3 + 1]), X[a * 3 + 2] + t * (X[b * 3 + 2] - X[a * 3 + 2]), v[a] + t * (v[b] - v[a])]; }, koy = (...q) => q.forEach(k => { p.push(k[0], k[1], k[2]); w.push(k[3]); });
  for (let e = 0; e < E.length; e += 10) {
    let art = false, eks = false; for (let i = 0; i < 10; i++) { if (s[E[e + i]] >= 0) art = true; else eks = true; } if (!art || !eks || (gorunur && !gorunur(A.govde[e / 10]))) continue;
    for (const t of ALT4) { const g = t.map(i => E[e + i]), P = g.filter(i => s[i] >= 0), M = g.filter(i => s[i] < 0); if (!P.length || !M.length) continue; if (P.length === 1 || M.length === 1) { const [a, b] = P.length === 1 ? [P[0], M] : [M[0], P]; koy(ara(a, b[0]), ara(a, b[1]), ara(a, b[2])); } else { const q = [ara(P[0], M[0]), ara(P[0], M[1]), ara(P[1], M[1]), ara(P[1], M[0])]; koy(q[0], q[1], q[2]); koy(q[0], q[2], q[3]); } }
  } return { p: new Float32Array(p), v: new Float32Array(w) };
}

/* Keskin kenarlar: iki yüzü 32°'den çok kırılan üçgen kenarı. Tek üçgenli kenar
   dilimlerin birleştiği yerdir (parçada kenar yoktur), çizilmez. */
export function kenarlar(tri, X, N = X.length / 3) {
  const M = new Map(), p = [], sinir = Math.cos(32 * Math.PI / 180); for (let i = 0; i < tri.length; i += 3) {
    const [a, b, c] = [tri[i], tri[i + 1], tri[i + 2]], u = [0, 1, 2].map(j => X[b * 3 + j] - X[a * 3 + j]), w = [0, 1, 2].map(j => X[c * 3 + j] - X[a * 3 + j]), n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]], L = Math.hypot(...n) || 1;
    for (const [q, r] of [[a, b], [b, c], [c, a]]) { const k = q < r ? q * N + r : r * N + q, e = M.get(k); if (!e) M.set(k, [n[0] / L, n[1] / L, n[2] / L]); else if (Math.abs(e[0] * n[0] + e[1] * n[1] + e[2] * n[2]) / L < sinir) p.push(X[q * 3], X[q * 3 + 1], X[q * 3 + 2], X[r * 3], X[r * 3 + 1], X[r * 3 + 2]); }
  } return new Float32Array(p);
}

/* Sahnenin ton eğrisi 3'ün üstündeki ışığı griye çeker (sahne.js, c > 3); açık uçta
   renk çubuktakinden ayrılmasın diye doğrusal değer burada kesilir: en çok 5/255 fark. */
const TON_UST = .96;

/* ================= sahne ================= */
const THREE = window.THREE;
/* sahne.js son geçişindeki ton eğrisinin tersi (sahne3b.js ile aynı bağıntı) */
const tersTon = y => { y = Math.min(.985, y); const a = 2.51 - 2.43 * y, b = .03 - .59 * y, c = -.14 * y; return (-b + Math.sqrt(b * b - 4 * a * c)) / (2 * a) / .78; }, dogrusal = s => s <= .04045 ? s / 12.92 : Math.pow((s + .055) / 1.055, 2.4);
export const webglYok = () => !!R3.yok || typeof THREE === 'undefined';
/* z eksenli parça ekranda motor ekseni gibi yatar */
const YATIK = [0, 0, 1, 1, 0, 0, 0, 1, 0], BIR = [1, 0, 0, 0, 1, 0, 0, 0, 1];
export class FeSahne {
  /* o: { alan, duzen (field), ad, okuEl, bosOku, deger() → { v, min, max, rampa }, satir(v, mm) → html, isaret() → { mm, ad } | null,
          sekil: { v, isaretY, isaretZ, boy } | null (kip şekli), bakis: [yaw, pitch], yakin (dilim sayısı), ortala (bunlardan kaçı ilk dilimin öbür yanında) } */
  constructor(el, o) {
    Object.assign(this, { el, o, kip: 'yok', oran: .5, yak: 1, yon: 1, sig: 1e9, ag: false, gizli: new Set(), yakinMi: !!o.yakin }); el.className = 'an-sahne an-3b'; el.innerHTML = '<svg aria-hidden="true"></svg>'; this.svg = el.firstChild; el.tabIndex = 0; el.setAttribute('role', 'img'); el.setAttribute('aria-label', o.ad); [this.yaw, this.pitch] = o.bakis.map(q => q * RAD);
    this.sahne = new THREE.Scene(); this.dunya = o.duzen.axis === 'z' ? YATIK : BIR; this.u = { lut: { value: null }, sinir: { value: new THREE.Vector2(0, 1) }, kn: { value: new THREE.Vector3(0, 0, 1) }, kd: { value: 1e9 } };
    const v = 'attribute float v;varying float w;varying vec3 q;void main(){w=v;vec4 k=modelMatrix*vec4(position,1.);q=k.xyz;gl_Position=projectionMatrix*viewMatrix*k;}', f = 'precision highp float;varying float w;varying vec3 q;uniform sampler2D lut;uniform vec2 sinir;uniform vec3 kn;uniform float kd;void main(){if(dot(q,kn)>kd)discard;float t=clamp((w-sinir.x)/max(sinir.y-sinir.x,1e-20),0.,1.);gl_FragColor=vec4(texture2D(lut,vec2((t*255.+.5)/256.,.5)).rgb,1.);}';
    this.mat = new THREE.ShaderMaterial({ side: THREE.DoubleSide, uniforms: this.u, vertexShader: v, fragmentShader: f, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }); this.kmat = new THREE.ShaderMaterial({ side: THREE.DoubleSide, uniforms: Object.assign({}, this.u, { kd: { value: 1e9 } }), vertexShader: v, fragmentShader: f, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
    const cizgi = (r, s) => new THREE.ShaderMaterial({ transparent: true, depthWrite: false, uniforms: { kn: this.u.kn, kd: this.u.kd }, vertexShader: 'varying vec3 q;void main(){vec4 k=modelMatrix*vec4(position,1.);q=k.xyz;gl_Position=projectionMatrix*viewMatrix*k;}', fragmentShader: `precision highp float;varying vec3 q;uniform vec3 kn;uniform float kd;void main(){if(dot(q,kn)>kd)discard;gl_FragColor=vec4(${r},${s});}` });
    this.kenarM = cizgi('vec3(.004)', '.85'); this.agM = cizgi('vec3(.004)', '.34'); this.golge = cizgi('vec3(.42,.46,.5)', '.5');
    this.grup = new THREE.Group(); this.kesG = new THREE.Group(); this.sahne.add(this.grup, this.kesG); this.kur(); this.boya(); this.kay3 = SAHNE.ekle({ el, canli: () => false, kare: (dt, t, W, H) => this.kare(W, H) }); this.bagla();
  }
  gor() { return this.gizli.size ? g => !this.gizli.has(g) : null; }
  kopyalar() { const k = this.o.duzen.copies; const n = this.o.yakin, o = this.o.ortala || 0; return this.yakinMi ? [...k.slice(k.length - o), ...k.slice(0, n - o)] : k; }
  matris(m) { const M = new THREE.Matrix4(), D = this.dunya, r = []; for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) r.push(D[i * 3] * m[j] + D[i * 3 + 1] * m[3 + j] + D[i * 3 + 2] * m[6 + j]); M.set(r[0], r[1], r[2], 0, r[3], r[4], r[5], 0, r[6], r[7], r[8], 0, 0, 0, 0, 1); return { M, r }; }
  bosalt(g) { [...g.children].forEach(n => { g.remove(n); if (n.geometry) n.geometry.dispose(); }); }
  /* kip şekli: simetri sınıfı aynada işareti çevirir; her kopyanın kaydırması ayrıdır */
  isaret(m) { const s = this.o.sekil; return s ? (m[4] < 0 ? s.isaretY : 1) * (m[8] < 0 ? s.isaretZ : 1) : 1; }
  konumlar(s) { const X = this.o.alan.dugum, S = this.o.sekil; if (!S) return X; const o = new Float32Array(X.length); for (let i = 0; i < o.length; i++) o[i] = X[i] + s * S.boy * S.v[i]; return o; }
  kur() {
    this.bosalt(this.grup); const A = this.o.alan, K = this.kopyalar(), D = this.o.deger().v, geo = {}, T3 = {}, S = this.o.sekil, tri3 = i => T3[i] || (T3[i] = yuzey(A, K, this.gor(), i)); this.tri = tri3(0); this.kop = K.map((m, i) => Object.assign(this.matris(m), { m, s: this.isaret(m), t: this.yakinMi ? i : 0 }));
    const cizgiGeo = p => { const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(p, 3)); return g; }, ham = S && cizgiGeo(kenarlar(this.tri, A.dugum));
    const al = (s, t) => { if (geo[s + '/' + t]) return geo[s + '/' + t]; const tri = tri3(t), X = this.konumlar(s), p = new Float32Array(tri.length * 3), v = new Float32Array(tri.length); for (let i = 0; i < tri.length; i++) { const j = tri[i] * 3; p[i * 3] = X[j]; p[i * 3 + 1] = X[j + 1]; p[i * 3 + 2] = X[j + 2]; v[i] = D[tri[i]]; } const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(p, 3)); g.setAttribute('v', new THREE.BufferAttribute(v, 1)); g.computeBoundingSphere(); return geo[s + '/' + t] = { g, t: tri, k: cizgiGeo(kenarlar(tri, X)), a: null }; };
    this.kop.forEach(c => { const q = al(c.s, c.t), koy = (n, sira) => { n.matrixAutoUpdate = false; n.matrix.copy(c.M); n.frustumCulled = false; n.renderOrder = sira; this.grup.add(n); return n; }; c.ag = koy(new THREE.Mesh(q.g, this.mat), 0); koy(new THREE.LineSegments(q.k, this.kenarM), 2); if (ham) koy(new THREE.LineSegments(ham, this.golge), 1); if (this.ag) { if (!q.a) q.a = this.agKenar(this.konumlar(c.s), q.t); koy(new THREE.LineSegments(q.a, this.agM), 1); } });
    this.kutu(); this.kes();
  }
  /* çözücünün eleman kenarları (köşe–köşe; dış yüzde) */
  agKenar(X, t) { const p = [], g = new Set(), N = X.length / 3, E = (a, b) => { const k = a < b ? a * N + b : b * N + a; if (g.has(k)) return; g.add(k); p.push(X[a * 3], X[a * 3 + 1], X[a * 3 + 2], X[b * 3], X[b * 3 + 1], X[b * 3 + 2]); }; for (let i = 0; i < t.length; i += 12) { const a = t[i], b = t[i + 5], c = t[i + 7], ab = t[i + 2], bc = t[i + 4], ca = t[i + 1]; [[a, ab], [ab, b], [b, bc], [bc, c], [c, ca], [ca, a]].forEach(q => E(...q)); } const o = new THREE.BufferGeometry(); o.setAttribute('position', new THREE.BufferAttribute(new Float32Array(p), 3)); return o; }
  /* orn: kameranın sığdıracağı yüzey noktaları (en çok 24 dilimden) */
  kutu() { const a = [9e9, 9e9, 9e9], b = a.map(v => -v), v = new THREE.Vector3(), orn = this.orn = [], cok = Math.max(1, Math.ceil(this.kop.length / 24)); this.kop.forEach((c, s) => { const p = c.ag.geometry.attributes.position, adim = Math.max(1, Math.floor(p.count / 1500)); for (let i = 0; i < p.count; i += adim) { v.fromBufferAttribute(p, i).applyMatrix4(c.M); if (s % cok === 0 && (i / adim) % 3 === 0) orn.push(v.clone()); [v.x, v.y, v.z].forEach((q, j) => { a[j] = Math.min(a[j], q); b[j] = Math.max(b[j], q); }); } }); this.k0 = a; this.k1 = b; }
  boya() { const A = this.o.deger(), v = new Float32Array(1024); for (let i = 0; i < 256; i++) v.set([...renk(A.rampa, i / 255).map(q => tersTon(Math.min(TON_UST, dogrusal(q / 255)))), 1], i * 4); if (this.u.lut.value) this.u.lut.value.dispose(); this.u.lut.value = R3.veri(v, 256, 1); this.kmat.uniforms.lut = this.u.lut; this.u.sinir.value.set(A.min, A.max); this.ciz(); }
  /* kesit düzlemi: boyuna z = d, enine x = d (dünya). Bakanın yanındaki yarı kalkar (yon), kesik yüz alanla boyanır */
  kes() {
    this.bosalt(this.kesG); const e = { yok: -1, enine: 0, boyuna: 2 }[this.kip]; if (e < 0) { this.u.kd.value = 1e9; this.ciz(); return; } const a = this.k0[e], b = this.k1[e], d = this.d = a + (b - a) * Math.max(.002, Math.min(.998, this.oran)), n = [0, 0, 0]; n[e] = this.yon; this.u.kn.value.set(...n); this.u.kd.value = this.yon * d + (b - a) * 1e-6; const D = this.o.deger().v;
    this.kop.forEach(c => { const yn = [0, 1, 2].map(j => c.r[e * 3 + j]), s = this.o.sekil, A = s ? Object.assign({}, this.o.alan, { dugum: this.konumlar(c.s) }) : this.o.alan, k = kesit(A, D, yn, d, this.gor()); if (!k.v.length) return; const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(k.p, 3)); g.setAttribute('v', new THREE.BufferAttribute(k.v, 1)); const m = new THREE.Mesh(g, this.kmat); m.matrixAutoUpdate = false; m.matrix.copy(c.M); m.frustumCulled = false; this.kesG.add(m); }); this.ciz();
  }
  yenile() { this.kur(); this.boya(); }
  kipYap(k, yer) { this.kip = k; const e = k === 'enine' ? 0 : 2, a = this.k0[e], b = this.k1[e]; this.oran = say(yer) ? Math.max(0, Math.min(1, (yer - a) / (b - a))) : .5; this.yon = this.g && this.g.p.position.getComponent(e) < (a + b) / 2 ? -1 : 1; this.kes(); this.sig = this.u.kd.value; }
  konum(t) { this.oran = t; this.kes(); return this.d; }
  ciz() { if (this.kay3) this.kay3.kirli = true; }
  /* sig: kamera kesitin ilk yerinde tutulan yarıya oturur; sürgü oynarken yakınlık değişmez.
     parça görüntüye oturur: yüzey noktaları izdüşürülür, uzaklık ve kayma düzeltilir */
  kamera(W, H) {
    const a = this.k0, b = this.k1, boy = Math.hypot(...a.map((v, i) => b[i] - v)), q = { yaw: this.yaw, pitch: this.pitch, uzak: boy * 3, hx: (a[0] + b[0]) / 2, hy: (a[1] + b[1]) / 2, hz: (a[2] + b[2]) / 2, fov: 20, sx: 0, sy: 0 }, N = this.orn.filter(v => v.dot(this.u.kn.value) <= this.sig + 1e-6); if (!this.g) this.g = new Bakis(q); let k;
    for (let n = 0; n < 4; n++) { Object.assign(this.g, q); const c = this.g.kam(W, H); k = [9, -9, 9, -9]; N.forEach(v => { const p = v.clone().project(c); k = [Math.min(k[0], p.x), Math.max(k[1], p.x), Math.min(k[2], p.y), Math.max(k[3], p.y)]; }); q.uzak *= Math.max((k[1] - k[0]) / 1.76, (k[3] - k[2]) / 1.66); } q.sx = -(k[0] + k[1]) / 4; q.sy = (k[2] + k[3]) / 4; q.uzak /= this.yak; Object.assign(this.g, q); const c = this.g.kam(W, H); c.near = Math.max(boy * .01, q.uzak - boy * 1.5); c.far = q.uzak + boy * 1.5; c.updateProjectionMatrix(); return c;
  }
  kare(W, H) { this.grup.updateMatrixWorld(true); this.kesG.updateMatrixWorld(true); R3.ciz({ sahne: this.sahne, kam: this.kamera(W, H), jet: null, poz: 1, bloom: 0 }); this.ust(); }
  iz(v) { return this.g.iz(v, this.el.clientWidth, this.el.clientHeight); }
  /* En yüksek yerin kopyası: kesitin tutulan yanında, bakana en yakın olanlardan
     önü açık ilki. Hepsi örtülüyse yer içeridedir ve etikette söylenir. */
  tepe() {
    const i = this.o.isaret && this.o.isaret(); if (!i || this.gizli.has(i.govde)) return null; const c = this.g.p.position, U = this.u, l = this.kop.map(k => new THREE.Vector3(...i.mm).applyMatrix4(k.M)).filter(v => v.dot(U.kn.value) <= U.kd.value + 1e-3).map(v => ({ v, u: v.distanceTo(c) })).sort((a, b) => a.u - b.u).slice(0, 4); if (!l.length) return null;
    const R = new THREE.Raycaster(), boy = Math.hypot(...this.k0.map((v, j) => this.k1[j] - v)), acik = q => { R.set(c, q.v.clone().sub(c).normalize()); const h = R.intersectObjects([...this.kesG.children, ...this.kop.map(k => k.ag)]).find(n => n.object.parent === this.kesG || n.point.dot(U.kn.value) <= U.kd.value); return !h || h.distance > q.u - boy * .004; }, en = l.find(acik);
    return en ? { ad: i.ad, v: en.v } : { ad: `${i.ad} (${T('ui.az.g3.iceride')})`, v: l[0].v, ic: true };
  }
  ust() {
    const W = this.el.clientWidth, H = this.el.clientHeight, t = this.tepe(); let s = ''; this.svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    if (t) { const [x, y] = this.iz(t.v), g = Math.min(W - 16, t.ad.length * 7.2 + 8), sol = x > W * .55, tx = sol ? Math.max(g + 6, Math.min(W - 6, x - 34)) : Math.min(W - g - 6, Math.max(6, x + 34)), ty = Math.max(18, y > H * .3 ? y - 44 : y + 52); this.tepeYer = [x, y]; s = `<g class="an-tepe"><path d="M${x.toFixed(1)} ${y.toFixed(1)}L${(sol ? tx + 4 : tx - 4).toFixed(1)} ${(ty - 4).toFixed(1)}" stroke="#000" stroke-width="3.4"/><path d="M${x.toFixed(1)} ${y.toFixed(1)}L${(sol ? tx + 4 : tx - 4).toFixed(1)} ${(ty - 4).toFixed(1)}" stroke="#fff" stroke-width="1.2"/><circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4" fill="${t.ic ? 'none' : '#fff'}" stroke="${t.ic ? '#fff' : '#000'}" stroke-width="1.6"/><text class="b" x="${tx.toFixed(1)}" y="${ty.toFixed(1)}" text-anchor="${sol ? 'end' : 'start'}">${esc(t.ad)}</text></g>`; }
    this.svg.innerHTML = s + '<g class="an-im"></g>'; this.nokta();
  }
  nokta() { const g = this.svg.querySelector('.an-im'); if (!g) return; if (!this.im) { g.innerHTML = ''; return; } const p = this.iz(this.im); g.innerHTML = [['#000', 3.5], ['#fff', 1.6]].map(([r, k]) => `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="4.5" fill="none" stroke="${r}" stroke-width="${k}"/>`).join(''); }
  /* imleç ışını: önce kesik yüz, sonra dış yüz; değer çizilen üçgenden (düğüm aradeğeri) */
  imle(px, py) {
    if (!this.g) return null; const R = new THREE.Raycaster(); R.setFromCamera(new THREE.Vector2(px / this.el.clientWidth * 2 - 1, 1 - py / this.el.clientHeight * 2), this.g.p); const U = this.u, h = R.intersectObjects([...this.kesG.children, ...this.kop.map(c => c.ag)]).find(q => q.object.parent === this.kesG || q.point.dot(U.kn.value) <= U.kd.value); this.im = h ? h.point.clone() : null; this.nokta();
    if (!h) { this.o.okuEl.textContent = this.o.bosOku; return null; } const p = h.object.geometry.attributes.position, v = h.object.geometry.attributes.v, V = [h.face.a, h.face.b, h.face.c], L = h.object.worldToLocal(h.point.clone()), b = THREE.Triangle.getBarycoord(L, ...V.map(i => new THREE.Vector3().fromBufferAttribute(p, i)), new THREE.Vector3()), d = V.reduce((a, i, j) => a + v.getX(i) * b.getComponent(j), 0); this.o.okuEl.innerHTML = this.o.satir(d, L); return { v: d, mm: [L.x, L.y, L.z] };
  }
  bagla() {
    const e = this.el; let b = null, bek = 0; e.onpointerdown = k => { if (k.button) return; b = [k.clientX, k.clientY, this.yaw, this.pitch]; e.setPointerCapture(k.pointerId); }; e.onpointermove = k => { if (b) { this.yaw = b[2] - (k.clientX - b[0]) * .0065; this.pitch = Math.max(-1.5, Math.min(1.5, b[3] + (k.clientY - b[1]) * .0065)); this.ciz(); return; } if (bek) return; const r = e.getBoundingClientRect(), x = k.clientX - r.left, y = k.clientY - r.top; bek = requestAnimationFrame(() => { bek = 0; if (e.isConnected) this.imle(x, y); }); }; e.onpointerup = e.onpointercancel = () => { b = null; }; e.onpointerleave = () => { this.im = null; this.nokta(); this.o.okuEl.textContent = this.o.bosOku; };
    e.addEventListener('wheel', k => { if (!k.ctrlKey && !k.metaKey) return; k.preventDefault(); this.yakin(Math.exp(-k.deltaY * .004)); }, { passive: false }); e.ondblclick = () => { this.yak = 1; this.ciz(); };
    e.onkeydown = k => { const a = 6 * RAD, y = { ArrowLeft: [-a, 0], ArrowRight: [a, 0], ArrowUp: [0, a], ArrowDown: [0, -a] }[k.key]; if (y) { k.preventDefault(); this.yaw += y[0]; this.pitch = Math.max(-1.5, Math.min(1.5, this.pitch + y[1])); this.ciz(); } else if (k.key === '+' || k.key === '=') this.yakin(1.15); else if (k.key === '-') this.yakin(1 / 1.15); };
  }
  yakin(k) { this.yak = Math.max(.4, Math.min(12, this.yak * k)); this.ciz(); }
  birak() { SAHNE.cikar(this.kay3); this.bosalt(this.grup); this.bosalt(this.kesG); if (this.u.lut.value) this.u.lut.value.dispose(); [this.mat, this.kmat, this.kenarM, this.agM, this.golge].forEach(m => m.dispose()); }
}

/* ================= sahne denetimleri (iki ekranda ortak) ================= */
/* o: { s, duzen, cizim: yeniden adlandırılan parçalar } */
export function denetimler(kap, s, duzen, secim) {
  const k = document.createElement('div'); k.className = 'an-3k an-g3k'; kap.sahne.after(k); const cok = duzen.copies.length > 1 && s.o.yakin && s.o.yakin < duzen.copies.length, B = duzen.bodies;
  k.innerHTML = hap({ yok: T('ui.az.g3.kesitYok'), boyuna: T('ui.az.a3.boyuna'), enine: T('ui.az.a3.enine') }, secim.kip, T('ui.az.a3.kesit')) + `<label class="an-sur"><input class="kaydir" type="range" min="0" max="1000" aria-label="${esc(T('ui.az.g3.kesitYeri'))}"><b></b></label>` + (cok ? hap({ yakin: T('ui.az.g3.yakin'), butun: T('ui.az.g3.butun') }, s.yakinMi ? 'yakin' : 'butun', T('ui.az.a3.bakis')) : '') + (B.length > 1 && B.length < 5 ? `<label class="an-gsec"><span>${esc(T('ui.az.g3.parcalar'))}</span><select>${['', ...B.keys()].map(i => `<option value="${i}">${esc(i === '' ? T('ui.az.g3.hepsi') : govdeAdi(B[i]))}</option>`).join('')}</select></label>` : '') + `<label class="an-gk"><input type="checkbox"><span>${esc(T('ui.az.g3.agGoster'))}</span></label>`;
  const [hk, hy] = $$('.hap', k), su = $('.an-sur', k), g = $('input', su), yaz = d => { $('b', su).textContent = nf(s.kip === 'enine' ? d - s.k0[0] : Math.abs(d) < .05 ? 0 : d, 1) + ' mm'; g.style.setProperty('--o', g.value / 10 + '%'); }; const kip = (a, yer) => { secim.kip = a; s.kipYap(a, yer); su.hidden = a === 'yok'; g.value = Math.round(1000 * s.oran); if (a !== 'yok') yaz(s.d); };
  g.oninput = () => yaz(s.konum(g.value / 1000)); hapBagla(hk, a => kip(a)); if (hy) hapBagla(hy, a => { s.yakinMi = a === 'yakin'; s.yak = 1; s.kur(); kip(s.kip, s.kip === 'yok' ? undefined : secim.yer); }); const se = $('select', k); if (se) se.onchange = () => { s.gizli = new Set(se.value === '' ? [] : [...B.keys()].filter(i => String(i) !== se.value)); s.kur(); if (s.kip !== 'yok') yaz(s.d); }; $('.an-gk input', k).onchange = e => { s.ag = e.target.checked; s.kur(); }; kip(secim.kip, secim.yer); return k;
}
export const govdeAdi = b => anahtar('ui.az.g3.govde.' + b, b.replace(/_/g, ' '));

/* ================= parça seçenekleri (motor başına bir kez sorulur) ================= */
const SEC = new WeakMap();
export async function hazirla(k) { if (SEC.has(k)) return; const r = await js(UC + '/parts', AbortSignal.timeout(60000), { motor_type: k.tur, results: k.sonuc }).catch(e => ({ ok: false, y: { message: e.message } })); let l = []; if (r.ok) { const s = await js(KAYIT, AbortSignal.timeout(10000), { source_identity: kimlik(k) }).catch(() => null); if (s && s.ok) l = s.y.results; } SEC.set(k, r.ok ? Object.assign(r.y, { kayitli: l }) : { hata: stresRet(r.y, r.kod) }); }
export const secenek = k => SEC.get(k);
export const kapaliNeden = (o, id) => T('ui.az.g3.kapali.' + o.parts[id].code, o.parts[id].code);
/* Kayıtlı sonuç düğmeleri; açma sunucuda bu motorla karşılaştırılır (409) */
export function kayitlilar(g, k, parca, yerlestir) {
  const o = secenek(k), l = ((o && o.kayitli) || []).filter(q => q.part === parca).slice(0, 4); if (!l.length) return; const d = document.createElement('div'); d.className = 'an-kay'; const p = document.createElement('p'); p.textContent = T('ui.az.g3.kayitli'); d.append(p);
  l.forEach(q => { const b = document.createElement('button'); b.type = 'button'; b.className = 'dug'; b.textContent = TF('ui.az.g3.kayitAc', { z: new Date(q.saved_at * 1e3).toLocaleString(ML() === 'tr' ? 'tr-TR' : 'en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }), a: kucuk(T('ui.az.g3.o.' + q.level)) }); b.onclick = async () => { b.disabled = true; try { const r = await js(`${KAYIT}/${q.id}/open`, AbortSignal.timeout(20000), { source_identity: kimlik(k) }); if (!r.ok) throw new Error(stresRet(r.y, r.kod)); yerlestir(Object.assign(await alanli(r.y, r.y.field_url, AbortSignal.timeout(60000)), { motor: k })); } catch (e) { p.textContent = e.message; b.disabled = false; } }; d.append(b); }); g.append(d);
}
export const kaydet = (k, y) => { const o = secenek(k); if (o && o.kayitli && y.saved_id) { o.kayitli = [{ id: y.saved_id, part: y.part, level: y.level, inputs: y.inputs, saved_at: Date.now() / 1e3 }, ...o.kayitli.filter(q => q.id !== y.saved_id)]; } };
/* sunucunun girdi tanımı → form alanı */
export const alanlari = (o, id) => o.parts[id].inputs.map(f => ({ id: f.id, ad: T('ui.az.g3.f.' + f.id), ipucu: anahtar('ui.az.g3.i.' + f.id, ''), birim: f.unit, ana: true, sec: f.kind === 'select' ? [...(f.value === null ? [['', T('ui.az.g3.secin')]] : []), ...f.options.map(q => [q, secAdi(f.id, q)])] : null, deger: f.value === null ? '' : typeof f.value === 'number' ? String(+f.value.toPrecision(6)) : f.value, yer: f.required ? '' : T('ui.az.g3.istege') }));
const secAdi = (id, q) => id === 'lug_material' ? malz(q) : T(`ui.az.g3.o.${id}.${q}`, q);
export const malz = k => malzeme(k);
export const duzeyAlani = () => ({ id: 'level', ad: T('ui.az.a3.f.level'), ipucu: T('ui.az.g3.i.level'), ana: true, sec: ['coarse', 'fine'].map(q => [q, T('ui.az.g3.o.' + q)]), deger: 'coarse' });
export const govdeKur = (k, id, v, o) => { const g = {}; o.parts[id].inputs.forEach(f => { const h = v[f.id]; if (h !== undefined && h !== '') g[f.id] = h; }); return { part: id, level: v.level, motor_type: k.tur, results: k.sonuc, inputs: g }; };

/* ================= hüküm ve satırlar ================= */
const PARCA = ['channel', 'plate', 'dome', 'flange', 'gimbal'], satirAd = r => T('ui.az.g3.r.' + r.id, r.id), S = { kip: 'yok', alan: '', parca: '' };
/* Parçaya göre ilk bakış [yaw, pitch], yakın görünümde dilim sayısı ve ilk kesit (cıvata ekseninden) */
const BAKIS = { channel: { b: [-114, 12], y: 6, o: 2 }, plate: { b: [62, 12] }, dome: { b: [-32, 16], kip: 'boyuna', yer: 0 }, flange: { b: [-34, 20], y: 3, kip: 'boyuna', yer: 0 }, gimbal: { b: [34, 14] } };
const nedeni = r => r.reason ? TF('ui.az.g3.n.' + r.reason, { v: nf(Math.abs(r.mesh_change_pct || 0), 1), hz: nf((r.params || {}).below_hz) }) : '';
const birim = r => r.unit === 'cycles' ? T('ui.az.g3.atesleme') : r.unit;
const deger = (r, v) => !say(v) ? '–' : r.id === 'cycle_life' ? `${nf(r.params.low)} – ${nf(r.params.high)}` : nf(v, r.unit === 'MPa' ? (Math.abs(v) < 100 ? 1 : 0) : Math.abs(v) < 100 ? 2 : 1);
export const hukumTon = y => y.verdict.status === 'warning' && y.rows.some(r => r.verdict === 'warning' && say(r.safety_factor) && r.safety_factor < 1) ? 'kotu' : HAL[y.verdict.status];
/* Tablonun altındaki söz, programın o motorda kullandığı formülü anlatır: iki
   terimli astar formülü (stress_primary_mpa) ve delikleri ağa girmeyen kademeli plaka ayrı cümledir */
const astar = y => { const m = y.motor && ((y.motor.sonuc || {}).motor || y.motor.sonuc), l = (((m || {}).structural_analysis || {}).chamber_structure || {}).wall_layers; return Array.isArray(l) ? l.find(q => q.role === 'liner') : null; };
const tabloNotu = y => { const l = y.part === 'channel' ? astar(y) : null; if (l && say(l.stress_primary_mpa) && say(l.safety_factor)) return TF('ui.az.g3.tabloNot.channelIki', { v: nf(l.safety_factor, 2) }); return T('ui.az.g3.tabloNot.' + (y.part === 'plate' && (y.not_modelled || []).includes('holes_by_efficiency') ? 'plateKademe' : y.part)); };
export default {
  id: 'gerilme3b', uc: () => UC, bolum: 'part', hazirla,
  uygun(k) { const o = secenek(k); if (!o) return null; return o.hata || (o.stale.length ? T('ui.az.g3.bayat.' + o.stale[0].code, o.stale[0].message) : PARCA.some(p => o.parts[p].available) ? null : T('ui.az.uymaz')); },
  alanlar(k) { const o = secenek(k); if (!o || o.hata) return []; const ilk = PARCA.find(p => o.parts[p].available), gor = new Set(); return [{ id: 'part', ad: T('ui.az.g3.f.part'), ana: true, sec: PARCA.map(p => [p, T('ui.az.g3.p.' + p) + (o.parts[p].available ? '' : ' – ' + T(o.parts[p].code === 'channel_other_coolant' ? 'ui.az.g3.cozulmezKisa' : 'ui.az.g3.yokKisa'))]), deger: ilk }, duzeyAlani(), ...PARCA.flatMap(p => alanlari(o, p)).filter(f => !gor.has(f.id) && gor.add(f.id))]; },
  sakla(v, k) { const o = secenek(k), g = {}; if (!o || o.hata) return g; const a = o.parts[v.part]; if (!a) return g; /* Titreşim kartı seçenekleri önce sordu, bu kart henüz kurulmadı */ PARCA.flatMap(p => o.parts[p].inputs).forEach(f => { g[f.id] = !(a.available && a.inputs.some(q => q.id === f.id)) || (f.id === 'required_cycles' && v.life === 'no'); }); g.level = !a.available; return g; },
  /* seçili parça bu motorda yoksa düğme yerine neden */
  engel(k, v) { const o = secenek(k); return o && !o.hata && o.parts[v.part] && !o.parts[v.part].available ? kapaliNeden(o, v.part) : null; },
  basla: v => T('ui.az.g3.basla.' + v.part), bosEk: (g, k, v, yerlestir) => kayitlilar(g, k, v.part, yerlestir),
  async kos(k, v, h) { const y = await stresKos(govdeKur(k, v.part, v, secenek(k)), h); kaydet(k, y); return Object.assign(y, { motor: k }); },
  hukum(y) {
    const L = y.rows.filter(r => r.verdict !== 'info'), al = s => L.filter(r => r.verdict === s), sf = r => say(r.safety_factor) ? TF('ui.az.g3.h.sf', { v: nf(r.safety_factor, 2), h: nf(r.target, 1) }) : '', en = l => l.slice().sort((a, b) => (a.safety_factor / a.target || 9e9) - (b.safety_factor / b.target || 9e9))[0]; let m;
    if (y.verdict.status === 'warning') { const r = en(al('warning')); m = TF(r.id === 'cycle_life' ? 'ui.az.g3.h.omur' : 'ui.az.g3.h.uyari', { ad: kucuk(satirAd(r)), sf: sf(r), a: nf((r.params || {}).low), b: nf((r.params || {}).high), n: nf(r.limit) }); }
    else if (y.verdict.status === 'pass' && al('pass').some(r => r.id === 'cycle_life')) { const r = al('pass').find(q => q.id === 'cycle_life'), g = en(al('pass').filter(q => q !== r)); m = TF('ui.az.g3.h.uygunOmur', { ad: kucuk(satirAd(g)), sf: sf(g), n: nf(r.limit), a: nf(r.params.low) }); }
    else if (y.verdict.status === 'pass') m = TF('ui.az.g3.h.uygun', { ad: kucuk(satirAd(en(al('pass')))), sf: sf(en(al('pass'))) });
    else { const r = al('not_evaluated')[0], g = en(al('pass')); m = !r ? T('ui.az.g3.h.yok') : g ? TF('ui.az.g3.h.yari', { ad: kucuk(satirAd(g)), sf: sf(g), ad2: kucuk(satirAd(r)), neden: kucuk(nedeni(r)) }) : TF('ui.az.g3.h.hukumsuz', { ad: kucuk(satirAd(r)), neden: kucuk(nedeni(r)) }); }
    return { ton: hukumTon(y), metin: m };
  },
  alt: y => TF('ui.az.g3.alt', { p: T('ui.az.g3.p.' + y.part), a: kucuk(T('ui.az.g3.o.' + y.level)), n: nf(y.mesh.n_elements), b: nf(y.mesh.n_dof) }),
  ozet: y => { if (y.verdict.status === 'not_evaluated') return '–'; const r = y.rows.filter(q => say(q.safety_factor) && q.verdict !== 'info').sort((a, b) => a.safety_factor / a.target - b.safety_factor / b.target)[0]; return r ? nf(r.safety_factor, 2) : '–'; },
  sayilar(y) {
    const J = y.rows.filter(r => r.verdict !== 'info' && say(r.safety_factor)).sort((a, b) => a.safety_factor / a.target - b.safety_factor / b.target), r = J[0], o = y.rows.find(q => q.id === 'cycle_life'), p = y.field.scalars[0], l = [];
    if (r) l.push({ ad: TF('ui.az.g3.s.emniyet', { ad: satirAd(r) }), v: nf(r.safety_factor, 2), alt: TF(say(r.program_safety_factor) ? 'ui.az.g3.s.hedef' : 'ui.az.g3.s.hedefYalniz', { h: nf(r.target, 1), p: nf(r.program_safety_factor, 2) }) });
    if (o) l.push({ ad: satirAd(o), v: say(o.value) ? deger(o, o.value) : null, yok: T('ui.az.g3.degerlendirilmedi'), dar: true, b: say(o.value) ? T('ui.az.g3.atesleme') : '', alt: !say(o.value) ? nedeni(o) : say(o.limit) ? TF('ui.az.g3.s.omurIstek', { n: nf(o.limit) }) : T('ui.az.g3.s.omurAlt') });
    l.push({ ad: T('ui.az.g3.s.tepe'), v: nf(p.peak.value), b: p.unit, alt: T('ui.az.g3.s.tepeAlt') }); const f = y.facts.find(q => ['deflection', 'pin_load', 'preload', 'hot_face', 'manifold_pressure'].includes(q.id)); if (f) l.push({ ad: T('ui.az.g3.k.' + f.id), v: nf(f.value, f.value < 10 ? 2 : f.value < 100 ? 1 : 0), b: f.unit, alt: f.id === 'hot_face' && say(f.program) ? TF('ui.az.g3.s.programSicak', { v: nf(f.program) }) : '' }); return l;
  },
  ciz(kap, y) {
    this.satirTablo(kap, y); import('../aktarim/cae.js').then(m => m.kartDugmesi(kap.kok, y)); const e = bagla(y.source_identity, y.motor); if (e) { kap.neden(e); return; } if (webglYok()) { kap.neden(T('ui.webglYok')); return; }
    const F = y.field, A = y.alan; if (!F.scalars.some(q => q.id === S.alan)) S.alan = F.scalars[0].id; const sk = () => F.scalars.find(q => q.id === S.alan), ol = () => { const q = sk(); return { v: A.skaler[q.id], min: q.min, max: q.scale_max, tam: T('ui.az.g3.alan.' + q.id + '.tam'), rampa: 'sicak', doyum: q.max > q.scale_max * 1.001 }; }, notu = () => sk().note ? T('ui.az.g3.tekil.' + sk().note) : '';
    kap.ust.innerHTML = (F.scalars.length > 1 ? hap(Object.fromEntries(F.scalars.map(q => [q.id, T('ui.az.g3.alan.' + q.id)])), S.alan, T('ui.alanSec')) : '') + cubuk(ol(), 0);
    const B = BAKIS[y.part]; if (S.parca !== y.part) Object.assign(S, { parca: y.part, kip: B.kip || 'yok', yer: B.yer }); const eg = F.axis === 'x' ? 'x' : 'z', s = new FeSahne(kap.sahne, { alan: A, duzen: F, ad: TF('ui.az.g3.gorselAd', { p: T('ui.az.g3.p.' + y.part) }), okuEl: kap.oku, bosOku: T('ui.az.g3.ipucu'), bakis: B.b, yakin: B.y || 0, ortala: B.o, deger: ol, isaret: () => { const q = sk(); return { mm: q.peak.xyz_mm, govde: this.govdesi(A, q.peak.node), ad: TF('ui.az.g3.tepeAd', { v: nf(q.peak.value), b: q.unit }) }; },
      satir: (v, p) => okuma([[T('ui.az.g3.alan.' + S.alan), nf(v, 1), sk().unit], ...(y.part === 'gimbal' ? [['x', nf(p.x, 1), 'mm'], ['y', nf(p.y, 1), 'mm']] : [['r', nf(eg === 'z' ? Math.hypot(p.x, p.y) : Math.hypot(p.y, p.z), 2), 'mm'], [eg, nf(p[eg], 2), 'mm']])]) });
    kap.oku.textContent = T('ui.az.g3.ipucu'); kap.birak(() => s.birak()); kap.not(notu()); denetimler(kap, s, F, S); if ($('.hap', kap.ust)) hapBagla($('.hap', kap.ust), a => { S.alan = a; $('.an-cub', kap.ust).outerHTML = cubuk(ol(), 0); s.yenile(); kap.not(notu()); }); window.HRMAAnaliz.gerilme = s;
  },
  govdesi(A, n) { for (let i = 0; i < A.eleman.length; i++) if (A.eleman[i] === n) return A.govde[Math.floor(i / 10)]; return -1; },
  /* denetim tablosu: 3B, sınır, emniyet, programın sayısı, fark, sonuç */
  satirTablo(kap, y) {
    const s = document.createElement('section'); s.className = 'an-g3t'; s.innerHTML = '<h3></h3><div class="an-tk"><table class="ceat"><thead><tr></tr></thead><tbody></tbody></table></div><p class="an-not"></p>'; $('h3', s).textContent = T('ui.az.g3.denetimler'); $('.an-not', s).textContent = tabloNotu(y); ['denetim', 'uc', 'sinir', 'emniyet', 'program', 'fark', 'sonuc'].forEach(k => { const t = document.createElement('th'); t.textContent = T('ui.az.g3.t.' + k); $('thead tr', s).append(t); });
    y.rows.forEach(r => { const t = document.createElement('tr'); t.className = 'g3-' + r.verdict; t.dataset.satir = r.id; const b = birim(r), u = v => say(v) ? `${deger(r, v)}${b ? ' ' + b : ''}` : '–'; [satirAd(r), u(r.value), say(r.limit) ? r.id === 'cycle_life' ? nf(r.limit) + ' ' + b : u(r.limit) : '–', say(r.safety_factor) ? TF('ui.az.g3.t.sfHedef', { v: nf(r.safety_factor, 2), h: nf(r.target, 1) }) : '–', say(r.program_value) ? u(r.program_value) + (say(r.program_safety_factor) ? ` (${nf(r.program_safety_factor, 2)})` : '') : '–', say(r.difference_pct) && r.id !== 'lug_bearing' ? (r.difference_pct > 0 ? '+' : r.difference_pct < 0 ? '−' : '') + TF('ui.az.a3.yuzde', { v: nf(Math.abs(r.difference_pct), Math.abs(r.difference_pct) < 10 ? 1 : 0) }) : '–', this.sonuc(r)].forEach((m, i) => { const d = document.createElement('td'); d.textContent = m; if (i === 6) d.className = 'g3-s'; t.append(d); }); $('tbody', s).append(t); }); $('.an-ay', kap.kok).before(s);
  },
  sonuc(r) { const e = r.id === 'pressure_thermal' && r.params.yields ? T(r.params.shakedown < 1 ? 'ui.az.g3.akar' : 'ui.az.g3.akarIlk') : r.id === 'hole_peak' && r.params.yields ? T('ui.az.g3.yerelAkma') : r.id === 'lug_bearing_inner' ? TF('ui.az.g3.pimEgilir', { v: nf(r.params.times, 1) }) : ''; return T('ui.az.g3.v.' + r.verdict) + (e ? ': ' + kucuk(e) : r.verdict === 'info' ? '' : r.reason ? ': ' + kucuk(nedeni(r)) : ''); },
  ayrinti: (y, ek) => ayrintiYaz(y, ek)
};
export function ayrintiYaz(y, ek) {
  const d = q => typeof q.value === 'string' ? `${q.value}${q.unit ? ', ' + q.unit : ''}` : `${nf(q.value, Math.abs(q.value) < 10 && q.value % 1 ? 2 : Math.abs(q.value) < 1000 && q.value % 1 ? 1 : 0)}${q.unit ? ' ' + q.unit : ''}`;
  ek.tablo(T('ui.az.g3.a.vaka'), [T('ui.az.a3.olcu'), T('ui.az.a3.a.deger')], [...y.facts.map(q => [T('ui.az.g3.k.' + q.id, q.id), d(q)]), [T('ui.az.g3.k.malzeme'), y.materials.map(malz).join(', ')], ...(y.load_case ? [[T('ui.az.g3.k.yukHali'), T('ui.az.g3.yuk.' + y.load_case, y.load_case)]] : []), ...(y.joint ? [[T('ui.az.g3.k.birlesim'), T('ui.az.g3.birlesim.' + y.joint, y.joint)]] : [])]);
  ek.tablo(T('ui.az.g3.a.cozum'), [T('ui.az.a3.olcu'), T('ui.az.a3.a.deger')], [[T('ui.az.g3.k.bilinmeyen'), nf(y.mesh.n_dof) + (y.mesh.coarse_n_dof ? ` (${TF('ui.az.g3.k.kabaAg', { n: nf(y.mesh.coarse_n_dof) })})` : '')], ...y.rows.filter(r => say(r.mesh_change_pct)).map(r => [TF('ui.az.g3.k.agFarki', { ad: satirAd(r) }), TF('ui.az.a3.yuzde', { v: nf(Math.abs(r.mesh_change_pct), 2) })]), ...(say(y.equilibrium_rel_error) ? [[T('ui.az.g3.k.denge'), y.equilibrium_rel_error.toExponential(1).replace('.', ML() === 'tr' ? ',' : '.')]] : []), [T('ui.az.g3.k.sure'), nf(y.elapsed_s, 1) + ' s'], [T('ui.az.g3.k.kayit'), y.saved_id ? T('ui.az.g3.k.kayitVar') : T('ui.az.g3.k.kayitYok') + (y.save_error ? ': ' + y.save_error : '')]]);
  ek.metinler(T('ui.az.ay.varsayim'), y.assumptions.map(a => TF('ui.az.g3.varsay.' + a.code, { v: Array.isArray(a.value) ? a.value.map(q => typeof q === 'number' ? nf(q, 2) : q).join('–') : say(a.value) ? nf(a.value, a.value % 1 ? 2 : 0) : '', b: a.unit }))); ek.metinler(T('ui.az.ay.modelde'), y.not_modelled.map(q => T('ui.az.g3.m.' + q, q))); if (y.left_out) ek.metinler(T('ui.az.g3.a.disarida'), y.left_out.map(q => anahtar('ui.az.g3.govde.' + q, q.replace(/_/g, ' '))));
}
