/* Motor ekranından tasarım uzayına: hesaplanan motorun gereksinimi adres
   çubuğunda taşınır, ekran formu onunla açılır. Arama kendiliğinden başlamaz:
   kullanıcı sınıfı ve sınırları seçer. Bilinmeyen değer adrese yazılmaz, form
   alanı boş kalır. */
const YOL = '/yeni/tasarim';
const ALAN = [['itki', 'thrust_n'], ['sure', 'burn_time_s'], ['ortam', 'ambient_pressure_bar'], ['emniyet', 'safety_factor'], ['verim', 'liquid_combustion_efficiency_pct']];

export function gereksinimAdresi(g) {
  const q = new URLSearchParams(); ALAN.forEach(([k, a]) => { const v = g[a]; if (typeof v === 'number' && Number.isFinite(v) && v >= 0) q.set(k, String(+v.toPrecision(6))); });
  return YOL + '#' + q;
}
/* Hesaplanan motorun gereksinimi: ortalama itki = toplam itki / yanma süresi
   (tasarım uzayının kendi tanımı). Emniyet ve verim formdan gelir. */
export function motorGereksinimi(y, ek = {}) {
  const w = y.motor || y, s = w.burn_time, i = w.total_impulse, a = w.design_ambient || {};
  return Object.assign({ thrust_n: s > 0 && i > 0 ? i / s : undefined, burn_time_s: s, ambient_pressure_bar: a.pressure_bar }, ek);
}
/* Adresteki gereksinim; itki ve süre yoksa null */
export function gereksinimOku(hash) {
  const q = new URLSearchParams(String(hash).replace(/^#/, '')), g = {}; ALAN.forEach(([k, a]) => { const t = q.get(k), v = t === null || t === '' ? NaN : +t; if (Number.isFinite(v) && v >= 0) g[a] = v; });
  return g.thrust_n > 0 && g.burn_time_s > 0 ? g : null;
}
