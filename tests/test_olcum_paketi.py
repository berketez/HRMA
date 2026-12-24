# -*- coding: utf-8 -*-
"""Kullanıcı ölçüm paketi (``python -m hrma.olcum``, A15) bekçisi.

Motor ve CFD vakalarının kendisi burada koşmaz (ağır; CI'da ``olc`` adımı ve
elle ölçüm). Ölçülen: şema, uydurma sayı yokluğu, masaüstüne/varsayılan yere
yazmama, kişisel bilgi yokluğu, çökme ve süre aşımının yazılması, örnek
gövdelerin sayfanınkilerle aynılığı.
"""

import getpass
import json
import os
import pathlib
import platform
import re
import subprocess
import sys

import pytest

from hrma.olcum import paket, vakalar

KOK = pathlib.Path(__file__).resolve().parents[1]
ADLAR = [a for a, _, _ in vakalar.VAKALAR]


def test_govdeler_sayfanin_gonderdigi_govde():
    from tests.support.kabul_sayfa_yukleri import SAYFA_YUKLERI
    g = json.loads((KOK / 'hrma/olcum/govdeler.json').read_text(encoding='utf-8'))
    for tur, govde in SAYFA_YUKLERI.items():
        assert g[tur] == json.loads(json.dumps(govde)), (
            f'{tur}: sayfa gövdesi değişti; hrma/olcum/govdeler.json yenilenmeli')


def test_cikti_dizini_zorunlu(monkeypatch, capsys):
    monkeypatch.delenv('HRMA_OLCUM_OUT', raising=False)
    with pytest.raises(SystemExit) as c:
        paket.main([])
    assert c.value.code == 2 and '--out' in capsys.readouterr().err
    kod = '\n'.join(p.read_text(encoding='utf-8') for p in (KOK / 'hrma/olcum').glob('*.py'))
    assert 'Desktop' not in kod


def _sahte_kosucu(sonuclar):
    return lambda ad, sinir=0: dict(sonuclar[ad])


def _belge(tmp_path, monkeypatch, sonuclar):
    monkeypatch.setattr(paket, 'vaka_kos', _sahte_kosucu(sonuclar))
    kod = paket.main(['--out', str(tmp_path / 'o'), '--yalniz', ','.join(sonuclar)])
    yol = list((tmp_path / 'o').glob('*.json'))
    assert len(yol) == 1 and len(list((tmp_path / 'o').glob('*.txt'))) == 1
    return kod, json.loads(yol[0].read_text(encoding='utf-8')), yol[0]


BOS = dict(first_s=None, second_s=None, result=None)
IYI = dict(status='ok', reason=None, first_s=2.0, second_s=1.0, result={'thrust': 10.0},
           repeat_identical=True)


def test_sema_ve_cikis_kodu(tmp_path, monkeypatch, capsys):
    kod, b, _ = _belge(tmp_path, monkeypatch, {
        'sivi_motor': IYI, 'cfd_3b_cpp': dict(status='skipped', reason='not_built: yok', **BOS)})
    assert kod == 0 and b['schema'] == paket.SEMA                 # atlama hata değil
    assert set(b) == {'schema', 'measured_at', 'hardware', 'versions', 'cases'}
    assert b['cases']['cfd_3b_cpp']['result'] is None and b['cases']['cfd_3b_cpp']['reason']
    h, s = b['hardware'], b['versions']
    assert h['gpu_used'] is False and h['logical_cores'] == os.cpu_count()
    assert h['cpu'] and h['ram_gb'] > 0                            # bu platformda okunuyor
    assert s['python'] == platform.python_version() and s['build_basis']
    assert set(s['native_cores']) == {'cfd', 'liquid'}
    cikti = capsys.readouterr().out
    assert 'ATLANDI' in cikti and 'not_built: yok' in cikti
    kod, _, _ = _belge(tmp_path / 'b', monkeypatch, {
        'fea_3b': dict(status='failed', reason='X: y', **BOS)})
    assert kod == 1


