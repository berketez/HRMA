/* Port düzeni, artık duvar ve imalat bölümlerini sonuç kenar çubuğuna ekler
   (bolumler.js: tek içe aktarma + tek çağrı). */
import * as PD from './port_duzeni.js';
import * as AD from './artik_duvar.js';
import * as IM from './imalat_maliyet.js';
const bol = kur => ({ durum: 'bilgi', hukum: '', kur });
export function taneBagla(B, DUZEN) {
  const taneli = m => m.m.grain_design && m.m.mdot_ox > 0;
  B.portDuzeni = m => taneli(m) ? bol(PD.kur) : null; B.artikDuvar = m => taneli(m) ? bol(AD.kur) : null; B.imalatMaliyet = m => taneli(m) ? bol((g, q, s) => IM.kur(g, q, s, B.imalat)) : null;
  const gr = k => DUZEN.find(a => a[0] === k)[1], y = gr('yanma'); y.splice(y.indexOf('tane') + 1, 0, 'portDuzeni', 'artikDuvar'); gr('sonra').push('imalatMaliyet');
}
