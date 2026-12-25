"""CEA köprüsü (3.1.0, T9): aynı girdi bir kez çözülür, sayılar aynı kalır,
ölü süreçlerin çalışma dizinleri süpürülür.

Beklenti bağımsızdır: RocketCEA'nın HAM işlevleri (köprünün önbelleği ve
atlaması olmadan) her nokta için ayrı ayrı sorulur ve ``==`` ile kıyaslanır.
"""
import functools
import os
import time

import pytest

from hrma.engines import cea_bridge as cb

pytest.importorskip('rocketcea.cea_obj',
                    reason='RocketCEA kurulu değil (isteğe bağlı bağımlılık)')

NOKTALAR = [('rp1', 'lox', 50.0, 2.3, 8.0, None, None),
            ('rp1', 'lox', 50.0, 2.3, 40.0, 0.3, None),
            ('methane', 'lox', 100.0, 3.6, 25.0, 0.0, None),
            ('mmh', 'n2o4', 20.0, 1.65, None, None, None),
            ('rp1', 'lox', 35.0, 2.1, 6.0, None, 2.5)]


def _temiz():
    cb._compute_rocketcea.cache_clear()
    cb._chamber_cp_j_kg_k.cache_clear()


def _sayac(monkeypatch):
    """Gerçekten koşan Fortran çözümlerinin girdileri."""
    from rocketcea.cea_obj import CEA_Obj
    asil, kosular = CEA_Obj.setupCards, []

    @functools.wraps(asil)
    def sayan(self, *a, **k):
        kosular.append((self.desc, a, tuple(sorted(
            q for q in k.items() if q[1] not in (0, None)))))
        return asil(self, *a, **k)
    monkeypatch.setattr(CEA_Obj, 'setupCards', sayan)
    return kosular


@pytest.mark.parametrize('nokta', NOKTALAR)
def test_bridge_equals_raw_rocketcea_bit_for_bit(nokta):
    yakit, oks, pc, of, eps, ortam, cr = nokta
    _temiz()
    r = cb.get_combustion_properties(yakit, oks, pc, of, expansion_ratio=eps,
                                     ambient_bar=ortam, contraction_ratio=cr)
    assert r['source'] == 'rocketcea'
    c = cb._cea_obj(*reversed(cb.map_propellants(yakit, oks)), cr)
    p, e = pc * cb.BAR_TO_PSIA, eps or 1.0
    with cb._CEA_STATE_LOCK:
        m, g = c.get_Chamber_MolWt_gamma(Pc=p, MR=of, eps=e)
        assert (r['mw_g_mol'], r['gamma_chamber']) == (float(m), float(g))
        assert r['gamma_throat'] == float(
            c.get_Throat_MolWt_gamma(Pc=p, MR=of, eps=e)[1])
        # c_p eskiden noktanın kendi ε'uyla çözülürdü: oda ε'a bağlı değildir
        assert r['cp_chamber'] == float(c.get_Chamber_Transport(
            Pc=p, MR=of, eps=e, frozen=1)[0]) * cb.CAL_PER_G_K_TO_J_PER_KG_K
        kesir = c.get_SpeciesMoleFractions(Pc=p, MR=of, eps=e)[1]
        assert r['mole_fractions'] == {
            k.replace('*', '').strip(): float(v[0]) for k, v in kesir.items()
            if float(v[0]) >= 1e-4}
        if eps:
            assert r['isp_vac_s'] == float(c.get_Isp(Pc=p, MR=of, eps=eps))
            assert r['isp_vac_frozen_s'] == float(
                c.get_Isp(Pc=p, MR=of, eps=eps, frozen=1))
            if ortam != 0.0:
                assert r['isp_sl_s'] == float(c.estimate_Ambient_Isp(
                    Pc=p, MR=of, eps=eps, Pamb=cb.BAR_TO_PSIA
                    * (1.01325 if ortam is None else ortam))[0])


