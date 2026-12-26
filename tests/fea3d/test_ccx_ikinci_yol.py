"""V308 FEA3D kalem 6 — CalculiX ikinci yol karşılaştırması.

İki katman:
* CI'da KOŞAN birim bekçiler: ``.frd`` sabit genişlik okuyucusu (bitişik
  negatif sayılar, SXX..SZX → HRMA Voigt sırası), ``.dat`` okuyucusu (eksik
  / çift değer adlı hata), koşucu kapıları sahte ikiliyle (ccx yok, *ERROR,
  süre tavanı, kötü iş adı / dizin).
* ccx 2.23 GEREKEN karşılaştırma (V1 kabul ağı + kalem 4'ün 30° çevrimsel
  sektörü): bantlar ölçmeden ÖNCE RAPOR §Kalem 6'ya yazıldı (commit
  6bb2a9de9; ``tests/fea3d/ccx_kiyas.BANT``). ccx yoksa dürüst atlama
  (gerekçe: ikili yok / sürüm farklı — ``binaries.probe_ccx`` nedeni);
  ccx VARSA ve yol bozuksa KIRMIZI. CI'da ccx kurulu değil → 2 atlama.
"""

import os

import numpy as np
import pytest

from hrma.fea3d import binaries, ccx_run
from hrma.fea3d.ccx_run import (CcxRunError, CcxUnavailableError, read_dat,
                                read_frd, run_ccx)

_CCX = binaries.probe_ccx(ccx_run.CCX_PATH)
ccx_gerekli = pytest.mark.skipif(
    _CCX['status'] != 'available',
    reason=f'CalculiX 2.23 bu ortamda yok ({_CCX["reason"]}); ikinci yol '
           'yalnız ccx kurulu makinede koşar')


class TestOkuyucular:
    def test_frd_sabit_genislik_ve_sira(self, tmp_path):
        y = tmp_path / 'a.frd'
        y.write_text(
            '    1C\n'
            ' -4  DISP        4    1\n'
            ' -5  D1          1    2    1    0\n'
            ' -1         1 1.00000E-05-2.00000E-06 3.00000E-07\n'
            ' -1         2-1.00000E-05 2.00000E-06-3.00000E-07\n'
            ' -3\n'
            ' -4  STRESS      6    1\n'
            ' -1         1 1.00000E+06 2.00000E+06 3.00000E+06'
            ' 4.00000E+06 5.00000E+06 6.00000E+06\n'
            ' -1         2-1.00000E+06-2.00000E+06-3.00000E+06'
            '-4.00000E+06-5.00000E+06-6.00000E+06\n'
            ' -3\n', encoding='ascii')
        U, S = read_frd(str(y), 2)
        assert U.tolist() == [[1e-5, -2e-6, 3e-7], [-1e-5, 2e-6, -3e-7]]
        # ccx: SXX SYY SZZ SXY SYZ SZX → HRMA: xx yy zz xy xz yz
        assert S[0].tolist() == [1e6, 2e6, 3e6, 4e6, 6e6, 5e6]
        assert S[1].tolist() == [-1e6, -2e6, -3e6, -4e6, -6e6, -5e6]

    def test_frd_eksik_adli(self, tmp_path):
        y = tmp_path / 'a.frd'
        y.write_text(' -4  DISP        4    1\n'
                     ' -1         1 1.00000E-05 0.00000E+00 0.00000E+00\n'
                     ' -3\n', encoding='ascii')
        with pytest.raises(CcxRunError, match='eksik'):
            read_frd(str(y), 2)

    def _dat(self, tmp_path, cift=False):
        y = tmp_path / 'a.dat'
        satir = [' displacements (vx,vy,vz) for set NALL and time  1.',
                 '', '         1  1.000000E-05 -2.000000E-06  0.000000E+00']
        if cift:
            satir.append('         1  1.000000E-05 -2.000000E-06  0.0E+00')
        satir += [' stresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz) '
                  'for set EALL and time  1.', '']
        for ip in range(1, 5):
            satir.append(f'         1   {ip}  1.0E+06  2.0E+06  3.0E+06  '
                         '4.0E+06  5.0E+06  6.0E+06')
        y.write_text('\n'.join(satir) + '\n', encoding='ascii')
        return str(y)

    def test_dat_okur(self, tmp_path):
        U, S = read_dat(self._dat(tmp_path), 1, 1)
        assert U.tolist() == [[1e-5, -2e-6, 0.0]]
        assert S.shape == (1, 4, 6) and S[0, 3].tolist() == \
            [1e6, 2e6, 3e6, 4e6, 5e6, 6e6]

    def test_dat_cift_ve_eksik_adli(self, tmp_path):
        with pytest.raises(CcxRunError, match='çift'):
            read_dat(self._dat(tmp_path, cift=True), 1, 1)
        with pytest.raises(CcxRunError, match='eksik'):
            read_dat(self._dat(tmp_path), 2, 1)


