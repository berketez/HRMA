/* Yakıt bloğunun 3B katısını zamanın port çapına göre yeniden kurar.
   motor.js'in kendi dönel katı kurucusu dışa açık değildir; aynı öznitelik
   düzenini (position, normal, uv, aS: sıcak yüz) kullanan dört yüzlü halka
   burada kurulur. Ölçü: CAD planının x aralığı ve dış çapı, port yanıttan. */
import { R3 } from '../sahne.js';
import { portHalkalari, yakitAraliklari } from './tanegeo.js';
const THREE = window.THREE;
function halka(a, b, ri, ro, S = 96) {
  const pos = [], nor = [], uv = [], sc = [], idx = [], yuz = (p, q, n, sicak) => { const t = pos.length / 3; for (const [x, r] of [p, q]) for (let j = 0; j <= S; j++) { const u = j / S * 2 * Math.PI, c = Math.cos(u), s = Math.sin(u); pos.push(x, r * c, r * s); nor.push(n[0], n[1] * c, n[1] * s); uv.push(j / S * 6, x / 46); sc.push(sicak); } for (let j = 0; j < S; j++) idx.push(t + j, t + j + S + 1, t + j + 1, t + j + 1, t + j + S + 1, t + j + S + 2); };
  yuz([a, ri], [b, ri], [0, -1], 1); yuz([b, ri], [b, ro], [1, 0], 1); yuz([b, ro], [a, ro], [0, 1], 0); yuz([a, ro], [a, ri], [-1, 0], 1);
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.setAttribute('aS', new THREE.Float32BufferAttribute(sc, 1)); g.setIndex(idx); return g;
}
/* çok portlu blok: ön ve arka yüz, dış yüz, her portun yüzü; halkalar mm */
function blok(a, b, R, halkalar) {
  const pos = [], nor = [], uv = [], sc = [], idx = [], V = h => h.map(q => new THREE.Vector2(q[0], q[1])), dis = V(Array.from({ length: 144 }, (_, i) => [R * Math.cos(i / 72 * Math.PI), R * Math.sin(i / 72 * Math.PI)])), del = halkalar.map(h => { const v = V(h); if (THREE.ShapeUtils.area(v) > 0) v.reverse(); return v; }), hep = [dis, ...del].flat(), uc = THREE.ShapeUtils.triangulateShape(dis, del);
  for (const [x, n] of [[a, -1], [b, 1]]) { const t = pos.length / 3; for (const v of hep) { pos.push(x, v.x, v.y); nor.push(n, 0, 0); uv.push(0, v.length() / 46); sc.push(1); } for (const f of uc) idx.push(t + f[0], t + f[n > 0 ? 1 : 2], t + f[n > 0 ? 2 : 1]); }
  [dis, ...del].forEach((h, k) => { const n = h.length, t = pos.length / 3; let s = 0; for (let i = 0; i <= n; i++) { const p = h[i % n], o = h[(i + n - 1) % n], q = h[(i + 1) % n], dy = q.y - o.y, dx = q.x - o.x, l = Math.hypot(dx, dy) || 1; if (i) s += p.distanceTo(h[i - 1]); for (const x of [a, b]) { pos.push(x, p.x, p.y); nor.push(0, dy / l, -dx / l); uv.push(s / 46, x / 46); sc.push(k ? 1 : 0); } } for (let i = 0; i < n; i++) { const u = t + 2 * i; idx.push(u, u + 1, u + 2, u + 2, u + 1, u + 3); } });
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.setAttribute('aS', new THREE.Float32BufferAttribute(sc, 1)); g.setIndex(idx); return g;
}
/* kesit yüzü: düzlemin kestiği yakıt şeritleri (portlar boş kalır) */
function yuzler(a, b, l) {
  const pos = [], idx = []; for (const [u, v] of l) { const t = pos.length / 3; pos.push(a, u, 0, b, u, 0, b, v, 0, a, v, 0); idx.push(t, t + 1, t + 2, t, t + 2, t + 3); } const n = pos.length / 3, g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(Array.from({ length: n * 3 }, (_, i) => i % 3 === 2 ? 1 : 0), 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(new Array(n * 2).fill(0), 2)); g.setAttribute('aS', new THREE.Float32BufferAttribute(new Array(n).fill(0), 1)); g.setIndex(idx); return g;
}
/* motor.js kesit yüzünü dönel profilden kurar; port düzeni olan blokta şeritler geçer */
function kapakBagla(motor) {
  if (motor.taneKapak) return; motor.taneKapak = 1; const asil = motor.kapakYap.bind(motor);
  motor.kapakYap = (p, d) => { asil(p, d); if (p.halkalar && d != null && p.kap.visible) { p.kap.geometry.dispose(); p.kap.geometry = yuzler(p.x0, p.x1, yakitAraliklari(p.halkalar, p.r1, d)); } };
}
/* motor: motor.js Motor; port: çap, mm; w: port düzeninde her portun yanan kalınlığı, mm */
export function portYaz(motor, tane, port, w) {
  const p = motor && motor.parca.find(q => q.ad === 'fuel_grain'); if (!p || !tane) return;
  if (tane.duzen) { p.kok.visible = p.goster; p.halkalar = portHalkalari(tane.duzen, w || {}); p.mesh.geometry.dispose(); p.mesh.geometry = blok(tane.a, tane.b, tane.R, p.halkalar); kapakBagla(motor); motor.kapakYap(p, motor.d < motor.R ? motor.d : null); R3.r.shadowMap.needsUpdate = true; return; }
  if (port == null) return; const ri = Math.min(port / 2, tane.R), bitti = tane.R - ri < .05; p.kok.visible = p.goster && !bitti; if (bitti) return;
  p.prof = [[tane.a, ri], [tane.b, ri], [tane.b, tane.R], [tane.a, tane.R]]; p.r0 = ri; p.mesh.geometry.dispose(); p.mesh.geometry = halka(tane.a, tane.b, ri, tane.R); motor.kapakYap(p, motor.d < motor.R ? motor.d : null); R3.r.shadowMap.needsUpdate = true;
}
/* i. ânın kalınlıkları: { port adı: mm } */
export const webAni = (Z, i) => Z && Z.web ? Object.fromEntries(Object.entries(Z.web).map(([k, v]) => [k, Math.max(0, v[Math.min(i, v.length - 1)] || 0)])) : null;
/* kesit alanı: gaz yoluna bakan astarların iç yüzü de seçili alanla renklenir */
export function astarlar(motor) { for (const p of motor.parca) if (p.rol === 'thermal') { p.mesh.geometry.dispose(); p.mesh.geometry = halka(p.x0, p.x1, p.r0, p.r1); } }
