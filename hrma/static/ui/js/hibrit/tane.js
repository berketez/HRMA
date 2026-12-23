/* Yakıt bloğunun 3B katısını zamanın port çapına göre yeniden kurar.
   motor.js'in kendi dönel katı kurucusu dışa açık değildir; aynı öznitelik
   düzenini (position, normal, uv, aS: sıcak yüz) kullanan dört yüzlü halka
   burada kurulur. Ölçü: CAD planının x aralığı ve dış çapı, port yanıttan. */
import { R3 } from '../sahne.js';
const THREE = window.THREE;
function halka(a, b, ri, ro, S = 96) {
  const pos = [], nor = [], uv = [], sc = [], idx = [], yuz = (p, q, n, sicak) => { const t = pos.length / 3; for (const [x, r] of [p, q]) for (let j = 0; j <= S; j++) { const u = j / S * 2 * Math.PI, c = Math.cos(u), s = Math.sin(u); pos.push(x, r * c, r * s); nor.push(n[0], n[1] * c, n[1] * s); uv.push(j / S * 6, x / 46); sc.push(sicak); } for (let j = 0; j < S; j++) idx.push(t + j, t + j + S + 1, t + j + 1, t + j + 1, t + j + S + 1, t + j + S + 2); };
  yuz([a, ri], [b, ri], [0, -1], 1); yuz([b, ri], [b, ro], [1, 0], 1); yuz([b, ro], [a, ro], [0, 1], 0); yuz([a, ro], [a, ri], [-1, 0], 1);
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.setAttribute('aS', new THREE.Float32BufferAttribute(sc, 1)); g.setIndex(idx); return g;
}
/* motor: motor.js Motor; port: çap, mm */
export function portYaz(motor, tane, port) {
  const p = motor && motor.parca.find(q => q.ad === 'fuel_grain'); if (!p || !tane || port == null) return; const ri = Math.min(port / 2, tane.R), bitti = tane.R - ri < .05; p.kok.visible = p.goster && !bitti; if (bitti) return;
  p.prof = [[tane.a, ri], [tane.b, ri], [tane.b, tane.R], [tane.a, tane.R]]; p.r0 = ri; p.mesh.geometry.dispose(); p.mesh.geometry = halka(tane.a, tane.b, ri, tane.R); motor.kapakYap(p, motor.d < motor.R ? motor.d : null); R3.r.shadowMap.needsUpdate = true;
}
/* kesit alanı: gaz yoluna bakan astarların iç yüzü de seçili alanla renklenir */
export function astarlar(motor) { for (const p of motor.parca) if (p.rol === 'thermal') { p.mesh.geometry.dispose(); p.mesh.geometry = halka(p.x0, p.x1, p.r0, p.r1); } }
