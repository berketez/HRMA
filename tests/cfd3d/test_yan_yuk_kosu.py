# -*- coding: utf-8 -*-
"""Yan yük komutu (``python -m hrma.cfd3d.cases_sideload``): evreler, bütçe,
ara kayıt, durdurma, kilit, özet.

Çekirdek burada küçük, belirlenimci bir taklittir (test altyapısı): sürücünün
kendisi sınanır. Gerçek çekirdekle kesilip sürdürülen koşunun bit-aynılığı
SONUC_G8.md §6'da ölçüldü; çekirdeğin kendi sürdürme sınaması test_urans3d.py.
"""
import json
import os
import subprocess
import sys

import numpy as np
import pytest

from hrma.cfd3d import cases_sideload as sl
from hrma.cfd3d import mesh3d, sideload_run as sr


@pytest.fixture(scope='module')
def ag():
    return sl.full_mesh(24, first_cell=2e-4)


class Cekirdek:
    """``Urans3D``in sürücünün kullandığı yüzü; durum her adımda bilinen kuralla değişir."""
    vars = 6

    def __init__(self, mesh, patla=None):
        self.mesh, self.patla = mesh, patla
        self.shapes = [tuple(np.array(b['nodes'].shape[:3]) - 1) for b in mesh['blocks']]
        self.cells = int(sum(np.prod(s) for s in self.shapes))
        self.time, self.n, self.dts = 0.0, 0, []

    def start(self, U, time=0.0, steps=0, U_back=None, dt_back=0.0, U_older=None,
              dt_older=0.0):
        self.U, self.time, self.n = [u.copy() for u in U], time, steps
        self.dt_back, self.dt_older = dt_back, dt_older

    def state(self):
        return dict(U=[u.copy() for u in self.U], U_back=None, U_older=None,
                    time=self.time, steps=self.n, dt_back=self.dt_back,
                    dt_older=self.dt_older)

    def step(self, dt, options, progress=None, progress_interval_s=0.0, time_budget_s=0.0):
        tamam = not (self.patla is not None and self.n >= self.patla)
        if tamam:
            self.dts.append((dt, 'drop' in options))
            self.n, self.time = self.n + 1, self.time + dt
            self.dt_older, self.dt_back = self.dt_back, dt
            for u in self.U:
                u *= 1.0 + 1e-3 * np.sin(self.n)
        return dict(converged=tamam, reason='converged' if tamam else 'inner_stalled',
                    iterations=1, residual_calls=9, gmres_iterations=1, drop_min=2.0,
                    seconds=0.0, norm_final=[0.0], truncation=[1.0], exempt=[],
                    last_rejection='' if tamam else 'sınama')

    def wall_pressure(self, q):
        p = self.mesh['patches'][q]
        (i0, i1), (k0, k1) = p['range']
        # x_s/r* = 6'da en küçük, ardından p_a'ya yükselen basınç.
        x = 0.25 * sum(self.mesh['blocks'][p['block']]['nodes'][a:b or None, -1, c:d or None, 0]
                       for a, b in ((0, -1), (1, None)) for c, d in ((0, -1), (1, None)))
        r = x[i0:i1, k0:k1] / sl.CASE['throat_radius_m']
        pa = sl.ambient_pressure()
        return pa * np.where(r < 6.0, 0.3 + 0.1 * (6.0 - r), np.minimum(0.3 + (r - 6.0), 1.0)) * (
            1.0 + 1e-3 * np.sin(self.n))

    def patch_fluxes(self):
        return [dict(mass=1.0, momentum=[0.0, 0.0, 0.0], energy=0.0)
                for _ in self.mesh['patches']]


KURULUM = {'case': 'sinama', 'n_theta': 24, 'dt_s': 1e-6, 'first_cell_m': 2e-4, 'seed': 0.0}


def bas(ag):
    return [np.ones((6,) + tuple(np.array(b['nodes'].shape[:3]) - 1)) for b in ag['blocks']]


def kos(dizin, ag, adim, saat=1.0, patla=None, kurulum=KURULUM, oturma=2):
    dizin.mkdir(exist_ok=True)
    c = Cekirdek(ag, patla)
    r = sr.Run(dizin, c, ag, kurulum, hours=saat, settle_steps=oturma, max_steps=adim,
               tell=lambda _t: None)
    return c, r, r.execute(lambda: bas(ag))


def kayitlar(dizin):
    d = json.loads((dizin / sr.CHECKPOINT / 'durum.json').read_text(encoding='utf-8'))
    a = [np.load(dizin / sr.CHECKPOINT / r['file']) for r in d['records']]
    son = np.load(dizin / sr.CHECKPOINT / d['state']['file'])
    sonda = np.concatenate([np.load(f)['p_pa'] for f in sorted(dizin.glob('sonda_*.npz'))])
    return ({k: np.concatenate([q[k] for q in a]) for k in ('time', 'mass', 'force', 'modes')},
            {k: son[k] for k in son.files}, sonda)


