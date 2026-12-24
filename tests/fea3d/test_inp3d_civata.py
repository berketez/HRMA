"""V308 FEA3D-F1B2 kalem 4 — ``inp3d`` ön yük + aralık yazımı (ccx gerekmez).

Bekçiler: ön yük bağı ``*EQUATION`` + referans düğüm (``*PRE-TENSION
SECTION`` değil; gerekçe modül notu), kilit ``*BOUNDARY, FIXED``, sonraki
adımda ``OP=NEW``; GAPUNI + ``*GAP`` (K açıkça, σ∞), aralıklı adım
``*STEP, NLGEOM`` (NLGEOM'suz ccx temas yinelemez — ölçüldü) ve sıkı
``*CONTROLS``; ``read_dat`` adım sonu zamanı süzgeci.
"""

import numpy as np
import pytest

from hrma.fea3d import ccx_run, inp3d
from hrma.fea3d.inp3d import InpError, render_inp
from hrma.fea3d.model import Model3D, Step
from tests.fea3d import civata_vakalari as cv


def _satirlar(metin):
    return metin.splitlines()


def _blok(sat, baslik):
    i = sat.index(baslik)
    j = i + 1
    while j < len(sat) and not sat[j].startswith('*'):
        j += 1
    return sat[i + 1:j]


class TestOnYuk:
    def test_bag_denklemi_ve_referans_dugum(self):
        m, _ = cv.vaka_a('force')
        deck = render_inp(m)
        sat = _satirlar(deck.text)
        assert '*PRE-TENSION SECTION' not in deck.text
        ref = deck.info['reference_nodes']['onyuk']
        n_kesit = 25
        assert deck.info['n_tie_equations'] == 3 * n_kesit
        assert deck.info['n_nodes_written'] == m.n_nodes + n_kesit + 1
        assert ref == m.n_nodes + n_kesit + 1
        # referans düğüm hiçbir elemanda yok
        el = _blok(sat, '*ELEMENT, TYPE=C3D10, ELSET=EALL')
        dugumler = {int(x) for e in el for x in e.split(', ')[1:]}
        assert ref not in dugumler
        # normal (0, 0, −1): z denklemi 3 terimli, ref katsayısı +1
        esitlik = _blok(sat, '*EQUATION')
        uc = [esitlik[i + 1] for i in range(0, len(esitlik), 2)
              if esitlik[i] == '3']
        assert len(uc) == n_kesit
        assert all(x.endswith(f'{ref}, 1, 1') for x in uc)
        assert f'{ref}, 1, {cv.A_FI:.14g}' in sat

    def test_yer_degistirme_kipi_boundary(self):
        m, _ = cv.vaka_a('displacement')
        deck = render_inp(m)
        ref = deck.info['reference_nodes']['onyuk']
        assert f'{ref}, 1, 1, {cv.A_D:.14g}' in _satirlar(deck.text)

    def test_kilit_fixed_ve_op_new(self):
        _, ek = cv.vaka_b()
        m, _ = cv.vaka_b(F_A=0.5 * ek['F_sep'])
        deck = render_inp(m, all_steps=True)
        sat = _satirlar(deck.text)
        ref = deck.info['reference_nodes']['onyuk']
        ikinci = sat[[i for i, x in enumerate(sat)
                      if x.startswith('*STEP')][1]:]
        assert '*BOUNDARY, FIXED' in ikinci
        assert ikinci[ikinci.index('*BOUNDARY, FIXED') + 1] == f'{ref}, 1, 1'
        assert '*CLOAD, OP=NEW' in ikinci and '*DLOAD, OP=NEW' in ikinci
        # kilit adımında ön yük kuvveti YENİDEN yazılmaz
        cl = _blok(ikinci, '*CLOAD, OP=NEW')
        assert not any(x.startswith(f'{ref}, ') for x in cl)
        assert deck.info['steps'] == ['onyuk', 'dis_yuk']

    def test_kilit_adimi_tek_basina_yazilmaz(self):
        _, ek = cv.vaka_b()
        m, _ = cv.vaka_b(F_A=0.5 * ek['F_sep'])
        with pytest.raises(InpError, match='all_steps'):
            render_inp(m, 'dis_yuk')


