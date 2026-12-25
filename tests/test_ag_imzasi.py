"""K3m-0 ağ imzası bekçisi — ``hrma/mesh/signature.py``.

Ölçülen davranış (ağ B1 §2 sözleşmesi + V31 H2 sıkılaştırması):

* aynı ağ → aynı imza (bellek düzeni, tamsayı genişliği, ayrı süreç ve
  blok boyu imzayı değiştirmez);
* düğüm sırası, eleman bağlantısı, tek bayt, grup etiketi/üyesi/türü,
  parametre, üretici, tür ve plan imzası değişince imza değişir;
* boş küme (düğüm/eleman/grup) → ``EmptySetError``; NaN, aralık dışı indeks,
  kayan noktalı indeks gibi geçersiz girdi → ``MeshSignatureError``;
* BAĞIMSIZ İKİNCİ YOL: bu dosyadaki ``_elle_ozet`` çerçeveli bayt akışını
  ``struct`` + ``hashlib`` ile modülden bağımsız kurar ve aynı özeti verir;
* platform çapası: sabit girdinin tam özeti sabittir (``ALTIN_OZET``) —
  linux/x86_64 CI ile macOS/arm64 aynı sayıyı vermek ZORUNDA (küçük-endian
  ``'<f8'``/``'<i8'`` ve kanonik JSON platformdan bağımsızdır).
"""

import hashlib
import importlib.util
import json
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from hrma.mesh import signature as imza_mod
from hrma.mesh.signature import (SIGNATURE_HEX_LENGTH, SIGNATURE_SCHEMA,
                                 EmptySetError, MeshSignatureError,
                                 canonical_json, is_signature, mesh_signature)
from hrma.mesh._girdi import MeshError

KOK = Path(__file__).resolve().parents[1]
IMZA_URETICISI = 'tests.test_ag_imzasi.ornek_ag'


def ornek_ag():
    """İki tet10'luk küçük, elle kurulmuş ağ (geometrisi önemsiz değil:
    ortak yüzlü iki düz kenarlı tet)."""
    kose = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
                     [0.0, 0.0, 1.0], [1.0, 1.0, 1.0]])
    tets = [(0, 1, 2, 3), (1, 2, 3, 4)]
    kenar = ((0, 1), (1, 2), (2, 0), (3, 0), (3, 2), (3, 1))
    nodes = [tuple(p) for p in kose]
    idx = {}
    elems = []
    for t in tets:
        row = list(t)
        for i, j in kenar:
            key = frozenset((t[i], t[j]))
            if key not in idx:
                idx[key] = len(nodes)
                nodes.append(tuple(0.5 * (kose[t[i]] + kose[t[j]])))
            row.append(idx[key])
        elems.append(row)
    nodes = np.array(nodes, dtype=float)
    elems = np.array(elems, dtype=np.int64)
    groups = {
        'INNER': ('face', np.array([[0, 0], [1, 2]])),
        'SYM_A': ('node', np.array([0, 1, 2, 5])),
        'ALL': ('element', np.array([0, 1])),
    }
    params = {'n': 2, 'r': [0.05, 0.06], 'ad': 'çeyrek'}
    return nodes, elems, groups, params


def _imza(**degis):
    nodes, elems, groups, params = ornek_ag()
    kw = dict(kind='tet10', nodes=nodes, elems=elems, groups=groups,
              params=params, generator=IMZA_URETICISI,
              plan_signature='0123456789abcdef')
    kw.update(degis)
    return mesh_signature(**kw)


# ---------------------------------------------------------------------------
# Bağımsız ikinci yol: çerçeveli bayt akışı elle
# ---------------------------------------------------------------------------
def _u64(n):
    return struct.pack('<Q', n)


def _bolum(etiket, veri):
    e = etiket.encode('ascii')
    return _u64(len(e)) + e + _u64(len(veri)) + veri


def _metin(etiket, s):
    return _bolum(etiket + ':absent', b'') if s is None else \
        _bolum(etiket, s.encode('utf-8'))


