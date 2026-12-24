/* Aynı büyüklük her ekranda aynı basamakla yazılır: basamak sayısı burada, TEK yerde.
   Anahtar büyüklüğün kendisidir (birim değil): boğaz çapı da oda çapı da 'mm' ile, CAD ölçüsüyle
   aynı 0,01 mm basamağında görünür. Bekçisi: tests/test_v310_tutarlilik.py (T7).
   Ayrı basamak isteyen yer (CEA fark tablosu, işleme toleransı) kendi nf'ini kullanır ve
   tools/tutarlilik/kavram.py KASITLI listesinde gerekçesiyle durur. */
import { nf } from './cekirdek.js';
const kucuk = (a, b) => v => Math.abs(v) < 10 ? a : b;
export const BASAMAK = {
  kN: kucuk(2, 1), N: 0, isp: 1, kNs: 1, Ns: 0, cstar: 1, debi: kucuk(3, 2),
  mm: 2, bar: 1, pe: 3, K: 0, of: 2, eps: 2, mach: 2, sf: 2, kg: 2, sure: 2, aci: 1, aki: 0, lstar: 2
};
export const bc = (k, v, birim = '') => v == null ? null : nf(v, typeof BASAMAK[k] === 'function' ? BASAMAK[k](v) : BASAMAK[k]) + (birim ? (birim === '°' ? '' : ' ') + birim : '');
