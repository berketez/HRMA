"""C-0 (S32a-5 kalem 7): 3B CFD deney veri dosyaları + sayısallaştırma aracı bekçisi.

Hafif (saniyeler): yalnız ``data/cfd3d_referans/`` ve ``tools/olc_cfd3d_veri.py``
okunur; docs/ kanıtına ve PDF'lere bağlı DEĞİL (docs'suz yayın dalında da koşar).
Ters mutasyonlar her bekçinin gerçekten ısırdığını gösterir.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import olc_cfd3d_veri as ov  # noqa: E402

DENEY = ROOT / "data" / "cfd3d_referans" / "deney"
KILIT = ROOT / "data" / "cfd3d_referans" / "a5" / "olcut_a5.json"
DOSYALAR = sorted(DENEY.glob("*.json"))


def _oku(ad: str) -> dict:
    return ov.json_oku(DENEY / ad)


# ------------------------------------------------------------------ geçerlilik
def test_bes_dosya_var():
    adlar = {p.name for p in DOSYALAR}
    assert {"dlr_tic_2007.json", "baars_2012_top.json", "martelli_2020_tic.json",
            "plume_alt_vakalar.json", "olcut_cfd3d_taslak.json"} <= adlar


@pytest.mark.parametrize("yol", DOSYALAR, ids=lambda p: p.name)
def test_dosya_semaya_uyuyor(yol):
    assert ov.dogrula_dosya(yol) == []


def test_dlr_tic_yeniden_kurulabilir():
    d = _oku("dlr_tic_2007.json")
    assert d["_status"] == "RECONSTRUCTED"
    assert d["yeniden_kurulum"]["nitelik"] == "tam"
    k = d["geometri"]["kontur"]
    s = ov.kontur_denetle(k["noktalar_x_r_bolu_rt"], L_bolu_rt=k["beyan"]["L_bolu_rt"],
                          Re_bolu_rt=k["beyan"]["Re_bolu_rt"])
    assert s["gecti"], s["hatalar"]
    assert s["olcum"]["n"] == 152 and k["ham_satir_sayisi"] == 153
    assert math.isclose(s["olcum"]["alan_orani"], 3.744 ** 2)
    assert d["x_sep_tanimi"]["tanim"] == "teget_kesisim"
    assert d["olcumler"]["ayrilma"]["x_sep_bolu_rt"]["deger"] == 6.6
    assert len(d["olcumler"]["duvar_basinci"]["noktalar"]) == 27


def test_baars_sekilden_kuruldu_martelli_tahminle_doldurulmamis():
    b = _oku("baars_2012_top.json")
    m = _oku("martelli_2020_tic.json")
    assert b["_status"] == "RECONSTRUCTED"
    assert b["yeniden_kurulum"]["nitelik"] == "varsayimla"
    assert "yakınsak" in " ".join(b["yeniden_kurulum"]["varsayimlar"]).lower()
    assert len(b["olcumler"]["statik_duvar_basinci"]["profil_npr25"]["deger"]) == 37
    assert m["_status"] == "RECONSTRUCTION_PENDING"
    assert m["geometri"]["kontur"]["noktalar_x_r_bolu_rt"] is None
    assert m["yeniden_kurulum"]["tarif"] and m["yeniden_kurulum"]["varsayimlar"]


# ------------------------------------------------------------------ kilitle tutarlılık
def test_a5_kilidi_degismedi():
    md5 = hashlib.md5(KILIT.read_bytes()).hexdigest()
    beklenen = (KILIT.parent / "olcut_a5.json.md5").read_text().split()[0]
    assert md5 == beklenen


def test_deney_dosyalari_kilitle_celismiyor():
    kilit = json.loads(KILIT.read_text(encoding="utf-8"))
    vb, vi = kilit["vaka"]["birincil"], kilit["vaka"]["ikincil"]
    assert (ROOT / vb["veri_dosyasi"]).name == "baars_2012_top.json"
    assert (ROOT / vi["veri_dosyasi"]).name == "martelli_2020_tic.json"
    b = _oku("baars_2012_top.json")
    m = _oku("martelli_2020_tic.json")
    assert b["vaka"]["npr_a5"]["deger"] == vb["npr"]["deger"]
    assert b["vaka"]["T0"]["deger"] == vb["T0"]["deger"]
    assert m["vaka"]["npr"]["deger"] == vi["npr"]["deger"]
    assert m["vaka"]["T0"]["deger"] == vi["T0"]["deger"]
    f_kilit = kilit["olcutler"]["K4"]["vaka_degerleri"]["martelli_2020_tic"]["f_min"]["deger"]
    sayisal = {t["f"]["deger"] for t in m["olcumler"]["spektral_tepeler"]["sayisal_tepeler_deney_degildir"]}
    assert f_kilit in sayisal and f_kilit == min(sayisal)


def test_martelli_yuzde79_kullanilmiyor():
    m = _oku("martelli_2020_tic.json")
    y = m["geometri"]["yuzde79_celiskisi"]
    assert 0.94 < y["L_orani_AR38"]["deger"] < 0.97
    assert "KULLANILMAZ" in y["hukum"]


# ------------------------------------------------------------------ ters mutasyonlar
@pytest.fixture()
def dlr():
    return _oku("dlr_tic_2007.json")


def test_ters_eksik_kok_anahtar(dlr):
    del dlr["kullanim"]
    assert any("'kullanim' eksik" in h for h in ov.dogrula_sozluk(dlr))


def test_ters_bilinmeyen_kok_anahtar(dlr):
    dlr["sahte"] = 1
    assert any("bilinmeyen anahtar" in h for h in ov.dogrula_sozluk(dlr))


def test_ters_null_kaynakli(dlr):
    dlr["vaka"]["npr"]["deger"] = None
    assert any("deger = null iken durum KAYNAKLI" in h for h in ov.dogrula_sozluk(dlr))


def test_ters_belirsizliksiz_sayisallastirma():
    m = _oku("martelli_2020_tic.json")
    del m["olcumler"]["ayrilma"]["x_sep_en_dusuk_p_portu"]["belirsizlik"]
    assert any("belirsizlik" in h for h in ov.dogrula_sozluk(m))


def test_ters_kurulamazda_kontur_noktasi():
    b = _oku("baars_2012_top.json")
    b["_status"] = "NOT_RECONSTRUCTIBLE"
    b["geometri"]["kontur"]["noktalar_x_r_bolu_rt"] = [[0.0, 1.0]] * 12
    assert any("tahminle doldurma yasak" in h for h in ov.dogrula_sozluk(b))


def test_ters_bekleyen_kurulumda_tarif_yok():
    m = _oku("martelli_2020_tic.json")
    m["yeniden_kurulum"]["tarif"] = []
    assert any("RECONSTRUCTION_PENDING" in h for h in ov.dogrula_sozluk(m))


def test_ters_kontur_sirasi(dlr):
    n = dlr["geometri"]["kontur"]["noktalar_x_r_bolu_rt"]
    n[100], n[101] = n[101], n[100]
    assert any("kesin artan" in h for h in ov.dogrula_sozluk(dlr))


def test_ters_bogaz_olcegi(dlr):
    k = dlr["geometri"]["kontur"]
    k["noktalar_x_r_bolu_rt"] = [[x, r * 1.01] for x, r in k["noktalar_x_r_bolu_rt"]]
    hatalar = ov.dogrula_sozluk(dlr)
    assert any("boğaz R/R*" in h for h in hatalar)
    assert any("çıkış R/R*" in h for h in hatalar)


def test_ters_cikis_boyu(dlr):
    dlr["geometri"]["kontur"]["beyan"]["L_bolu_rt"] = 9.5
    assert any("beyan L/R*" in h for h in ov.dogrula_sozluk(dlr))


def test_ters_xsep_tanimi(dlr):
    dlr["x_sep_tanimi"]["tanim"] = "goz_karari"
    assert any("x_sep_tanimi.tanim geçersiz" in h for h in ov.dogrula_sozluk(dlr))


def test_ters_status(dlr):
    dlr["_status"] = "BELKI"
    assert any("_status geçersiz" in h for h in ov.dogrula_sozluk(dlr))


def test_ters_bilinmeyen_sema(dlr):
    dlr["_sema"] = "hrma.baska/9"
    assert ov.dogrula_sozluk(dlr) == ["bilinmeyen _sema: 'hrma.baska/9'"]


def test_ters_nan_ve_yinelenen_anahtar(tmp_path):
    nan = tmp_path / "nan.json"
    nan.write_text('{"a": NaN}', encoding="utf-8")
    with pytest.raises(ov.VeriHatasi):
        ov.json_oku(nan)
    cift = tmp_path / "cift.json"
    cift.write_text('{"a": 1, "a": 2}', encoding="utf-8")
    with pytest.raises(ov.VeriHatasi):
        ov.json_oku(cift)


def test_ters_yol_gecisi(tmp_path):
    with pytest.raises(ov.VeriHatasi):
        ov.guvenli_yol("data/../data/cfd3d_referans/deney/dlr_tic_2007.json")
    disari = tmp_path / "x.json"
    disari.write_text("{}", encoding="utf-8")
    with pytest.raises(ov.VeriHatasi):
        ov.guvenli_yol(disari)
    with pytest.raises(ov.VeriHatasi):
        ov.guvenli_yol(ROOT / "tools" / "olc_cfd3d_veri.py")
    assert ov.dogrula_dosya(disari)  # kök dışı → hata listesi, istisna sızmaz


def test_ters_mutasyon_kopyasi_asli_bozmaz(dlr):
    asil = copy.deepcopy(dlr)
    dlr["vaka"]["npr"]["deger"] = None
    assert ov.dogrula_sozluk(asil) == []


# ------------------------------------------------------------------ sayısallaştırma eşlemesi
def test_eksen_dogrusal_ve_log():
    e = ov.Eksen(p0=100, p1=300, v0=0.0, v1=10.0)
    assert math.isclose(e.deger(200), 5.0)
    assert math.isclose(e.belirsizlik(200, 2.0), 0.1)
    lg = ov.Eksen(p0=0, p1=300, v0=10.0, v1=1e4, log=True)
    assert math.isclose(lg.deger(100), 100.0)
    assert math.isclose(lg.deger(200), 1000.0)
    noktalar = ov.sayisallastir([(100, 150)], lg, e, 1.0, 1.0)
    assert math.isclose(noktalar[0]["x"], 100.0) and noktalar[0]["x_pm"] > 0


@pytest.mark.parametrize("kw", [
    dict(p0=1, p1=1, v0=0, v1=1),
    dict(p0=0, p1=1, v0=0, v1=0),
    dict(p0=0, p1=1, v0=0, v1=10, log=True),
    dict(p0=0, p1=float("nan"), v0=0, v1=1),
])
def test_ters_gecersiz_eksen(kw):
    with pytest.raises(ov.VeriHatasi):
        ov.Eksen(**kw)


def test_ters_bos_sayisallastirma():
    e = ov.Eksen(p0=0, p1=1, v0=0, v1=1)
    with pytest.raises(ov.VeriHatasi):
        ov.sayisallastir([], e, e, 1.0, 1.0)