def test_kisisel_bilgi_yazilmaz(tmp_path, monkeypatch):
    ev = pathlib.Path.home()
    _, _, yol = _belge(tmp_path, monkeypatch, {
        'sivi_motor': IYI,
        'cfd_2b_cpp': dict(status='failed', reason=f'dlopen({ev}/x/hrma.so): {platform.node()}',
                           stderr_tail=[f'/tmp/{getpass.getuser()}/iz'], **BOS)})
    metin = yol.read_text(encoding='utf-8')
    for iz in (getpass.getuser(), platform.node(), str(pathlib.Path.home()), str(KOK)):
        assert not re.search(rf'(?<!\w){re.escape(iz)}(?!\w)', metin), iz


def _cocuk(monkeypatch, capsys, islev):
    monkeypatch.setattr(paket, 'VAKALAR', (('x', islev, 'sınama'),))
    paket.vaka_cocuk('x')
    satir = capsys.readouterr().out.strip()
    assert satir.startswith(paket._IM)
    return json.loads(satir[len(paket._IM):])


def test_cocuk_hata_atlama_ve_sonsuz_sayi(monkeypatch, capsys):
    def atla():
        raise vakalar.Atlandi('not_installed: yok')

    def patla():
        raise ValueError('sınama')
    d = _cocuk(monkeypatch, capsys, atla)
    assert (d['status'], d['result'], d['first_s']) == ('skipped', None, None)
    assert d['reason'] == 'not_installed: yok'
    assert _cocuk(monkeypatch, capsys, patla)['reason'] == 'ValueError: sınama'
    d = _cocuk(monkeypatch, capsys, lambda: {'a': float('nan')})
    assert d['status'] == 'failed' and d['result'] is None and "['a']" in d['reason']
    d = _cocuk(monkeypatch, capsys, lambda: {'a': 1.0})
    assert d['status'] == 'ok' and d['repeat_identical'] is True and d['second_s'] >= 0


def test_coken_ve_asan_alt_surec_yazilir(monkeypatch):
    """Eklenti süreci öldürürse (ör. eksik DLL, sinyal) ölçüm sürer ve neden kalır."""
    gercek = subprocess.run
    monkeypatch.setattr(paket.subprocess, 'run', lambda a, **k: gercek(
        [sys.executable, '-c', 'import os, sys; sys.stderr.write("iz\\n"); os._exit(7)'], **k))
    d = paket.vaka_kos('sivi_motor')
    assert d['status'] == 'failed' and 'çıkış 7' in d['reason'] and d['stderr_tail'] == ['iz']
    monkeypatch.setattr(paket.subprocess, 'run', lambda a, **k: gercek(
        [sys.executable, '-c', 'import time; time.sleep(30)'], **k))
    d = paket.vaka_kos('sivi_motor', sinir=1)
    assert d['status'] == 'failed' and 'süre sınırı' in d['reason'] and d['result'] is None


def test_karsilastirma_suresi_ve_farki(tmp_path, monkeypatch, capsys):
    yollar = []
    for i, itki in enumerate((10.0, 10.1)):
        d = dict(IYI, second_s=1.0 + i, result={'thrust': itki, 'residual': 1.0 / (i + 1)})
        yollar.append(str(_belge(tmp_path / str(i), monkeypatch, {'sivi_motor': d})[2]))
    capsys.readouterr()
    assert paket.main(['--karsilastir', *yollar]) == 0
    satir = capsys.readouterr().out.splitlines()[-1]
    assert satir.split()[:4] == ['sivi_motor', '1.00', '2.00', '2.00']
    assert '1.0e-02 (thrust)' in satir                  # kalıntı farkı sonuç farkı sayılmaz


def test_yonerge_vakalari_ve_dosya_adi():
    md = (KOK / 'hrma/olcum/OKU_BENI_TR.md').read_text(encoding='utf-8')
    assert 'hrma_olcum_windows_' in md and 'hrma_olcum.bat' in md
    assert {9: 'dokuz'}[len(ADLAR)] in md