def _sahte_ccx(tmp_path, govde):
    y = tmp_path / 'ccx'
    y.write_text('#!/bin/sh\nif [ "$1" = "-v" ]; then echo "This is Version '
                 f'2.23"; exit 0; fi\n{govde}\n')
    y.chmod(0o755)
    return str(y)


class TestKosucuKapilari:
    def test_ccx_yoksa_adli(self, tmp_path):
        with pytest.raises(CcxUnavailableError):
            run_ccx(str(tmp_path), 'is', path=str(tmp_path / 'yok'))

    def test_error_satiri_adli(self, tmp_path):
        ccx = _sahte_ccx(tmp_path, 'echo " *ERROR in calinput"; exit 201')
        (tmp_path / 'is.inp').write_text('*NODE\n')
        with pytest.raises(CcxRunError, match='başarısız'):
            run_ccx(str(tmp_path), 'is', path=ccx)

    def test_sure_tavani(self, tmp_path):
        ccx = _sahte_ccx(tmp_path, 'sleep 5')
        (tmp_path / 'is.inp').write_text('*NODE\n')
        with pytest.raises(CcxRunError, match='bitmedi'):
            run_ccx(str(tmp_path), 'is', path=ccx, timeout=0.5)

    def test_cikti_yoksa_adli(self, tmp_path):
        ccx = _sahte_ccx(tmp_path, 'exit 0')
        (tmp_path / 'is.inp').write_text('*NODE\n')
        with pytest.raises(CcxRunError, match='çıktısı yok'):
            run_ccx(str(tmp_path), 'is', path=ccx)

    @pytest.mark.parametrize('is_adi', ['../is', 'a b', ''])
    def test_kotu_is_adi_ve_dizin(self, tmp_path, is_adi):
        ccx = _sahte_ccx(tmp_path, 'exit 0')
        with pytest.raises(CcxRunError):
            run_ccx(str(tmp_path), is_adi, path=ccx)
        with pytest.raises(CcxRunError):
            run_ccx('goreli', 'is', path=ccx)

    def test_boyut_tavani(self, tmp_path, monkeypatch):
        ccx = _sahte_ccx(tmp_path, 'echo x > is.dat; echo x > is.frd')
        (tmp_path / 'is.inp').write_text('*NODE\n')
        monkeypatch.setattr(ccx_run, 'CCX_MAX_OUTPUT_BYTES', 1)
        with pytest.raises(CcxRunError, match='tavan'):
            run_ccx(str(tmp_path), 'is', path=ccx)


@ccx_gerekli
@pytest.mark.parametrize('vaka', ['C30', 'V1'])
def test_ccx_ikinci_yol_onceden_yazilmis_bantta(tmp_path, vaka):
    from tests.fea3d import ccx_kiyas
    model = ccx_kiyas.vaka(vaka)
    s = ccx_kiyas.karsilastir(vaka, model, str(tmp_path))
    assert s['ccx']['version'] == '2.23'
    assert all(s['kabul'].values()), {k: v for k, v in s.items()
                                      if k != '_diziler'}
    assert os.path.getsize(os.path.join(str(tmp_path), f'{vaka}.inp')) == \
        s['inp_bytes']
    u = s['_diziler']['u_hrma']
    assert np.isfinite(u).all()