def _dizi(etiket, a, dtype):
    a = np.asarray(a)
    sekil = b''.join(_u64(int(x)) for x in a.shape)
    b = np.ascontiguousarray(a, dtype=dtype)
    if b.dtype.kind == 'f':
        b = np.where(b == 0.0, 0.0, b).astype(dtype)      # −0 → +0
    return (_bolum(etiket + ':shape', _u64(a.ndim) + sekil)
            + _bolum(etiket, b.tobytes()))


def _elle_ozet(kind, nodes, elems, groups, params, generator, plan):
    akis = b'HRMA-MESH-SIGNATURE\x00'
    akis += _metin('schema', 'hrma.mesh.signature.v1')
    akis += _metin('kind', kind)
    akis += _metin('generator', generator)
    akis += _metin('params', None if params is None else json.dumps(
        params, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
        allow_nan=False))
    akis += _metin('plan_signature', plan)
    akis += _dizi('nodes', nodes, '<f8')
    akis += _dizi('elems', elems, '<i8')
    akis += _bolum('groups:count', _u64(len(groups)))
    for ad in sorted(groups):
        tur, uye = groups[ad]
        uye = np.asarray(uye)
        uye = uye[np.lexsort(uye.T[::-1])] if uye.ndim == 2 else np.sort(uye)
        akis += _metin('group:name', ad) + _metin('group:kind', tur)
        akis += _dizi('group:ids', uye, '<i8')
    return hashlib.sha256(akis).hexdigest()


#: Platform çapası. ``ornek_ag`` + plan imzası '0123456789abcdef' girdisinin
#: tam SHA-256 özeti — 19 Eki 2026'da bu modülle ÖLÇÜLDÜ (macOS arm64,
#: numpy 1.26.4) ve ``_elle_ozet`` bağımsız yoluyla aynı çıktı. CI
#: (linux/x86_64) aynı sayıyı vermezse imza platforma bağlı demektir.
ALTIN_OZET = ('7412d14493f4092253f52b1eafbe7641'
              '9392db6e45887ee47f20dea16d7d115c')


class TestAyniAgAyniImza:
    def test_iki_cagri_ayni(self):
        assert _imza() == _imza()

    def test_bellek_duzeni_ve_tamsayi_genisligi_imzayi_degistirmez(self):
        nodes, elems, groups, params = ornek_ag()
        a = _imza()
        b = _imza(nodes=np.asfortranarray(nodes),
                  elems=elems.astype(np.int32))
        assert a.digest == b.digest

    def test_grup_uye_sirasi_kume_anlami(self):
        nodes, elems, groups, params = ornek_ag()
        g2 = dict(groups)
        g2['SYM_A'] = ('node', np.array([5, 2, 0, 1]))
        g2['INNER'] = ('face', np.array([[1, 2], [0, 0]]))
        assert _imza(groups=g2).digest == _imza().digest

    def test_eksi_sifir_arti_sifirla_ayni(self):
        nodes, *_ = ornek_ag()
        n2 = nodes.copy()
        n2[0, 0] = -0.0
        assert np.signbit(n2[0, 0])
        assert _imza(nodes=n2).digest == _imza().digest

    def test_blok_boyu_imzayi_degistirmez(self, monkeypatch):
        a = _imza().digest
        for blok in (1, 3):
            monkeypatch.setattr(imza_mod, '_BLOK_SATIR', blok)
            assert _imza().digest == a

    def test_bagimsiz_ikinci_yol_ayni_ozet(self):
        nodes, elems, groups, params = ornek_ag()
        beklenen = _elle_ozet('tet10', nodes, elems, groups, params,
                              IMZA_URETICISI, '0123456789abcdef')
        s = _imza()
        assert s.digest == beklenen
        assert s.signature == beklenen[:SIGNATURE_HEX_LENGTH]

    def test_platform_capasi_altin_ozet(self):
        assert _imza().digest == ALTIN_OZET

    def test_ayri_surecte_ayni(self):
        betik = (
            'import sys; sys.path.insert(0, %r)\n'
            'from tests.test_ag_imzasi import _imza\n'
            'print(_imza().digest)\n' % str(KOK))
        sonuc = subprocess.run([sys.executable, '-c', betik],
                               capture_output=True, text=True, timeout=120,
                               env={'PYTHONHASHSEED': '12345',
                                    'PATH': '/usr/bin:/bin'})
        assert sonuc.returncode == 0, sonuc.stderr
        assert sonuc.stdout.strip() == _imza().digest

    def test_sonuc_alanlari(self):
        s = _imza()
        assert is_signature(s.signature) and len(s.digest) == 64
        assert s.schema == SIGNATURE_SCHEMA and s.kind == 'tet10'
        assert s.n_nodes == 14 and s.n_elems == 2
        assert s.group_names == ('ALL', 'INNER', 'SYM_A')
        for bolum in ('nodes', 'elems', 'params', 'plan_signature',
                      'group:ids', 'group:name', 'group:kind'):
            assert bolum in s.covered
        d = s.as_dict()
        assert d['signature'] == s.signature and d['groups'] == list(
            s.group_names)


