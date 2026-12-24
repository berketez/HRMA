/* Mimari, tasarım değişkeni, kütle kalemi ve kısıt adları. Anahtarlar sunucunun
   kendi adlarıdır; sözlükte olmayan ad gizlenmez, olduğu gibi yazılır. */
import { T } from '../cekirdek.js';
const ad = (on, k) => window.I18N.has(on + k) ? T(on + k) : k;
export const SINIF = c => T({ hybrid: 'ui.hibrit', solid: 'ui.kati', liquid: 'ui.sivi' }[c] || c);
export const degisken = k => ad('ui.tu.d.', k);
export const kutle = k => ad('ui.tu.m.', k);
export const kisit = k => ad('ui.tu.c.', k);
export const itici = p => String(p).split('/').map(x => ad('ui.tu.i.', x)).join(' / ');
/* 'liquid|lox/rp1|gas_generator|regenerative' → { itici, duzen, sinif } */
export function mimari(k) {
  const p = String(k).split('|');
  return { itici: itici(p[1]), duzen: p.slice(2).map(x => /-port$/.test(x) ? x.replace('-port', ' ' + T(x === '1-port' ? 'ui.tu.port1' : 'ui.tu.port')) : ad('ui.tu.o.', x)).join(', '), sinif: p[0] };
}
/* Proje adı: dosya adı kuralına uyar (harf, rakam, boşluk, tire) */
export const projeAdi = (p, ek) => (p.architecture.split('|').slice(1).join(' ') + (ek ? ' ' + ek : '')).replace(/[^A-Za-z0-9 .-]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 80);
/* Sınıf işareti: renk tek başına taşımaz, şekil de ayırır */
const SEKIL = { hybrid: r => `<circle r="${r}"/>`, solid: r => `<rect x="${-r * .9}" y="${-r * .9}" width="${r * 1.8}" height="${r * 1.8}" rx="1.5"/>`, liquid: r => `<path d="M0 ${-r * 1.2}L${r * 1.15} ${r * .85}H${-r * 1.15}Z"/>` };
export const RENK = { hybrid: 'var(--hib)', solid: 'var(--kat)', liquid: 'var(--siv)' };
export const sekil = (c, r) => SEKIL[c](r);
export const isaret = c => `<svg class="tis" viewBox="-7 -7 14 14" aria-hidden="true"><g fill="${RENK[c]}">${SEKIL[c](5)}</g></svg>`;