def test_evreler_rampa_oturma_kayit(tmp_path, ag):
    c, r, bitti = kos(tmp_path / 'a', ag, 5)
    assert bitti and r.reason == 'completed' and r.recorded() == 5
    dt = np.array([q[0] for q in c.dts])
    # rampa Δt/16'dan 2'şer katla çıkar, basamak başına üç adım; sonra Δt sabit
    assert dt[:15] == pytest.approx(np.repeat(1e-6 / 2.0 ** np.arange(4, -1, -1), 3))
    assert (dt[15:] == 1e-6).all() and len(dt) == sr.RAMP_STEPS + 2 + 5
    # gevşek ölçüt yalnız rampa ve oturmada; kayıtlı adımlar çekirdeğin varsayılanıyla
    assert [q[1] for q in c.dts] == [True] * (sr.RAMP_STEPS + 2) + [False] * 5
    d = json.loads((tmp_path / 'a' / 'kosu.json').read_text(encoding='utf-8'))
    assert d['steps_recorded'] == 5 and d['verdict'] is None
    # taklidin en düşük basıncı x/r* = 6'nın hemen önündeki istasyondadır
    x = r.recorder.map.x / sl.CASE['throat_radius_m']
    assert d['separation_x_over_rt'][1] == pytest.approx(x[x < 6.0].max(), abs=1e-3)
    ozet = (tmp_path / 'a' / 'OZET.md').read_text(encoding='utf-8')
    assert 'değerlendirilmedi: 5 örnek var' in ozet and 'hüküm vermez' in ozet


def test_kesilip_surdurulen_kosu_bit_ayni(tmp_path, ag):
    kos(tmp_path / 'tam', ag, 6)
    c, _, bitti = kos(tmp_path / 'par', ag, 6, saat=0.0)      # hiç adım yok
    assert not bitti and c.n == 0
    for adim in (1, 4, 6):                                    # üç ayrı çağrı
        kos(tmp_path / 'par', ag, adim)
    a, b = kayitlar(tmp_path / 'tam'), kayitlar(tmp_path / 'par')
    for x, y in zip(a[:2], b[:2]):
        assert set(x) == set(y) and all(np.array_equal(x[k], y[k]) for k in x)
    assert a[2].shape == (6, len(sr.Probes(ag, tmp_path).tag))
    assert np.array_equal(a[2], b[2])


def test_dur_dosyasi_ve_basarisiz_adim(tmp_path, ag):
    d = tmp_path / 'a'
    d.mkdir()
    (d / sr.STOP_NAME).touch()
    c, r, bitti = kos(d, ag, 5)
    assert (bitti, r.reason, c.n) == (False, 'cancelled', 0)
    (d / sr.STOP_NAME).unlink()
    c, r, bitti = kos(d, ag, 5, patla=19)                     # 2. kayıtlı adım kapanmaz
    assert (bitti, r.reason, r.recorded()) == (False, 'inner_stalled', 2)
    assert json.loads((d / 'kosu.json').read_text('utf-8'))['reason'] == 'inner_stalled'
    _, r, bitti = kos(d, ag, 5)                               # kalan yerden sürer
    assert bitti and r.recorded() == 5


def test_baska_kosunun_dizini_adli_ret(tmp_path, ag):
    kos(tmp_path / 'a', ag, 1)
    with pytest.raises(sr.un.UnsteadyError) as h:
        kos(tmp_path / 'a', ag, 2, kurulum=dict(KURULUM, dt_s=2e-6))
    assert h.value.code == 'checkpoint_mismatch'


def test_kilit_ikinci_kosuyu_onler(tmp_path):
    with sr.Lock(tmp_path):
        with pytest.raises(sr.RunRefused) as h:
            sr.Lock(tmp_path).__enter__()
        assert (h.value.code, h.value.exit_code) == ('already_running', sr.EXIT_BUSY)
    assert not (tmp_path / sr.LOCK_NAME).exists()
    son = subprocess.run([sys.executable, '-c', 'import os; print(os.getpid())'],
                         capture_output=True, text=True, check=True)
    (tmp_path / sr.LOCK_NAME).write_text(son.stdout.strip())  # ölmüş sürecin kilidi
    if os.name == 'posix':
        with sr.Lock(tmp_path):
            assert int((tmp_path / sr.LOCK_NAME).read_text()) == os.getpid()


def test_yan_kuvvet_ozeti_yetmeyen_kayitta_sayi_vermez():
    assert 'değerlendirilmedi' in sr.side_force_text({}, 0)
    assert 'değerlendirilmedi' in sr.side_force_text(
        dict(status='not_evaluated', mean_n=None, rms_n=None), 80)
    t = sr.side_force_text(dict(status='ok', mean_n=[3.0, 4.0], rms_n=[6.0, 8.0],
                                peak_n=20.0), 200)
    assert '5 N' in t and '10 N' in t and '20 N' in t and 'doğrulanmadı' in t


def test_komut_satiri(tmp_path, capsys):
    """Modül adı belgedeki komuttur; süresiz çağrı ve boş dizin adlı reddedilir."""
    r = subprocess.run([sys.executable, '-m', 'hrma.cfd3d.cases_sideload', '--help'],
                       capture_output=True, text=True, timeout=120,
                       cwd=os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
    assert r.returncode == 0 and '--hours' in r.stdout and '--status' in r.stdout
    assert sr.main(['--out', str(tmp_path)]) == sr.EXIT_REFUSED
    assert 'bad_hours' in capsys.readouterr().err
    assert sr.main(['--out', str(tmp_path / 'yok'), '--status']) == sr.EXIT_REFUSED


def test_ag_sinamadaki_ag_sozlesmeye_uyar(ag):
    assert mesh3d.cell_count(ag) == Cekirdek(ag).cells
