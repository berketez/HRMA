import { RAD } from './cekirdek.js';
/* ================= ÇIKIŞ DURUMU ve JET =================
   motor_viz3d.js readNozzleExit / plumeConeSpec / prandtlMeyerDeg / diamondVisibility ile AYNI bağıntılar.
   Girdi: çözücünün çıkış durumu (Me, pe, ve, Te, γ) ve ortam basıncı pa. */
export const pmDer = (m, g) => { if (!(m > 1)) return 0; const k = Math.sqrt((g + 1) / (g - 1)), q = Math.sqrt(m * m - 1); return (k * Math.atan(q / k) - Math.atan(q)) / RAD; };
export const alanOrani = (m, g) => Math.pow(2 / (g + 1) * (1 + .5 * (g - 1) * m * m), (g + 1) / (2 * (g - 1))) / m;
const elmasGor = p => { const d = Math.min(Math.abs(1 - p), 1); return d <= 0 ? 0 : Math.pow(d, .4); };
export function jetDurumu({ me, pe, pa, gamma: g, ve, tc, te, de, teta }) {
  const pr = pe / pa, mj2 = 2 / (g - 1) * (Math.pow(pr, (g - 1) / g) * (1 + .5 * (g - 1) * me * me) - 1);
  const mj = mj2 > 0 ? Math.sqrt(mj2) : me, dj = de * Math.sqrt(alanOrani(mj, g) / alanOrani(me, g));
  const T = te || tc / (1 + .5 * (g - 1) * me * me), don = pmDer(mj, g) - pmDer(me, g);
  return { me, pe, pa, pr, mj, dj, g, ve, te: T, tj: T * Math.pow(1 / pr, (g - 1) / g), de, re: de / 2,
    L: mj > 1.02 ? 1.306 * dj * Math.sqrt(mj * mj - 1) : 0, don, yari: Math.max(-12, Math.min(40, teta + don)), yariHam: teta + don, teta,
    elmas: elmasGor(pr), hal: pr > 1.05 ? 'eksik' : pr < .95 ? 'asiri' : 'uyumlu', cekirdek: 8 * de };
}
export const seriAra = (x, X, Y) => { if (x <= X[0]) return Y[0]; const n = X.length; if (x >= X[n - 1]) return Y[n - 1]; let a = 0, b = n - 1; while (b - a > 1) { const m = (a + b) >> 1; X[m] <= x ? a = m : b = m; } return Y[a] + (Y[b] - Y[a]) * (x - X[a]) / (X[b] - X[a]); };
/* akkor rengi: HRMA FLAME_COLOR_ANCHORS */
const AKKOR = [[800, 0, 0, 0], [1100, .45, .03, .01], [1600, .95, .22, .05], [2100, 1, .55, .16], [2700, 1, .85, .5], [3300, 1, 1, 1.05]];
export function akkor(T) { if (T <= 800) return [0, 0, 0]; if (T >= 3300) return [1, 1, 1.05]; let i = 1; while (AKKOR[i][0] < T) i++; const a = AKKOR[i - 1], b = AKKOR[i], f = (T - a[0]) / (b[0] - a[0]); return [1, 2, 3].map(j => a[j] + (b[j] - a[j]) * f); }

/* Prandtl–Pack doğrusal çözümü: eksenel simetrik jette basınç bozuntusu
   p'(x,r)/Δp = Σ 2 J0(μn r/R) / (μn J1(μn)) · cos(μn x / (R√(Mj²−1)));  birinci kip hücre boyunu verir: 2π/2,4048·R·β = 1,306·D·β.
   Kip sönümü (yüksek kiplerde ve aşağı akışta yumuşama) görseldir. */
export const PACK = (() => {
  const J = (n, x) => { let s = 0; const N = 48; for (let i = 0; i < N; i++) { const t = (i + .5) * Math.PI / N; s += Math.cos(n * t - x * Math.sin(t)); } return s / N; };
  const K = 26, mu = []; for (let n = 1; n <= K; n++) { let x = (n - .25) * Math.PI; for (let i = 0; i < 6; i++) x += J(0, x) / J(1, x); mu.push(x); }
  const W = 768, H = 64, XM = 13.06, v = new Float32Array(W * H), a = mu.map(m => 2 / (m * J(1, m))), j0 = [];
  for (let h = 0; h < H; h++) j0.push(mu.map((m, n) => a[n] * J(0, m * h / (H - 1))));
  for (let i = 0; i < W; i++) { const xi = i / (W - 1) * XM, sg = .03 + .0065 * xi, c = mu.map(m => Math.cos(m * xi) * Math.exp(-m * m * sg * sg / 2)); for (let h = 0; h < H; h++) { let s = 0; for (let n = 0; n < K; n++) s += j0[h][n] * c[n]; v[h * W + i] = s; } }
  return { W, H, XM, v, eksen: xi => v[Math.min(W - 1, Math.round(xi / XM * (W - 1)))] };
})();