def test_no_input_is_solved_twice(monkeypatch):
    """Alan oranı gezerken her girdi bir kez, c_p tek kez çözülür."""
    _temiz()
    cb.get_combustion_properties('rp1', 'lox', 61.0, 2.4, expansion_ratio=5.0)
    kosular = _sayac(monkeypatch)
    for _ in range(2):
        for eps in (7.1, 9.3, 12.7):
            cb.get_combustion_properties('rp1', 'lox', 61.0, 2.4,
                                         expansion_ratio=eps)
    assert len(kosular) == len(set(kosular)) == 6      # 3 denge + 3 donmuş
    kosular.clear()
    cb.get_combustion_properties('rp1', 'lox', 63.0, 2.4, expansion_ratio=5.0)
    assert len(kosular) == len(set(kosular))
    assert sum('show_transport' in dict(k[2]) for k in kosular) == 1


def test_scan_without_chamber_cp_changes_nothing_else(monkeypatch):
    _temiz()
    tam = cb.get_combustion_properties('methane', 'lox', 71.0, 3.1,
                                       expansion_ratio=20.0)
    _temiz()
    kosular = _sayac(monkeypatch)
    kisa = cb.get_combustion_properties('methane', 'lox', 71.0, 3.1,
                                        expansion_ratio=20.0, chamber_cp=False)
    assert not any('show_transport' in dict(k[2]) for k in kosular)
    assert 'cp_chamber' not in kisa and tam.pop('cp_chamber') > 0
    assert kisa == tam


def test_skip_does_not_outlive_the_block():
    c = cb._cea_obj('LOX', 'RP1', None)
    asil = c.setupCards
    with cb._CEA_STATE_LOCK, pytest.raises(ZeroDivisionError):
        with cb._SkipRepeatedRuns(c):
            assert c.setupCards != asil
            1 / 0
    assert 'setupCards' not in vars(c)


def test_missing_working_files_are_restored():
    """Dizini silinen süreç eksik dosyayla koşmaz; sayı aynı kalır."""
    _temiz()
    once = cb.get_combustion_properties('rp1', 'lox', 44.0, 2.2,
                                        expansion_ratio=9.0)
    for ad in ('thermo.lib', 'f.inp'):
        os.remove(os.path.join(cb._CEA_DATA_DIR, ad))
    _temiz()
    assert cb.get_combustion_properties('rp1', 'lox', 44.0, 2.2,
                                        expansion_ratio=9.0) == once
    assert all(os.path.exists(os.path.join(cb._CEA_DATA_DIR, ad))
               for ad in cb.CEA_DATA_FILES)


def _dizin(kok, ad, yas_gun, dosya_yasi_gun=None):
    y = kok / ad
    y.mkdir()
    (y / 'temp.dat').write_bytes(b'x')
    simdi = time.time()
    t = simdi - 86400.0 * (yas_gun if dosya_yasi_gun is None
                           else dosya_yasi_gun)
    os.utime(y / 'temp.dat', (t, t))
    t = simdi - 86400.0 * yas_gun
    os.utime(y, (t, t))
    return y


def test_sweep_removes_only_old_directories_of_this_name(tmp_path, monkeypatch):
    monkeypatch.setattr(cb.tempfile, 'gettempdir', lambda: str(tmp_path))
    monkeypatch.setattr(os, 'kill', lambda *a: pytest.fail('os.kill yasak'))
    eski = _dizin(tmp_path, 'hrma-cea-123-abc', 8)
    yeni = _dizin(tmp_path, 'hrma-cea-124-abc', 6)
    yazilan = _dizin(tmp_path, 'hrma-cea-125-abc', 30, dosya_yasi_gun=1)
    baska = _dizin(tmp_path, 'hrma-is-123-abc', 40)
    benzer = _dizin(tmp_path, 'hrma-cea-yedek', 40)
    kendi = _dizin(tmp_path, 'hrma-cea-9-kendi', 40)
    monkeypatch.setattr(cb, '_CEA_DATA_DIR', str(kendi))
    hedef = _dizin(tmp_path, 'hedef', 40)
    bag = tmp_path / 'hrma-cea-126-bag'
    os.symlink(hedef, bag)
    dosya = tmp_path / 'hrma-cea-127-dosya'
    dosya.write_bytes(b'')
    os.utime(dosya, (1.0, 1.0))
    assert cb.sweep_stale_cea_dirs() == 1
    assert not eski.exists()
    for y in (yeni, yazilan, baska, benzer, kendi, bag, dosya, hedef):
        assert y.exists(), y.name


def test_sweep_never_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(cb.tempfile, 'gettempdir',
                        lambda: str(tmp_path / 'yok'))
    assert cb.sweep_stale_cea_dirs() == 0
