/* Nozul eksenli (z, r) alan çizimi: 2B tuval + SVG yazılar.
   İki veri biçimi: hücre merkezli yapısal ızgara (CFD) ve düğümlü cidar ağı
   (FEA). Eksen üstü ve altı aynadır; ölçek iki yönde aynıdır. İmleç en yakın
   hücrenin ya da düğümün yayımlanan değerini okur. */
import { esc, nf, T } from '../cekirdek.js';
import { RAMPA } from '../sivi_veri.js';
const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
/* hiz: 3B sahnenin Mach rampası; gri metalin içinde seçilsin diye renkli, parlaklığı tekdüze artar.
   Emniyet katsayısı: mutlak çapalı üç durak (fea_panel.js SF eşikleri: 1 akma, 1,5 kabul, 3 doyum) */
export const DURAK = { sicak: RAMPA.sicak.map((r, i, l) => [i / (l.length - 1), r]), ay: RAMPA.ay.map((r, i, l) => [i / (l.length - 1), r]), hiz: ['#0c1f3f', '#14507a', '#1f8a9c', '#6cc3b0', '#cfe6b8', '#fff7d6'].map((r, i, l) => [i / (l.length - 1), r]), emniyet: [[0, '#d8483a'], [1 / 3, '#e0693f'], [.5, '#dfe95f'], [1, '#3f8f63']] };
export function renk(ad, f) { const s = DURAK[ad]; f = Math.max(0, Math.min(1, f)); let i = 1; while (i < s.length - 1 && s[i][0] < f) i++; const a = s[i - 1], b = s[i], k = (f - a[0]) / (b[0] - a[0]), p = hex(a[1]), q = hex(b[1]); return [0, 1, 2].map(j => p[j] + (q[j] - p[j]) * k); }
export const renkCss = ad => `linear-gradient(90deg,${DURAK[ad].map(([k, r]) => `${r} ${(k * 100).toFixed(1)}%`).join(',')})`;
const yakin = (l, v) => { let b = 0, d = Infinity; for (let i = 0; i < l.length; i++) { const q = Math.abs(l[i] - v); if (q < d) { d = q; b = i; } } return b; };

