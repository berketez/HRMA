"""V308 FEA3D kalem 2 — 3B çözücü seçim kuralı (ana model kararı 19 Eki, plan §9.2).

Kural: ``method='auto'`` (varsayılan) → model DOF'u ölçülmüş SuperLU
tavanına (26 691) kadar doğrudan çözüm, üstü CG + Jacobi tavanına
(110 349) kadar CG + Jacobi, daha büyüğü "ağ sınırı". CG yakınsamazsa adlı
hata, sonuç DÖNMEZ. Yanıtta gerçek yöntem + istenen + seçim gerekçesi +
kalıntı. Tavanlar literal olarak burada da yazılı (ürün tablosundan
bağımsız çapa; kaynak ``docs/scofield/raw/OH/V31/fea3d/olcum/
cozucu_sinirlari.json`` — 27k SuperLU 39,1 s, 110k CG 33,3 s işlemci;
bütçe 60 s). Test docs'a BAĞLI DEĞİL (yayın dalında docs yok).
"""

import pytest

from hrma.fea3d import solve3d
from hrma.fea3d.mesh_primitives import structured_box
from hrma.fea3d.model import (DisplacementBC, Group, Material3D, Model3D,
                              ModelInputs, ModelMeta, PressureLoad, Step)
from hrma.fea3d.solve3d import (SolverError, SolverLimitError,
                                SolverNotConvergedError, select_method,
                                solve_static)
from tests.fea3d import lame_v1 as v1

#: Ölçüm kaydından literal çapalar (19 Eki, yüklü makine, temkinli).
SUPERLU_TAVAN = 26691
CG_TAVAN = 110349


def _kutu(n=1):
    m = structured_box(0.1, 0.1, 0.1, n, n, n, max_nodes=10 ** 6)
    g = {k: Group(*v) for k, v in m.groups.items()}
    return Model3D(
        nodes=m.nodes, elements=m.elems, element_type='tet10', groups=g,
        materials={'c': Material3D(E=200e9, nu=0.3, source='test')},
        sections={'ALL': 'c'},
        bcs=(DisplacementBC('a', 'N_X0', (0, 1, 2)),),
        loads=(PressureLoad('p', 'X1', 1e6),),
        steps=(Step('s', 'static', ('p',), ('displacement',)),),
        meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
        mesh_generator=m.generator, mesh_params=m.params)


class TestSecimKurali:
    def test_varsayilan_auto_ve_sira(self):
        assert solve3d.DEFAULT_METHOD == solve3d.AUTO_METHOD == 'auto'
        assert solve3d.AUTO_ORDER == ('superlu', 'cg_jacobi')

    def test_tavanlar_olcum_kaydiyla_ayni(self):
        assert solve3d.SOLVER_MAX_DOF['superlu'] == SUPERLU_TAVAN
        assert solve3d.SOLVER_MAX_DOF['cg_jacobi'] == CG_TAVAN

    @pytest.mark.parametrize('n, beklenen', [
        (1, 'superlu'), (SUPERLU_TAVAN, 'superlu'),
        (SUPERLU_TAVAN + 1, 'cg_jacobi'), (CG_TAVAN, 'cg_jacobi')])
    def test_sinirlar(self, n, beklenen):
        yontem, bilgi = select_method(n)
        assert yontem == beklenen == bilgi['selected']
        assert bilgi['n_dof'] == n
        assert bilgi['max_dof'] == {'superlu': SUPERLU_TAVAN,
                                    'cg_jacobi': CG_TAVAN}

    def test_tavan_ustu_ag_siniri(self):
        with pytest.raises(SolverLimitError, match='ağ sınırı'):
            select_method(CG_TAVAN + 1)

    @pytest.mark.parametrize('kotu', [0, -5, True, 3.0, '12', None])
    def test_gecersiz_dof(self, kotu):
        with pytest.raises(SolverError):
            select_method(kotu)

    def test_v1_kabul_agi_cg_yoluna_duser(self):
        """V1 kabul ağı (68 145 DOF) kuralla CG + Jacobi — test_v1_lame'nin
        açık seçtiği yolla aynı (iki yer çelişmesin)."""
        from tests.fea3d import test_v1_lame
        model, _ = v1.model_kur(*v1.bolum_sayilari(v1.H_KABUL))
        assert model.n_dof == 68145
        assert select_method(model.n_dof)[0] == test_v1_lame.KABUL_YONTEMI \
            == 'cg_jacobi'


class TestYanit:
    def test_kucuk_model_dogrudan_ve_yanit_alanlari(self):
        model = _kutu()
        r = solve_static(model)
        assert r.info['method'] == 'superlu'
        assert r.info['method_requested'] == 'auto'
        assert r.info['method_selection']['selected'] == 'superlu'
        assert r.info['method_selection']['n_dof'] == model.n_dof
        assert 0.0 <= r.info['residual_rel'] <= solve3d.DIRECT_RESIDUAL_TOL

    def test_somut_yontem_secimsiz(self):
        r = solve_static(_kutu(), method='cg_jacobi')
        assert r.info['method'] == r.info['method_requested'] == 'cg_jacobi'
        assert r.info['method_selection'] is None
        assert r.info['iterations'] > 0

    def test_tavan_dusukse_cg_secilir_ve_superlu_ile_ayni(self, monkeypatch):
        model = _kutu(2)
        dogrudan = solve_static(model)
        monkeypatch.setitem(solve3d.SOLVER_MAX_DOF, 'superlu', model.n_dof - 1)
        r = solve_static(model)
        assert r.info['method'] == 'cg_jacobi'
        assert r.info['residual_rel'] <= 10.0 * solve3d.ITERATIVE_RTOL
        fark = abs(r.displacement - dogrudan.displacement).max()
        assert fark <= 1e-8 * abs(dogrudan.displacement).max()

    def test_yakinsamazsa_adli_hata_sonuc_yok(self, monkeypatch):
        model = _kutu()
        monkeypatch.setitem(solve3d.SOLVER_MAX_DOF, 'superlu', 1)
        monkeypatch.setattr(solve3d, 'ITERATIVE_RTOL', 1e-300)
        with pytest.raises(SolverNotConvergedError, match='cg_jacobi'):
            solve_static(model)

    def test_olcum_tavani_kurali_degistirmez(self):
        """``max_dof`` (ölçüm betiği) yalnız son yolun tavanını değiştirir;
        seçim aynı kural: küçük model yine SuperLU, SuperLU tavanı üstü CG."""
        assert select_method(10, 10 ** 6)[0] == 'superlu'
        assert select_method(SUPERLU_TAVAN + 1, 10 ** 6)[0] == 'cg_jacobi'
        assert select_method(CG_TAVAN + 1, 10 ** 6)[0] == 'cg_jacobi'
        with pytest.raises(SolverLimitError):
            select_method(CG_TAVAN + 1, CG_TAVAN)
        r = solve_static(_kutu(), max_dof=10 ** 6)
        assert r.info['method'] == 'superlu'
        assert r.info['method_selection']['measurement_max_dof'] == 10 ** 6

    def test_bilinmeyen_yontem(self):
        with pytest.raises(SolverError, match='bilinmeyen'):
            solve_static(_kutu(), method='lu')