class TestDegisinceFarkliImza:
    """Her değişiklik imzayı DEĞİŞTİRMELİ (ters yön: sahte eşitlik yok)."""

    def _farkli(self, **degis):
        assert _imza(**degis).digest != _imza().digest

    def test_dugum_sirasi(self):
        nodes, elems, *_ = ornek_ag()
        perm = np.arange(len(nodes))
        perm[[0, 1]] = perm[[1, 0]]            # 0 ile 1 yer değiştirir
        ters = np.argsort(perm)
        # tutarlı yeniden numaralama: geometri AYNI, sıra farklı
        self._farkli(nodes=nodes[perm], elems=ters[elems],
                     groups={'ALL': ('element', np.array([0, 1]))})

    def test_eleman_sirasi(self):
        _, elems, *_ = ornek_ag()
        self._farkli(elems=elems[::-1].copy())

    def test_tet10_orta_dugum_9_10_takasi(self):
        _, elems, *_ = ornek_ag()
        e2 = elems.copy()
        e2[:, [8, 9]] = e2[:, [9, 8]]
        self._farkli(elems=e2)

    def test_tek_bit(self):
        nodes, *_ = ornek_ag()
        n2 = nodes.copy()
        n2[7, 2] = np.nextafter(n2[7, 2], np.inf)
        self._farkli(nodes=n2)

    def test_tek_bayt(self):
        nodes, *_ = ornek_ag()
        n2 = nodes.copy()
        bayt = n2.reshape(-1).view(np.uint8)
        bayt[40] ^= 0x01
        self._farkli(nodes=n2)

    def test_grup_etiketi(self):
        _, _, groups, _ = ornek_ag()
        g2 = dict(groups)
        g2['OUTER'] = g2.pop('INNER')
        self._farkli(groups=g2)

    def test_yuz_etiketi_yerel_yuz(self):
        _, _, groups, _ = ornek_ag()
        g2 = dict(groups)
        g2['INNER'] = ('face', np.array([[0, 1], [1, 2]]))
        self._farkli(groups=g2)

    def test_grup_turu(self):
        _, _, groups, _ = ornek_ag()
        g2 = dict(groups)
        g2['ALL'] = ('node', np.array([0, 1]))
        self._farkli(groups=g2)

    def test_grup_uyesi(self):
        _, _, groups, _ = ornek_ag()
        g2 = dict(groups)
        g2['SYM_A'] = ('node', np.array([0, 1, 2, 6]))
        self._farkli(groups=g2)

    def test_grup_yok_ile_var_farkli(self):
        grupsuz, gruplu = _imza(groups=None), _imza()
        assert grupsuz.digest != gruplu.digest
        assert not grupsuz.group_names and gruplu.group_names

    def test_parametre(self):
        _, _, _, params = ornek_ag()
        self._farkli(params=dict(params, n=3))
        self._farkli(params=None)

    def test_uretici_tur_plan(self):
        self._farkli(generator='tests.baska.uretici')
        self._farkli(plan_signature='0123456789abcdee')
        self._farkli(plan_signature=None)
        nodes, elems, *_ = ornek_ag()
        self._farkli(kind='tet4', elems=elems[:, :4].copy())