/* ---------- CFD: hücre merkezli ızgara ---------- */
export class Izgara {
  /* z[i][j], r[i][j], duvar[i] (kesitin cidar yarıçapı), deger[i][j] */
  constructor({ z, r, duvar }) { this.z = z; this.r = r; this.zc = z.map(s => s[0]); this.duvar = duvar; this.ni = z.length; this.nj = z[0].length; this.eta = r.map((s, i) => s.map(v => v / duvar[i])); }
  sinir() { return [this.zc[0], this.zc[this.ni - 1]]; }
  /* hücre merkezleri arasında iki yönlü doğrusal geçiş; piksel piksel boyanır */
  boya(c, D, deger, a, b, ad, dpr) {
    const { X, k, cy, W, H, dz } = D, g = c.createImageData(W * dpr, H * dpr), px = g.data, w = W * dpr, zc = this.zc, E = this.eta, n = this.ni, m = this.nj; const LUT = Array.from({ length: 256 }, (_, q) => renk(ad, q / 255)); let i = 0;
    const x0 = Math.max(0, Math.floor(X(D.z0) * dpr)), x1 = Math.min(w - 1, Math.ceil(X(D.z1) * dpr));
    for (let x = x0; x <= x1; x++) {
      const z = dz((x + .5) / dpr); while (i < n - 2 && zc[i + 1] < z) i++; const f = Math.max(0, Math.min(1, (z - zc[i]) / (zc[i + 1] - zc[i]))), R = D.duvar(z); if (R == null) continue;
      const ya = Math.max(0, Math.round((cy - R * k) * dpr)), yb = Math.min(H * dpr - 1, Math.round((cy + R * k) * dpr)); const e0 = E[i], e1 = E[i + 1], d0 = deger[i], d1 = deger[i + 1]; let j = 0, son = -1;
      for (let y = ya; y <= yb; y++) {
        const e = Math.abs((y + .5) / dpr - cy) / (R * k); if (e > 1.004) continue; if (son >= 0 && e < son) { while (j > 0 && e0[j] * (1 - f) + e1[j] * f > e) j--; } else while (j < m - 2 && e0[j + 1] * (1 - f) + e1[j + 1] * f < e) j++; son = e;
        const ea = e0[j] * (1 - f) + e1[j] * f, eb = e0[j + 1] * (1 - f) + e1[j + 1] * f, h = Math.max(0, Math.min(1, (e - ea) / (eb - ea))), va = d0[j] * (1 - f) + d1[j] * f, vb = d0[j + 1] * (1 - f) + d1[j + 1] * f, v = va + (vb - va) * h, q = LUT[Math.max(0, Math.min(255, Math.round((v - a) / ((b - a) || 1) * 255)))], o = (y * w + x) * 4; px[o] = q[0]; px[o + 1] = q[1]; px[o + 2] = q[2]; px[o + 3] = 255;
      }
    }
    c.putImageData(g, 0, 0);
  }
  /* eş değer eğrisi (yürüyen kareler, hücre merkezlerinde) */
  egri(deger, v) { const P = [], ara = (a, b, p, q) => { const t = (v - p) / (q - p); return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]; };
    for (let i = 0; i < this.ni - 1; i++) for (let j = 0; j < this.nj - 1; j++) { const n = [[i, j], [i + 1, j], [i + 1, j + 1], [i, j + 1]].map(([a, b]) => ({ p: [this.z[a][b], this.r[a][b]], d: deger[a][b] })), k = []; n.forEach((p, q) => { const s = n[(q + 1) % 4]; if ((p.d - v) * (s.d - v) < 0) k.push(ara(p.p, s.p, p.d, s.d)); }); if (k.length === 2) P.push(k); } return P; }
  oku(z, r) { const i = yakin(this.zc, z), j = yakin(this.r[i], Math.abs(r)); return { i, j, z: this.z[i][j], r: this.r[i][j] }; }
}