class TestAralik:
    @pytest.mark.parametrize('ceza', [None, 2e11])
    def test_gapuni_gap_nlgeom_controls(self, ceza):
        _, ek0 = cv.vaka_c(1.0)
        m, ek = cv.vaka_c(2.0 * ek0['F_c'], penalty=ceza)
        deck = render_inp(m)
        sat = _satirlar(deck.text)
        el = _blok(sat, '*ELEMENT, TYPE=GAPUNI, ELSET=EG_1')
        assert len(el) == ek['i'].size == deck.info['n_gap_elements']
        cift = np.array([[int(x) for x in e.split(', ')[1:]] for e in el])
        assert np.array_equal(cift, np.stack([ek['i'], ek['j']], 1) + 1)
        K = inp3d.INP_GAP_DEFAULT_STIFFNESS if ceza is None else ceza
        gap = _blok(sat, '*GAP, ELSET=EG_1')
        assert gap == [', '.join([f'{cv.C_G0:.14g}', '0', '0', '1', '',
                                  f'{K:.14g}',
                                  f'{inp3d.INP_GAP_TENSION_INF:.14g}'])]
        assert '*STEP, NLGEOM' in sat and '*STEP' not in sat
        ctl = _blok(sat, '*CONTROLS, PARAMETERS=FIELD')
        assert ctl[0].startswith('1e-09, 1e-09, , , 1e-09')
        assert deck.info['gap_sets'][0]['spring_stiffness'] == K

    def test_adim_basina_kapali_aralik_reddedilir(self):
        _, ek0 = cv.vaka_c(1.0)
        m, _ = cv.vaka_c(2.0 * ek0['F_c'])
        alan = {k: getattr(m, k) for k in (
            'nodes', 'elements', 'element_type', 'groups', 'materials',
            'sections', 'meta', 'inputs', 'mesh_generator', 'mesh_params',
            'bcs', 'loads', 'mpcs', 'gaps')}
        m2 = Model3D(steps=(Step('yuk', 'static', ('F',), cv.OUTS,
                                 active_gaps=False),), **alan)
        with pytest.raises(InpError, match='kapatılamaz'):
            render_inp(m2)

    def test_temassiz_adim_nlgeom_yazmaz(self):
        m, _ = cv.vaka_a('force')
        sat = _satirlar(render_inp(m).text)
        assert '*STEP' in sat and '*STEP, NLGEOM' not in sat
        assert '*CONTROLS, PARAMETERS=FIELD' not in sat


def test_read_dat_zaman_suzgeci(tmp_path):
    """İki adımlı .dat: zaman verilmezse ikinci blok çift sayılır (eski
    davranış); verilirse yalnız o adımın bloğu okunur."""
    satir = []
    for t, u in ((1.0, 1.0), (2.0, 2.0)):
        satir.append(f' displacements (vx,vy,vz) for set NALL and time  '
                     f'{t:.7E}')
        satir.append('')
        satir.append(f'         1  {u:.6E}  0.000000E+00  0.000000E+00')
        satir.append('')
        satir.append(f' stresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz) '
                     f'for set EALL and time  {t:.7E}')
        satir.append('')
        for ip in range(1, 5):
            satir.append(f'         1   {ip}  {u:.6E}  0.0E+00  0.0E+00  '
                         '0.0E+00  0.0E+00  0.0E+00')
    yol = tmp_path / 'is.dat'
    yol.write_text('\n'.join(satir) + '\n')
    with pytest.raises(ccx_run.CcxRunError, match='çift'):
        ccx_run.read_dat(str(yol), 1, 1)
    U, S = ccx_run.read_dat(str(yol), 1, 1, time=2.0)
    assert U[0, 0] == 2.0 and S[0, :, 0].tolist() == [2.0] * 4
    U, _ = ccx_run.read_dat(str(yol), 1, 1, time=1.0)
    assert U[0, 0] == 1.0
