/* Çare arama: araç çalkantıyla kararsızsa ya da kanat kuralı hiçbir açıklıkla
   marjı tutturamıyorsa burundaki faydalı yük adım adım büyütülür. Her adım
   6-DOF ucunda gerçekten uçurulur; hükmü "kararlı" olan ilk adım yazılır.
   Aracın alanları değişmez, bulunan değerleri kullanıcı uygular.
   Yük yetmezse gövde de uzatılır. Boy elle girilince panel motorun kütle
   yerleşimini bırakır (sixdof_panel.js bilesenYerlesimi); bu yüzden uzun
   gövde bileşen tablosuyla uçurulur ve uygulanınca ekran Bileşen'e geçer. */
import { T, TF, nf, say } from '../cekirdek.js';
import { GECERSIZ, perdeKapatir } from './model.js';
import * as K from './kose.js';

/* eklenen yük / kalkış kütlesi, küçükten büyüğe. HRMA seçimi, kaynaklı bir tasarım kuralı değil. */
export const ADIMLAR = [.07, .14, .21, .28, .35, .45];
/* [gövde boyuna, kalkış kütlesine] eklenen oran; yalnız yük yetmediğinde */
export const UZUN = [[.5, .14], [.5, .21], [.75, .21], [1, .21], [1, .28]];
/* hücum açısı sınırı aşılırsa aynı araç daha az rüzgârda da denenir, m/s */
export const RUZGAR = [2, 0];
const ALAN = { boy: 'sd_body_l', yuk: 'sd_payload_m', yer: 'sd_payload_x', ruzgar: 'sd_wind' };
const yuvarla = (v, adim) => Math.ceil(v / adim - 1e-9) * adim;
const calkantili = y => { const b = y && y.calkanti && y.calkanti.yayim; return !!b && GECERSIZ.includes(b.neden_kodu); };
/* hangi ret ya da hüküm için aranır; perde yetiyorsa önce o önerilir, bileşen kipinde kütle tablodan gelir */
export const careVar = U => !!U.tamGovde && !K.bilesenKipi() && (U.tamRet === 'fin_rule_not_met' || calkantili(U.tam) && !perdeKapatir(U.tam)) && !!U.tamGovde.mass_layout;

export function adaylar(g) {
  const m = g.payload_mass || 0, top = g.dry_mass + (g.propellant_mass || 0), yer = m > 0 && say(g.payload_station) ? g.payload_station : g.nose_length; if (!say(top) || !(yer > 0)) return [];
  const kg = top > 20 ? .5 : .1, yuk = o => +(m + yuvarla(top * o, kg)).toFixed(1), l = ADIMLAR.map(o => ({ yuk: yuk(o), yer }));
  return tabloHazir() ? l.concat(UZUN.map(([a, o]) => ({ boy: +yuvarla(g.body_length * (1 + a), .1).toFixed(1), yuk: yuk(o), yer }))) : l;
}
const satirlar = () => ((K.arac() || {}).airframe_resolved || {}).component_rows;
/* tablo motorun satırlarıyla ilk kez dolacaksa: kullanıcının kendi satırlarının üstüne yazılmaz */
const tabloHazir = () => Array.isArray(satirlar()) && !document.querySelector('#sd_comp_body tr');
/* panelin Bileşen kipinde kuracağı gövde (kose.js motoruTabloyaEkle, sixdof_panel.js deriveMassProps) */
function bilesenGovdesi(g, a) {
  const x = v => +(a.boy - v).toFixed(3), G = K.govdeKutlesi(), l = satirlar().map(r => ({ mass: +r.mass_kg.toFixed(6), x: x(r.x_from_tail_m), propellant: r.propellant === true })); if (G > 0) l.push({ mass: G, x: +(a.boy / 2).toFixed(3), propellant: false }); l.push({ mass: a.yuk, x: a.yer, propellant: false });
  const t = (q, f) => q.reduce((s, c) => s + f(c), 0), kuru = l.filter(c => !c.propellant), m = c => c.mass, mx = c => c.mass * c.x, b = Object.assign({}, g, { body_length: a.boy, dry_mass: t(kuru, m), propellant_mass: t(l, m) - t(kuru, m), x_cg_full: t(l, mx) / t(l, m), x_cg_empty: t(kuru, mx) / t(kuru, m), components: l });
  ['mass_layout', 'payload_mass', 'payload_station'].forEach(k => delete b[k]); if (a.ruzgar != null) b.wind_speed = a.ruzgar; return b;
}
export function govdeKur(g, a) {
  if (a.boy) return bilesenGovdesi(g, a);
  const b = Object.assign({}, g, { dry_mass: g.dry_mass - (g.payload_mass || 0) + a.yuk, payload_mass: a.yuk, payload_station: a.yer });
  if (a.ruzgar != null) b.wind_speed = a.ruzgar; return b;
}
const kararli = y => !!y && !!y.summary && y.summary.stable === true && !calkantili(y);
/* Dönüş { arac, n } bulundu, { yok, n } bulunamadı, { durdu, n } kullanıcı durdurdu */
export async function careAra(g, { ilerle, dur }) {
  let n = 0; const uc = async a => { ilerle(++n, a); return K.dogrudanUc(govdeKur(g, a)); };
  for (const a of adaylar(g)) {
    if (dur()) return { durdu: true, n }; let y = await uc(a); if (kararli(y)) return { arac: a, n };
    const F = y && y.summary && y.summary.flight_verdict; if (!F || F.stability !== 'alpha_above_linear_limit' || calkantili(y)) continue;
    for (const r of RUZGAR) { if (!(r < g.wind_speed)) continue; if (dur()) return { durdu: true, n }; const b = Object.assign({}, a, { ruzgar: r }); y = await uc(b); if (kararli(y)) return { arac: b, n }; }
  }
  return dur() ? { durdu: true, n } : { yok: true, n };
}
export const aracMetni = a => [a.boy ? TF('ui.uc.care.boy', { v: nf(a.boy, 1) }) : '', TF('ui.uc.care.yuk', { v: nf(a.yuk, 1), x: nf(a.yer, 2) }), a.ruzgar == null ? '' : a.ruzgar ? TF('ui.uc.care.ruzgar', { v: nf(a.ruzgar) }) : T('ui.uc.care.ruzgarsiz')].filter(Boolean).join(', ');
/* bulunan araç alanlara yazılır; olay, formun kendi dinleyicilerini çalıştırır */
export function uygula(a) {
  const koy = (id, v, h) => { const e = K.eskiOge(id); if (!e || v == null) return; e.value = String(+v.toFixed(h)); e.dataset.userOverride = 'true'; e.dispatchEvent(new Event('input', { bubbles: true })); };
  if (a.boy) koy(ALAN.boy, a.boy, 1); koy(ALAN.yuk, a.yuk, 1); koy(ALAN.yer, a.yer, 2); koy(ALAN.ruzgar, a.ruzgar, 1);
  if (a.boy) K.kutleKipi('component');
}
