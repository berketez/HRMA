/* Cidar kesiti: FEA ağı gerçek ölçekte, en yüklü yer büyüteçte.
   Yapısal ve ısıl analiz aynı görseli kullanır; renk düğüm değerleridir. */
import { T, TF, nf, esc, say, malzemeTr } from '../cekirdek.js';
import { bogazYazi } from './kiyas.js';
import { AlanSahnesi, etiket, bogazYeri, okuma } from './alan.js';
/* o: { ag, deger, A:{min,max,rampa}, odak:{z,r}, okuEl, ad, satir(i,j), govde }
   govde: ağın nozulda iç yüzü gaz konturu değil, çizilen nozul gövdesi; en dar yer boğaz değildir. */
export function cidarSahnesi(el, o) {
  const [z0, z1] = o.ag.sinir(), R = o.ag.yaricap(), g = o.ag.g, ic = i => g.y[0][i], bog = g.y[0].indexOf(Math.min(...g.y[0])), n = o.ag.ni - 1; let B = null;
  const buyutec = D => { const c = o.odak(); if (!c) return null; const r = Math.max(46, Math.min(74, D.H * .17)), kal = Math.hypot(g.x[o.ag.nj - 1][c.i] - g.x[0][c.i], g.y[o.ag.nj - 1][c.i] - g.y[0][c.i]), k = Math.max(D.k * 1.5, r * 1.15 / kal), sag = D.X(c.z) < D.x0 + (z1 - z0) * D.k * .5; /* çıkışın sağı boşsa oraya, değilse gaz boşluğuna, odağın karşı yanına */
    if (D.W - D.X(z1) > 2 * r + 60) return { cx: D.X(z1) + r + 42, cy: D.cy, r, k, c, dis: true }; return { cx: Math.max(r + 6, Math.min(D.W - r - 6, D.X(c.z) + (sag ? 1 : -1) * (r + 60))), cy: D.cy, r, k, c }; };
  return new AlanSahnesi(el, {
    sinir: [z0, z1], R, okuEl: o.okuEl, ad: o.ad, bosOku: T('ui.az.imlecIpucu'),
    boya: (c, D, dpr) => { c.setTransform(dpr, 0, 0, dpr, 0, 0); o.ag.bosluk(c, D.X, D.Y, '#0e1012'); o.ag.boya(c, D.X, D.Y, o.deger(), o.A().min, o.A().max, o.A().rampa); B = buyutec(D); if (!B) return; c.save(); c.beginPath(); c.arc(B.cx, B.cy, B.r, 0, 7); c.clip(); c.fillStyle = '#060708'; c.fillRect(B.cx - B.r, B.cy - B.r, 2 * B.r, 2 * B.r); const X = z => B.cx + (z - B.c.z) * B.k, Y = r => B.cy - (r - B.c.r) * B.k, w = B.r / B.k; o.ag.boya(c, X, Y, o.deger(), o.A().min, o.A().max, o.A().rampa, [B.c.z - w * 1.1, B.c.z + w * 1.1]); c.restore(); c.setTransform(1, 0, 0, 1, 0, 0); },
    ustu: D => { let t = ''; if (B) { const m = TF('ui.az.buyutec', { k: nf(B.k / D.k, 1) }), sol = B.cx + B.r + 10 + m.length * 7.4 > D.W, x = D.X(B.c.z), y = D.Y(B.c.r), a = Math.atan2(B.cy - y, B.cx - x); t += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="6" fill="none" stroke="#fff" stroke-width="1.4"/><path d="M${(x + Math.cos(a) * 6).toFixed(1)} ${(y + Math.sin(a) * 6).toFixed(1)}L${(B.cx - Math.cos(a) * B.r).toFixed(1)} ${(B.cy - Math.sin(a) * B.r).toFixed(1)}" stroke="rgba(255,255,255,.55)"/><circle cx="${B.cx.toFixed(1)}" cy="${B.cy.toFixed(1)}" r="${B.r.toFixed(1)}" fill="none" stroke="rgba(255,255,255,.7)" stroke-width="1.4"/><text x="${(B.dis ? B.cx : sol ? B.cx - B.r - 10 : B.cx + B.r + 10).toFixed(1)}" y="${(B.dis ? B.cy + B.r + 20 : B.cy - 9).toFixed(1)}" text-anchor="${B.dis ? 'middle' : sol ? 'end' : 'start'}">${esc(m)}</text>`; }
      const ba = T(o.govde ? 'ui.az.govdeIc' : 'ui.p.bogaz'), bo = o.govde ? `Ø${nf(ic(bog) * 2e3, 2)} mm` : bogazYazi(ic(bog) * 2e3), ca = T(o.govde ? 'ui.az.govdeCikis' : 'ui.az.cikis'), co = `Ø${nf(ic(n) * 2e3, 2)} mm`, en = (a, b) => Math.max(118, (a.length + b.length + 1) * 7); /* 13 px yazıda harf başına 7 px */
      const by = bogazYeri(D, g.x[0][bog], g.x[0][n], en(ba, bo), en(ca, co)); return t + etiket(D, g.x[0][bog], ic(bog) + (g.y[o.ag.nj - 1][bog] - ic(bog)), ba, bo, ...by.yer) + etiket(D, g.x[0][n], g.y[o.ag.nj - 1][n], ca, co, 'ust', 'end') + (by.giris ? etiket(D, g.x[0][0], g.y[o.ag.nj - 1][0], T('ui.az.giris'), `Ø${nf(ic(0) * 2e3, 2)} mm`, 'alt', 'start') : ''); },
    oku: (z, r, D) => { const x = D.X(z), y = D.Y(r); let zz = z, rr = r; if (B && Math.hypot(x - B.cx, y - B.cy) < B.r) { zz = B.c.z + (x - B.cx) / B.k; rr = B.c.r - (y - B.cy) / B.k; } const q = o.ag.oku(zz, rr); if (!q || q.uzak * (zz === z ? D.k : B.k) > 14) return null; const buy = zz !== z; return { x: buy ? B.cx + (q.z - B.c.z) * B.k : D.X(q.z), y: buy ? B.cy - (q.r - B.c.r) * B.k : D.Y(Math.sign(r || 1) * q.r), html: okuma([['z', nf(q.z * 1e3, 1), 'mm'], ['r', nf(q.r * 1e3, 2), 'mm'], ...o.satir(q.i, q.j)]) }; }
  });
}
/* istasyon boyunca cidar içindeki en büyük (ya da en küçük) düğüm değeri */
export const istasyonUcu = (deger, kucuk) => deger[0].map((_, i) => { const l = deger.map(s => s[i]).filter(v => v != null); return l.length ? Math[kucuk ? 'min' : 'max'](...l) : null; });
/* sıralı düğüm değerinin q dilimi: renk ölçeğinin üstü tek noktalı tepeye bağlanmaz */
export const dilim = (deger, q) => { const l = deger.flat().filter(v => v != null).sort((a, b) => a - b); return l[Math.min(l.length - 1, Math.floor(q * l.length))]; };
/* nozulun eti: ağ, haznede motorun cidarını, nozulda çizilen cidarı taşır (yanıtın girdi künyesi, metre) */
export const nozulEti = f => { const n = ((f.meta || {}).girdiler || {}).nozul_cidari || {}; if (n.source === 'two_layer_stack' || !say(n.wall_m)) return ''; const v = nf(n.wall_m * 1e3, 2), w = say(n.one_piece_wall_m) ? n.one_piece_wall_m : n.thermal_wall_m; return n.part ? say(w) && Math.abs(w - n.wall_m) > 1e-5 ? TF('ui.az.yap.nozulMontaj', { v, p: n.part, w: nf(w * 1e3, 2) }) : TF('ui.az.yap.nozulGovde', { v, p: n.part }) : TF('ui.az.yap.nozulTek', { v }); };
/* malzeme anahtarının okunur adı (katı ve hibrit ekranlarının sözlüğü) */
export const malzeme = k => { const v = String(k || ''); return window.I18N.has('solid.mat.' + v) ? T('solid.mat.' + v) : / |\(/.test(v) ? malzemeTr(v) : v.replace(/_/g, ' '); };