/* ---------- FEA: cidar ağı, düğüm değerleri [j][i] ---------- */
export class Ag {
  constructor(grid) { this.g = grid; this.ni = grid.ni; this.nj = grid.nj; }
  sinir() { let a = Infinity, b = -Infinity; this.g.x.forEach(s => s.forEach(v => { if (v < a) a = v; if (v > b) b = v; })); return [a, b]; }
  yaricap() { let b = 0; this.g.y.forEach(s => s.forEach(v => { if (v > b) b = v; })); return b; }
  /* Dörtgen başına dört düğümün ortalaması. Pikselden küçük elemanlar çizimde
     birleştirilir (adım i ve j); renk 96 basamağa ayrılıp tek yolda boyanır:
     24 bin elemanlı ağ yazılımsal çizimde de akıcı kalır. yalniz: [z0, z1] */
  boya(c, X, Y, deger, a, b, ad, yalniz) {
    const { x, y } = this.g, n = this.ni - 1, m = this.nj - 1, N = 96, yol = Array(N), boy = Math.abs(X(x[0][n]) - X(x[0][0])), kal = Math.hypot(X(x[m][0]) - X(x[0][0]), Y(y[m][0]) - Y(y[0][0])), si = Math.max(1, Math.floor(n / Math.ceil(boy))), sj = Math.max(1, Math.floor(m / Math.ceil(kal * 1.5)));
    for (let j = 0; j < m; j += sj) for (let i = 0; i < n; i += si) {
      const i1 = Math.min(n, i + si), j1 = Math.min(m, j + sj), xa = x[j][i], xb = x[j][i1]; if (yalniz && (xb < yalniz[0] || xa > yalniz[1])) continue; const v = [deger[j][i], deger[j][i1], deger[j1][i1], deger[j1][i]]; if (v.some(q => q == null)) continue;
      const q = Math.max(0, Math.min(N - 1, Math.round(((v[0] + v[1] + v[2] + v[3]) / 4 - a) / ((b - a) || 1) * (N - 1)))), p = yol[q] || (yol[q] = new Path2D()); for (const s of [1, -1]) { p.moveTo(X(xa), Y(s * y[j][i])); p.lineTo(X(xb), Y(s * y[j][i1])); p.lineTo(X(x[j1][i1]), Y(s * y[j1][i1])); p.lineTo(X(x[j1][i]), Y(s * y[j1][i])); p.closePath(); }
    }
    c.lineWidth = .7; c.lineJoin = 'bevel'; yol.forEach((p, q) => { const [r, g, w] = renk(ad, q / (N - 1)); c.fillStyle = c.strokeStyle = `rgb(${r | 0},${g | 0},${w | 0})`; c.fill(p, 'nonzero'); c.stroke(p); });
  }
  /* gaz boşluğu: iç yüzeyin çevrelediği alan */
  bosluk(c, X, Y, dolgu) { const { x, y } = this.g; c.beginPath(); for (let i = 0; i < this.ni; i++) c[i ? 'lineTo' : 'moveTo'](X(x[0][i]), Y(y[0][i])); for (let i = this.ni - 1; i >= 0; i--) c.lineTo(X(x[0][i]), Y(-y[0][i])); c.closePath(); c.fillStyle = dolgu; c.fill(); }
  oku(z, r) { const { x, y } = this.g; let b = null, d = Infinity; r = Math.abs(r); for (let j = 0; j < this.nj; j++) for (let i = 0; i < this.ni; i++) { const q = (x[j][i] - z) ** 2 + (y[j][i] - r) ** 2; if (q < d) { d = q; b = { i, j, z: x[j][i], r: y[j][i] }; } } if (b) b.uzak = Math.sqrt(d); return b; }
  enBuyuk(deger, enKucuk) { let b = null; deger.forEach((s, j) => s.forEach((v, i) => { if (v != null && (!b || (enKucuk ? v < b.v : v > b.v))) b = { v, i, j, z: this.g.x[j][i], r: this.g.y[j][i] }; })); return b; }
}

