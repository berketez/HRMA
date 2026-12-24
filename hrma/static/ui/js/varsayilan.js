/* Boş bırakılan alanlar: HRMA'nın kullandığı varsayılan değerler ve kendisinin
   hesapladıkları. Sunucu "0 = bunu kendin hesapla" diye işaretlediği alanı
   0 değeriyle yayımlar; ekranda "Oda çapı 0 mm" diye okunmasın. Kullanılmayan
   varsayılan (``applied: false``) hiç yazılmaz. */
import { T, TF, nfs, say, dil, IK } from './cekirdek.js';

const yuzde = v => dil() === 'tr' ? '%' + nfs(v) : nfs(v) + '%';

const secenekAdi = (id, deger) => {
  const e = document.getElementById(id), o = e && e.options && [...e.options].find(q => q.value === String(deger));
  return o ? o.textContent.trim() : null;
};

/** Yanıtın ``defaults_applied`` listesi → {deger: ['Artık et: 0 mm', …], hesap: ['Oda çapı', …]}. */
export function varsayilanlar(liste, F) {
  const deger = [], hesap = [], gorulen = new Set();
  (liste || []).forEach(k => {
    const f = typeof k === 'string' ? k : k && k.field;
    if (!f || gorulen.has(f) || (k && k.applied === false)) return;
    gorulen.add(f);
    /* formda satırı olmayan alan (sunucunun kendi adı): okunur biçimde yazılır */
    const satir = document.getElementById(f), ad = String((satir && F.alanAdi(f)) || f).replace(/_/g, ' '), v = k.value, b = satir ? F.alanBirimi(f) || '' : '';
    if (k.reason === 'not_supplied_solver_derives') { hesap.push(ad); return; }
    deger.push(say(v) ? ad + ': ' + (b === '%' ? yuzde(v) : nfs(v) + (b ? ' ' + b : '')) : typeof v === 'string' ? ad + ': ' + (secenekAdi(f, v) || v) : ad);
  });
  return { deger, hesap };
}

/** Uyarı panelindeki açılır satır; liste boşsa null. */
export function varsayilanSatiri(liste, F) {
  const { deger, hesap } = varsayilanlar(liste, F); if (!deger.length && !hesap.length) return null;
  const d = document.createElement('details'), s = document.createElement('summary'), a = document.createElement('span');
  s.innerHTML = IK.bilgi; a.textContent = T('ui.varsayilanlar'); s.append(a); d.append(s); d.dataset.varsayilan = '';
  [deger.length ? deger.join('; ') : '', hesap.length ? TF('ui.varsayilanHesap', { l: hesap.join('; ') }) : ''].filter(Boolean).forEach(t => { const p = document.createElement('p'); p.textContent = t; d.append(p); });
  return d;
}
