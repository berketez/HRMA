/* Yanma sahnesinin camlı oksitleyici tankı. Boy, çap ve sıvı düzeyi hesabın
   serisindendir (veri.js: tankBoy, tankCap, duzey); ölçek motorla aynıdır.
   Uç halkaları görseldir: tank başlığının biçimi yanıtta yoktur. Sıvı,
   ivmenin bastırdığı uçta (motor tarafı, +x) durur. */
import { R3 } from '../sahne.js';
const THREE = window.THREE;
const silindir = (r, L, acik = false) => { const g = new THREE.CylinderGeometry(r, r, L, 96, 1, acik); g.rotateZ(-Math.PI / 2); return g; };
const mlz = o => new THREE.MeshPhysicalMaterial(Object.assign({ envMap: R3.ortam, metalness: 0, transparent: true, depthWrite: false }, o));
export class CamTank {
  /* L, D: mm; x: burun ucunun ekseni, y: tank ekseninin yüksekliği */
  constructor(L, D, x, y) {
    this.L = L; this.r = D / 2; this.x = x; this.y = y; const g = this.grup = new THREE.Group(), r = this.r, uc = Math.min(L * .02, r * .16), ekle = (geo, m, sira, px) => { const q = new THREE.Mesh(geo, m); q.position.set(px == null ? L / 2 : px, 0, 0); q.renderOrder = sira; g.add(q); return q; };
    ekle(silindir(r, L, true), mlz({ color: 0x7fa3b0, opacity: .09, roughness: .2, side: THREE.BackSide, envMapIntensity: .35 }), 10);
    this.s = ekle(silindir(r * .985, 1), mlz({ color: 0x064a5e, opacity: .9, roughness: .3, emissive: 0x03303e, envMapIntensity: .22 }), 11); this.yz = ekle(silindir(r * .985, Math.max(1, L * .003)), mlz({ color: 0x2aa9c4, opacity: .9, roughness: .15, emissive: 0x0b4f60, envMapIntensity: .3 }), 12);
    ekle(silindir(r, L, true), mlz({ color: 0xdfeff5, opacity: .07, roughness: .06, clearcoat: .8, clearcoatRoughness: .05, envMapIntensity: 1.1 }), 13);
    const celik = new THREE.MeshStandardMaterial({ color: new THREE.Color('#a9aeb4').convertSRGBToLinear(), metalness: 1, roughness: .32, envMap: R3.ortam, envMapIntensity: 1.1 }); for (const p of [-uc / 2, L + uc / 2]) { const q = ekle(silindir(r * 1.035, uc), celik, 0, p); q.castShadow = true; }
    g.position.set(x, y, 0); this.uc = uc; this.duzey(1);
  }
  duzey(o) { this.o = o = Math.max(0, Math.min(1, o)); const b = Math.max(.001, o * this.L), v = o > .0005; this.s.visible = this.yz.visible = v; this.s.scale.x = b; this.s.position.x = this.L - b / 2; this.yz.position.x = this.L - b; }
  birak() { this.grup.traverse(n => { if (n.geometry) n.geometry.dispose(); if (n.material) n.material.dispose(); }); }
}