class TestCfdIzgara:
    def _izgara(self, ni=3, nj=2):
        z = np.linspace(0.0, 1.0, ni + 1)
        r = np.linspace(0.1, 0.2, nj + 1)
        Z, R = np.meshgrid(z, r, indexing='ij')
        return np.stack([Z.ravel(), R.ravel()], axis=1)

    def test_ayni_ve_farkli(self):
        a = mesh_signature(kind='cfd_grid', nodes=self._izgara(),
                           grid_shape=(3, 2), generator='hrma.app._cfd_build_grid',
                           params={'resolution': 'coarse'})
        b = mesh_signature(kind='cfd_grid', nodes=self._izgara(),
                           grid_shape=(3, 2), generator='hrma.app._cfd_build_grid',
                           params={'resolution': 'coarse'})
        assert a == b and a.n_elems == 6
        c = mesh_signature(kind='cfd_grid', nodes=self._izgara(2, 3),
                           grid_shape=(2, 3), generator='hrma.app._cfd_build_grid',
                           params={'resolution': 'coarse'})
        assert c.digest != a.digest

    def test_sekil_uyusmazligi_ve_elems_yasak(self):
        with pytest.raises(MeshSignatureError):
            mesh_signature(kind='cfd_grid', nodes=self._izgara(),
                           grid_shape=(2, 2), generator='a.b')
        with pytest.raises(MeshSignatureError):
            mesh_signature(kind='cfd_grid', nodes=self._izgara(),
                           grid_shape=(3, 2), elems=np.zeros((1, 4), int),
                           generator='a.b')
        with pytest.raises(EmptySetError):
            mesh_signature(kind='cfd_grid', nodes=self._izgara(),
                           grid_shape=(0, 11), generator='a.b')


class TestBosKume:
    def test_bos_dugum(self):
        with pytest.raises(EmptySetError):
            _imza(nodes=np.zeros((0, 3)), elems=np.zeros((0, 10), int),
                  groups=None)

    def test_bos_eleman(self):
        with pytest.raises(EmptySetError):
            _imza(elems=np.zeros((0, 10), dtype=np.int64), groups=None)

    @pytest.mark.parametrize('tur,bos', [('node', np.zeros(0, int)),
                                         ('element', np.zeros(0, int)),
                                         ('face', np.zeros((0, 2), int))])
    def test_bos_grup(self, tur, bos):
        _, _, groups, _ = ornek_ag()
        g2 = dict(groups, SYM_B=(tur, bos))
        with pytest.raises(EmptySetError, match='SYM_B'):
            _imza(groups=g2)

    def test_hata_sinifi_hiyerarsisi(self):
        assert issubclass(EmptySetError, MeshError)
        assert issubclass(MeshSignatureError, MeshError)
        assert issubclass(MeshError, ValueError)


