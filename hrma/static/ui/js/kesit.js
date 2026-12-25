/* Kesit sahnesi: hesaplanan motorun CAD katıları, z = 0 kesiti; iç cidar
   seçilen istasyon alanıyla renkli. */
import { R3, SAHNE } from './sahne.js';
import { Motor, Bakis, isikKur } from './motor.js';
import { T } from './cekirdek.js';
const THREE = window.THREE;
export class KesitSahne {
  constructor(el, { bakis, sonra }) { this.el = el; this.bakis = bakis; this.sonra = sonra; this.yok = !!R3.yok; if (this.yok) { el.title = T('ui.webglYok'); return; } this.kay = SAHNE.ekle({ el, canli: () => false, kare: (dt, t, W, H) => this.kare(W, H) }); }
  /* kayit: motorKaydi(...); null ise sahne boşalır (eski motor ekranda kalmaz) */
  motor(kayit) {
    if (this.yok) return; if (this.m) this.m.grup.traverse(n => { if (n.geometry) n.geometry.dispose(); }); this.m = null; this.sahne = new THREE.Scene();
    if (kayit) { const m = this.m = new Motor(kayit, { tarama: .8, icYuz: true }); this.sahne.add(m.grup); isikKur(this.sahne, m, { ana: 1 }); m.patlat(0); m.gazTam = .01; m.kes(0); }
    this.ciz();
  }
  birak() { if (this.yok) return; this.motor(null); SAHNE.cikar(this.kay); }
  alan(A, L) { if (this.m) { this.m.alan(A ? x => A.renk(A.deger(Math.min(x, L))) : null); this.ciz(); } }
  ciz() { if (this.kay) this.kay.kirli = true; }
  kare(W, H) { if (!this.m) { R3.r.setRenderTarget(null); R3.r.clear(); return; } this.m.ates(0, 0, 0); const b = this.bakis(W / H); if (!this.b) this.b = new Bakis(b); else Object.assign(this.b, b); R3.ciz({ sahne: this.sahne, kam: this.b.kam(W, H), jet: this.m.jet, bloom: 0 }); if (this.sonra) this.sonra(this); }
  iz(x, r, th) { return this.b.iz(new THREE.Vector3(x, r * Math.cos(th), r * Math.sin(th)), this.el.clientWidth, this.el.clientHeight); }
}
