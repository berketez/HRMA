"""CV-8b: eski mühendislik kesiti (``DetailedCADGenerator``) sökümü.

Söküm iki yamadır (``docs/scofield/raw/OH/V310/sahne/yamalar/02``, ``03``)
ve eski ``/liquid`` sayfası kalkmadan da uygulanabilir. Bu dosya envanteri
kilitler: söküm uygulanmadıysa kullanan yerler tam olarak listedekilerdir,
uygulandıysa üründe hiçbir iz yoktur. Yeni bir kullanım eklenirse kırmızıdır.
"""
import re
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
IZ = re.compile(r'\bDetailedCADGenerator\b|/api/detailed-cad'
                r'|\bgenerateDetailedCAD\b')

#: Ürün dosyası -> izin türü. Sökümde hepsi temizlenir; ``yorum`` satırları
#: yalnız anlatımdır, davranışa girmez.
URUN = {
    'hrma/export/cad_visualization.py': 'tanım',
    'hrma/app.py': 'uç',
    'hrma/templates/liquid.html': 'düğme',
    'hrma/static/js/i18n_charts.js': 'yorum',
    'tools/fuzz_api.py': 'liste',
}
#: Sökülen parçayı çağıran testler (03 yaması bunları çevirir).
TEST = {
    'tests/support/uc_katalogu.py', 'tests/support/uc_yukleri.json',
    'tests/test_d15_ihracat_a1.py', 'tests/test_d15_sablonlar_a1.py',
    'tests/test_d16_kati_a1.py', 'tests/test_d16_sivi_a1.py',
    'tests/test_d17_app_api_a1.py', 'tests/test_d19_ihracat_a1.py',
    'tests/test_d20_ihracat_a1.py', 'tests/test_d22_ihracat_a1.py',
    'tests/test_d25_ihracat_a1.py', 'tests/test_d30_app_api_uc_a1.py',
    'tests/test_d37_panel_dil_a1.py', 'tests/test_d37_sahte_veri_a1.py',
    'tests/test_export_real_data.py', 'tests/test_fig_json_gate.py',
    'tests/test_z5s_cadgeo.py', 'tests/test_z5s_ihracat_kapisi.py',
}


def _izli(kokler, uzantilar):
    out = set()
    for k in kokler:
        for y in (KOK / k).rglob('*'):
            if y.suffix in uzantilar and y.is_file() and \
                    'vendor' not in y.parts and '__pycache__' not in y.parts \
                    and y.name != Path(__file__).name:
                if IZ.search(y.read_text(encoding='utf-8', errors='replace')):
                    out.add(str(y.relative_to(KOK)))
    return out


def _sokuldu():
    return 'class DetailedCADGenerator' not in (
        KOK / 'hrma/export/cad_visualization.py').read_text(encoding='utf-8')


def test_urun_envanteri_tam():
    izli = _izli(['hrma', 'tools'], {'.py', '.js', '.html', '.json'})
    if _sokuldu():
        # Geriye yalnız davranışa girmeyen yorumlar kalabilir.
        assert izli <= {k for k, v in URUN.items()
                        if v == 'yorum'} | {
                            'hrma/app.py', 'hrma/export/cad_visualization.py'}
        a = (KOK / 'hrma/app.py').read_text(encoding='utf-8')
        assert not re.search(r"route\(['\"]/api/detailed-cad", a)
        assert 'import DetailedCADGenerator' not in a
    else:
        assert izli == set(URUN)


def test_test_envanteri_tam():
    izli = _izli(['tests'], {'.py', '.json'})
    if _sokuldu():
        # Kalan iz yalnız açıklama satırlarındadır: hiçbir test çağırmaz.
        for y in izli:
            for s in (KOK / y).read_text(encoding='utf-8').splitlines():
                if IZ.search(s):
                    assert 'import' not in s and '.post(' not in s, (y, s)
    else:
        assert izli == TEST


def test_yeni_arayuz_eski_ureticiyi_kullanmaz():
    """Yeni ekranların 3B'si tam motor montajıdır, eski kesit değil."""
    for y in (KOK / 'hrma/static/ui').rglob('*.js'):
        assert not IZ.search(y.read_text(encoding='utf-8')), y.name


def test_sokulen_uc_404_verir():
    if not _sokuldu():
        pytest.skip('söküm yaması bu ağaçta uygulanmadı')
    from hrma.app import app
    assert app.test_client().post('/api/detailed-cad/liquid', json={
        'chamber_diameter': 100.0}).status_code == 404
