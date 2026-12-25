/* 3B model ve Ateşleme görünümünün boş hâli. Sayılar CAD planından önce gelir;
   plan gelene kadar iki görünüm "Henüz sonuç yok" diyordu ya da boş kalıyordu.
   Üç durum: hesap yok, plan hazırlanıyor (geçen süre ölçülür), plan kurulamadı. */
import { $, T, nf } from './cekirdek.js';
let t0 = 0, son = null, saat = 0;
export function planDurumu(m) {
  const d = !m ? 'yok' : m.plan ? '' : m.planNeden ? 'hata' : 'bekle'; if (d === 'bekle' && son !== m.y) { son = m.y; t0 = performance.now(); } clearInterval(saat); saat = 0;
  ['#gCad', '#gAtes'].forEach(k => { const b = $(k), g = b && ($('.gor3', b) || b); if (!g || b.hidden) return; let e = $('.pdur', g); if (!d || (d === 'yok' && k === '#gAtes')) { if (e) e.remove(); return; }
    if (!e) { e = document.createElement('div'); e.className = 'pdur'; e.setAttribute('role', 'status'); e.append(document.createElement('b'), document.createElement('span')); g.append(e); } e.dataset.d = d; const [bs, s] = e.children, yaz = q => { if (s.textContent !== q) s.textContent = q; };
    bs.textContent = T({ yok: 'ui.henuzHesapYok', bekle: 'ui.plan.bekle', hata: 'ui.plan.hata' }[d]); if (d === 'bekle') { const y = () => yaz(`${T('ui.plan.bekleNot')} ${nf(Math.floor((performance.now() - t0) / 1000))} s`); y(); saat = setInterval(y, 500); } else yaz(d === 'hata' ? m.planNeden : T('ui.henuzHesapNot')); });
}