/* ---------- sahne ---------- */
export class AlanSahnesi {
  /* o: { sinir:[z0,z1], R, boya(c, D, dpr), ustu(D) -> svg, oku(z, r, D) -> html | '', okuEl, ad, pay } */
  constructor(kap, o) {
    this.kap = kap; this.o = o; kap.className = 'an-sahne'; kap.innerHTML = `<canvas role="img" aria-label="${esc(o.ad)}"></canvas><svg aria-hidden="true"></svg>`; this.c = kap.firstChild; this.s = kap.lastChild;
    let w = 0, h = 0; this.ro = new ResizeObserver(() => { if (kap.clientWidth === w && kap.clientHeight === h) return; w = kap.clientWidth; h = kap.clientHeight; this.ciz(); }); this.ro.observe(kap);
    kap.onpointermove = e => { if (!this.D) return; const k = kap.getBoundingClientRect(); this.imle(this.D.dz(e.clientX - k.left), (this.D.cy - (e.clientY - k.top)) / this.D.k); }; kap.onpointerleave = () => this.imle(null);
  }
  birak() { this.ro.disconnect(); }
  imle(z, r) { const im = this.s.querySelector('.an-im'); if (!im) return; const y = z == null ? null : this.o.oku(z, r, this.D); if (!y) { im.innerHTML = ''; this.o.okuEl.replaceChildren(); this.o.okuEl.append(this.o.bosOku || ''); return; } im.innerHTML = `<circle cx="${y.x.toFixed(1)}" cy="${y.y.toFixed(1)}" r="4.5" fill="none" stroke="#000" stroke-width="3.5"/><circle cx="${y.x.toFixed(1)}" cy="${y.y.toFixed(1)}" r="4.5" fill="none" stroke="#fff" stroke-width="1.6"/>`; this.o.okuEl.innerHTML = y.html; }
  ciz() {
    const W = this.kap.clientWidth, H = this.kap.clientHeight; if (!W || !H) return; const dpr = Math.min(2, devicePixelRatio || 1), [z0, z1] = this.o.sinir, p = Object.assign({ l: 14, r: 14, t: 34, b: 40 }, this.o.pay), k = Math.min((W - p.l - p.r) / (z1 - z0), (H - p.t - p.b) / (2 * this.o.R)), x0 = p.l + ((W - p.l - p.r) - (z1 - z0) * k) / 2, cy = p.t + (H - p.t - p.b) / 2;
    this.c.width = W * dpr; this.c.height = H * dpr; const D = this.D = { W, H, k, x0, cy, z0, z1, R: this.o.R, X: z => x0 + (z - z0) * k, Y: r => cy - r * k, dz: x => z0 + (x - x0) / k, duvar: this.o.duvar }, c = this.c.getContext('2d'); this.o.boya(c, D, dpr); this.s.setAttribute('viewBox', `0 0 ${W} ${H}`); this.s.innerHTML = `<path d="M${(D.X(z0) - 10).toFixed(1)} ${cy.toFixed(1)}H${(D.X(z1) + 10).toFixed(1)}" stroke="rgba(222,238,244,.34)" stroke-dasharray="14 4 3 4"/>` + this.o.ustu(D) + '<g class="an-im"></g>'; this.imle(null);
  }
}
/* ölçü etiketi: bütün etiketler çizimin üstünde ya da altında ortak satırda, noktaya ince çizgiyle bağlı */
export const etiket = (D, z, r, ad, alt, yer = 'ust', yasla = 'middle') => { const x = D.X(z), u = yer === 'ust' ? -1 : 1, y = D.Y(-u * r), ys = D.cy + u * D.R * D.k + u * (u < 0 ? 16 : 28), son = u < 0 ? ys + 6 : ys - 14; return `<path d="M${x.toFixed(1)} ${(y + u * 3).toFixed(1)}V${son.toFixed(1)}" stroke="rgba(222,238,244,.42)"/><text x="${x.toFixed(1)}" y="${ys.toFixed(1)}" text-anchor="${yasla}"><tspan>${esc(ad)}</tspan>${alt ? ` <tspan class="b">${esc(alt)}</tspan>` : ''}</text>`; };
/* Boğaz etiketinin yeri (etiket ≈ 118 px): üstte ortalı; çıkışınkine değecekse üstte çizginin
   solunda; olmazsa altta. Altta girişinkine de değecekse giriş etiketi yazılmaz (imleç okur). */
/* w, wc: boğaz ve çıkış etiketinin genişliği [px]; ortalanan etiket sahnenin sağından taşacaksa sola yaslanır */
export const bogazYeri = (D, zb, zc, w = 118, wc = 118) => { const b = D.X(zb), sag = D.X(zc) - wc - 6, sol = D.X(D.z0) + 124; return b + w / 2 < sag ? { yer: ['ust', 'middle'], giris: true } : b + 4 < sag ? { yer: ['ust', 'end'], giris: true } : b + w / 2 > D.W - 4 ? { yer: ['alt', 'end'], giris: b - w > sol } : b - w / 2 > sol ? { yer: ['alt', 'middle'], giris: true } : { yer: ['alt', 'start'], giris: b > sol }; };
export const cubuk = (A, d) => `<div class="cubuk an-cub"><span>${esc(A.tam)}</span><i style="background:${renkCss(A.rampa)}"></i><span class="s"><span>${nf(A.min, d)}</span><span>${nf((A.min + A.max) / 2, d)}</span><span>${A.doyum ? '≥ ' : ''}${nf(A.max, d)}</span></span></div>`;
export const okuma = l => l.filter(a => a[1] != null).map(([a, v, b]) => `${a ? `<span>${esc(a)}</span> ` : ''}${esc(v)}${b ? ` <span>${esc(b)}</span>` : ''}`).join('  ');
