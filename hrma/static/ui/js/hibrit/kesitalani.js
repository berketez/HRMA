/* Çalışma alanının ortası: motorun CAD kesiti, üstünde oksitleyici tankı
   (aynı ölçekte), seçili ânın portu ve sıvı düzeyi. WebGL yoksa aynı
   profiller düz çizilir. */
import { $, T, nf, esc } from '../cekirdek.js';
import { bc } from '../bicim.js';
import { KesitSahne } from '../kesit.js';
import { motorKaydi } from './veri.js';
import { portYaz, astarlar } from './tane.js';
import { maddeRengi, RENK } from './cizimler.js';
export class KesitAlani {
  constructor(el, { onSec }) { this.el = el; this.sv = $('svg', el); this.i = 0; this.s = new KesitSahne(el, { bakis: () => ({ yaw: 0, pitch: 0, uzak: 6000, orto: this.h / this.k, hx: (this.w / 2 - this.x0) / this.k, hy: (this.cy - this.h / 2) / this.k, hz: 0 }) }); el.addEventListener('click', e => { if (!this.m || !this.X) return; const x = (e.clientX - el.getBoundingClientRect().left - this.x0) / this.k, b = this.bol.find(q => x >= q[1] && x < q[2]); if (b) onSec(b[0]); }); }
  /* model değişince: planı olmayan model sahneyi boşaltır */
  model(m) { this.m = m && m.K ? m : null; if (this.m) { const K = this.m.K, t = K.tane; this.bol = [['kapak', -K.FL, K.plaka], ['on', K.plaka, t ? t.a : K.xg], ...(t ? [['tane', t.a, t.b], ['arka', t.b, K.xg]] : []), ['yak', K.xg, K.xT - 4], ['bogaz', K.xT - 4, K.xT + 4], ['irak', K.xT + 4, K.L + 1]].filter(b => b[2] - b[1] > .5); } this.s.motor(this.m ? motorKaydi(this.m) : null); if (this.s.m) astarlar(this.s.m); this.boyut(); if (this.alan) this.renk(this.alan); this.an(this.i); }
  boyut() {
    const w = this.w = this.el.clientWidth, h = this.h = this.el.clientHeight; if (!this.m || !w || !h) { this.X = null; if (!this.m) this.sv.innerHTML = ''; return; } const K = this.m.K, z = this.m.Z, u = K.L + K.FL, dar = w < 560, sol = dar ? 14 : 30, sag = dar ? 14 : 30, kw = (w - sol - sag) / u;
    /* tank aynı ölçekte sığıyorsa çizilir; sığdırmak motoru yarıdan fazla küçültecekse çizilmez */
    const tL = z && z.duzey && z.tankBoy ? z.tankBoy * 1000 : 0, tD = tL ? z.tankCap * 1000 : 0, bos = 104, kt = tL ? Math.min(kw, (w - sol - sag) / (tL + 60), (h - bos - 48) / (2 * K.R + tD)) : 0; this.tank = tL && h > 250 && kt > .5 * Math.min(kw, (h - 78) / (2 * K.R)) ? [tL, tD] : null;
    this.k = this.tank ? kt : Math.min(kw, (h - 78) / (2 * K.R)); this.x0 = (w - u * this.k) / 2 + K.FL * this.k; this.X = x => this.x0 + x * this.k; const ust = this.tank ? tD * this.k : 0, dolu = 2 * K.R * this.k + ust + (this.tank ? 66 : 0); this.ty = this.tank ? Math.max(30, (h - dolu) / 2 - 2) : 0; this.cy = this.tank ? this.ty + ust + 66 + K.R * this.k : h / 2 + 8; this.s.ciz();
  }
  renk(A) { this.alan = A; if (!this.m) return; const g = this.m.K.xg; this.s.alan(A ? { renk: A.renk, deger: x => A.deger(Math.max(x, g)) } : null, this.m.K.L); }
  an(i) { this.i = i; const m = this.m; if (!m || !this.X) return; const z = m.Z; if (z && z.port && this.s.m) { portYaz(this.s.m, m.K.tane, z.port[Math.min(i, z.port.length - 1)]); this.s.ciz(); } this.ustCiz(); }
  sec(b) { this.secili = b; this.ustCiz(); }
  ustCiz() {
    const m = this.m; if (!m || !this.X) return; const K = m.K, z = m.Z, i = z ? Math.min(this.i, z.t.length - 1) : 0, v = k => z && z[k] ? z[k][i] : null, X = this.X, k = this.k, cy = this.cy, port = v('port') == null ? (K.tane ? K.tane.r0 * 2 : null) : v('port'), dar = this.w < 560; let s = '';
    if (this.s.yok) { s += K.parcalar.map(q => { let pr = q.geometry.profile_rz_mm; if (q.name === 'fuel_grain' && K.tane) { const ri = Math.min(port / 2, K.tane.R); if (K.tane.R - ri < .05) return ''; pr = [[K.tane.a, ri], [K.tane.b, ri], [K.tane.b, K.tane.R], [K.tane.a, K.tane.R]]; } return [1, -1].map(y => `<path data-parca="${esc(q.name)}" d="M${pr.map(a => X(a[0]).toFixed(1) + ' ' + (cy - y * a[1] * k).toFixed(1)).join('L')}Z" fill="${maddeRengi(q)}" stroke="#0a0b0c" stroke-width=".8"/>`).join(''); }).join(''); }
    s += `<path d="M${X(-K.FL) - 8} ${cy}H${X(K.L) + 14}" stroke="rgba(222,238,244,.45)" stroke-dasharray="14 4 3 4"/>`;
    if (this.tank) { const [tL, tD] = this.tank, W = tL * k, H = tD * k, x = Math.max(14, X(-K.FL)), y = this.ty, l = Math.min(1, z.duzey[i] / z.tankBoy) * W; this.tx = x; s += `<g data-tank><rect x="${x}" y="${y}" width="${W}" height="${H}" rx="${Math.min(22, H * .16)}" fill="#15171a" stroke="#8f959b" stroke-width="2"/><clipPath id="tkc"><rect x="${x + 2}" y="${y + 2}" width="${W - 4}" height="${H - 4}" rx="${Math.min(20, H * .15)}"/></clipPath><rect clip-path="url(#tkc)" x="${(x + W - l).toFixed(1)}" y="${y}" width="${l.toFixed(1)}" height="${H}" fill="#0d5e74"/><path clip-path="url(#tkc)" d="M${(x + W - l).toFixed(1)} ${y}v${H}" stroke="${RENK.soguk}" stroke-width="2"/></g>`;
      const hy = y + H / 2, hx = x + W + 26, ax = X(-K.FL), oy = y + H + 24; s += `<path d="M${x + W} ${hy}H${hx}V${oy}H${ax - 12}V${cy}H${ax}" fill="none" stroke="${RENK.soguk}" stroke-width="2" stroke-dasharray="7 5" opacity=".8"/>`;
      const tx = hx + 16, sat = [[T('ui.h.tank'), ''], [T('ui.h.basinc'), nf(v('pt'), 1) + ' bar'], [T('ui.sicaklik'), nf(v('Tt'), 1) + ' K'], [T('ui.h.sivi'), nf(v('sivi'), 2) + ' kg'], [T('ui.h.duzey'), nf(v('duzey') * 1000) + ' mm']]; if (this.w - tx > 130) sat.forEach((a, j) => { const yy = y + 14 + j * 19; s += a[1] ? `<text x="${tx}" y="${yy}">${esc(a[0])}</text><text class="b" x="${tx + 82}" y="${yy}">${esc(a[1])}</text>` : `<text class="bs" x="${tx}" y="${yy}">${esc(a[0])}</text>`; }); }
    const olc = (x, r, a, b, on, dx = 0) => { const y = cy + r * k + 17; s += `<path d="M${X(x)} ${cy + r * k + 3}v8" stroke="rgba(222,238,244,.5)"/><text x="${X(x) + dx}" y="${y + 7}" text-anchor="${on}">${esc(a)} <tspan font-family="var(--mono)" font-weight="500" fill="#eef3f5">${esc(b)}</tspan></text>`; };
    if (K.tane && port != null) olc((K.tane.a + K.tane.b) / 2, K.R, T('ui.h.port'), 'Ø' + bc('mm', port, 'mm'), 'middle'); if (!dar && v('pc') != null && (!K.tane || (K.tane.b - K.tane.a) / 2 * k > 230)) olc(K.tane ? K.tane.a : 0, K.R, T('ui.odaBasinci'), nf(v('pc'), 1) + ' bar', 'start', -6); if (!dar) { olc(K.L, K.Re + K.t, T('ui.p.cikis'), 'Ø' + bc('mm', m.de), 'end', 8); s += `<path d="M${X(K.xT)} ${cy - (K.Rt + K.t) * k - 3}V${cy - K.R * k - 12}" stroke="rgba(222,238,244,.5)"/><text x="${X(K.xT)}" y="${cy - K.R * k - 18}" text-anchor="end">${esc(T('ui.p.bogaz'))} <tspan font-family="var(--mono)" font-weight="500" fill="#eef3f5">Ø${bc('mm', m.dt)}</tspan></text>`; }
    const b = this.bol.find(q => q[0] === this.secili); if (b) s += `<path d="M${X(b[1])} ${this.h}V${cy - K.R * k - 6}M${X(b[2])} ${this.h}V${cy - K.R * k - 6}" stroke="rgba(222,238,244,.26)"/>`; this.sv.innerHTML = s;
  }
}
