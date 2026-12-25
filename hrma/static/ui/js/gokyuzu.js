/* Açılışın yıldızları (Berke 24 Ara 2026: "eski sürümlerde yıldızlar vardı").
   Süs noktası değil, gerçek gökyüzü: Fırlatma Sahası'nın da kullandığı Yale
   Parlak Yıldız Kataloğu (BSC5P: sağ açıklık, dik açıklık, görünür parlaklık).
   Kış göğü; Avcı (Orion) başlığın sağında, kuzey yukarıda, doğu solda.
   Durağandır. Katalog okunamazsa gök boş kalır, yerine nokta üretilmez. */
const D = Math.PI / 180;
/* bakış: ekranın (x, y) noktasına düşen gök noktası; olcek: genişliğin katı olarak bir radyan */
const BAKIS = { ra: 84 * D, dec: 1 * D, x: .815, y: .155, olcek: .42 };
let KATALOG = null;

async function katalog() {
  if (KATALOG) return KATALOG;
  const r = await fetch('/static/data/bsc5p_stars.bin'); if (!r.ok) throw new Error('HTTP ' + r.status);
  const b = await r.arrayBuffer(), v = new DataView(b), n = b.byteLength > 8 ? v.getUint32(4, true) : 0;
  if (!n || String.fromCharCode(...new Uint8Array(b, 0, 4)) !== 'BSC1' || b.byteLength < 8 + 12 * n) throw new Error('BSC1');
  return (KATALOG = Array.from({ length: n }, (_, i) => [0, 4, 8].map(k => v.getFloat32(8 + 12 * i + k, true))).filter(y => y.every(isFinite)));
}

/* Stereografik izdüşüm. Yarıçap ve donukluk parlaklık farkından (Pogson: 5 kadir = 100 kat). */
export function izdusum([ra, dec, kadir], W, H) {
  const a = ra * D - BAKIS.ra, d = dec * D, c = Math.sin(BAKIS.dec) * Math.sin(d) + Math.cos(BAKIS.dec) * Math.cos(d) * Math.cos(a); if (c < -.5) return null;
  const k = 2 / (1 + c) * BAKIS.olcek * W, isik = 10 ** (-.4 * (kadir - 6.5));
  return { x: BAKIS.x * W - k * Math.cos(d) * Math.sin(a), y: BAKIS.y * H - k * (Math.cos(BAKIS.dec) * Math.sin(d) - Math.sin(BAKIS.dec) * Math.cos(d) * Math.cos(a)), r: .5 * isik ** .2, o: Math.min(1, .3 * isik ** .19) };
}

export function gokyuzu(kap) {
  const cv = document.createElement('canvas'); cv.className = 'gok'; cv.setAttribute('aria-hidden', 'true'); kap.prepend(cv);
  katalog().then(L => {
    const ciz = () => {
      const W = kap.clientWidth, H = kap.clientHeight, q = Math.min(2, devicePixelRatio || 1); if (!W || !H) return;
      cv.width = Math.round(W * q); cv.height = Math.round(H * q); const g = cv.getContext('2d'); g.scale(q, q); g.fillStyle = '#e6efff'; let n = 0;
      for (const y of L) { const p = izdusum(y, W, H); if (!p || p.x < -3 || p.y < -3 || p.x > W + 3 || p.y > H + 3) continue; g.globalAlpha = p.o; g.beginPath(); g.arc(p.x, p.y, p.r, 0, 7); g.fill(); n++; }
      cv.dataset.yildiz = n;
    };
    new ResizeObserver(ciz).observe(kap); ciz();
  }).catch(e => console.warn('HRMA: star catalogue unavailable: ' + e.message));
}