class TestGecersizGirdi:
    @pytest.mark.parametrize('deger', [np.nan, np.inf, -np.inf])
    def test_sonlu_olmayan_koordinat(self, deger):
        nodes, *_ = ornek_ag()
        n2 = nodes.copy()
        n2[3, 1] = deger
        with pytest.raises(MeshSignatureError, match='NaN/sonsuz'):
            _imza(nodes=n2)

    def test_kayan_noktali_indeks_reddedilir(self):
        _, elems, *_ = ornek_ag()
        with pytest.raises(MeshSignatureError, match='tamsayı'):
            _imza(elems=elems.astype(float))

    def test_bool_dugum_reddedilir(self):
        with pytest.raises(MeshSignatureError):
            _imza(nodes=np.ones((14, 3), dtype=bool))

    @pytest.mark.parametrize('deger', [-1, 14])
    def test_aralik_disi_indeks(self, deger):
        _, elems, *_ = ornek_ag()
        e2 = elems.copy()
        e2[1, 3] = deger
        with pytest.raises(MeshSignatureError, match='aralık dışı'):
            _imza(elems=e2)

    def test_yanlis_sekil(self):
        _, elems, *_ = ornek_ag()
        with pytest.raises(MeshSignatureError):
            _imza(elems=elems[:, :9].copy())
        with pytest.raises(MeshSignatureError):
            _imza(nodes=np.zeros((14, 4)))

    def test_bilinmeyen_tur_uretici_plan(self):
        with pytest.raises(MeshSignatureError, match='bilinmeyen'):
            _imza(kind='tet11')
        for kotu in ('', '1abc', 'a b', None):
            with pytest.raises(MeshSignatureError):
                _imza(generator=kotu)
        for kotu in ('0123456789ABCDEF', '0123', 'g123456789abcdef', 12):
            with pytest.raises(MeshSignatureError):
                _imza(plan_signature=kotu)

    def test_grup_kurallari(self):
        _, _, groups, _ = ornek_ag()
        with pytest.raises(MeshSignatureError, match='tekrar'):
            _imza(groups=dict(groups, B=('node', np.array([1, 1]))))
        with pytest.raises(MeshSignatureError, match='yerel yüz'):
            _imza(groups=dict(groups, B=('face', np.array([[0, 4]]))))
        with pytest.raises(MeshSignatureError, match='aralık dışı'):
            _imza(groups=dict(groups, B=('element', np.array([2]))))
        with pytest.raises(MeshSignatureError, match='grup adı'):
            _imza(groups=dict(groups, **{'1X': ('node', np.array([1]))}))
        with pytest.raises(MeshSignatureError, match='grup türü'):
            _imza(groups=dict(groups, B=('edge', np.array([1]))))
        with pytest.raises(MeshSignatureError, match='grup türü'):
            _imza(groups=dict(groups, B=np.array([[1, 2], [3, 4]])))

    def test_json_disi_parametre(self):
        with pytest.raises(MeshSignatureError, match='JSON'):
            _imza(params={'x': object()})
        with pytest.raises(MeshSignatureError, match='JSON'):
            _imza(params={'x': float('nan')})

    def test_numpy_skalerleri_yerli_turle_ayni(self):
        a = _imza(params={'n': np.int64(2), 'f': np.float64(0.5)})
        b = _imza(params={'n': 2, 'f': 0.5})
        assert a.digest == b.digest


class TestTekKaynakEsitligi:
    """CAD montaj planının imza ayarlarıyla aynı (parametre tutarlılığı).

    ``hrma.export`` paket ``__init__``i ağır modülleri ithal ettiği için
    ``motor_assembly.py`` dosyadan doğrudan yüklenir (yalnız hashlib/json/math
    ithal eder).
    """

    @pytest.fixture(scope='class')
    def montaj(self):
        yol = KOK / 'hrma' / 'export' / 'motor_assembly.py'
        spec = importlib.util.spec_from_file_location('_montaj_tek', yol)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_imza_uzunlugu_ayni(self, montaj):
        assert SIGNATURE_HEX_LENGTH == montaj.SIGNATURE_HEX_LENGTH

    def test_kanonik_json_ayni(self, montaj):
        ornek = {'b': [1, 2.5, 'ğüş'], 'a': {'z': None, 'y': True},
                 'c': 1e-300}
        assert canonical_json(ornek) == montaj.canonical_json(ornek)

    def test_plan_imzasi_bicimi_kabul(self, montaj):
        # 3.0.8 (19 Kas, ana model): CAD-CV1 plan_signature'ı plan v2
        # sözleşmesine taşıdı (parts, rules_version, schema_version); çağrı
        # modülün kendi rules_version()'ıyla yapılır (tek kaynak).
        p = montaj.plan_signature([{'id': 'x', 'v': 1}], montaj.rules_version())
        assert is_signature(p)
        assert _imza(plan_signature=p).plan_signature == p
