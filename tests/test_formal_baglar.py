# -*- coding: utf-8 -*-
"""Biçimsel bağ denetimi (``formal/check.py``) çapa tabanlıdır (H1-0, A21).

Kapattığı kusur: satır numarası otorite sayılınca ilgisiz her ekleme bağı
"koparıyordu". Ölçüldü: 19 Eki 2026'da 64 kayıtta 17, 23 Ara 2026'da birleşik
dalda (c583649cd) 11 kayma; ikisinde de çapa metinleri dosyada duruyordu.

Yeni sözleşme:
  * bağ, registry'deki ``anchor`` metniyle (Python) ve ``theorem <kısa ad>``
    BİLDİRİMİYLE (Lean) kurulur; satır numarası yalnız ipucudur;
  * çapa dosyada TEK satırda bulunmalı — hiç yoksa ya da birden fazla
    satırda geçiyorsa HATA (ipucuna "en yakın"ı seçmek YOK, fail-closed);
  * şema bozuk, dosya yok, yol depo dışına çıkıyor → HATA;
  * kaymış ipucu hata değil bilgidir; ``--update-hints`` yazar.

Lean gerekmez. Bu dosya CI dilimlerinde koştuğu için bağ denetiminin ayrı bir
iş akışı adımına ihtiyacı yoktur.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

DEPO = Path(__file__).resolve().parents[1]
CHECK_PY = DEPO / "formal" / "check.py"
REGISTRY = DEPO / "formal" / "registry.json"


def _check_modulu():
    spec = importlib.util.spec_from_file_location("hrma_formal_check", CHECK_PY)
    mod = importlib.util.module_from_spec(spec)
    # dataclass + ertelenmiş açıklamalar modülü sys.modules'te arar.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


chk = _check_modulu()


def _gercek_kayitlar():
    return json.loads(REGISTRY.read_text(encoding="utf-8"))["entries"]


# ---------------------------------------------------------------------------
# Sentetik depo: her durumu gerçek ürün dosyasına dokunmadan kurmak için
# ---------------------------------------------------------------------------

LEAN_METNI = """namespace HRMA
-- theorem foo burada yalnız ANILIR; bildirim değildir
theorem foo (x : Nat) : x = x := rfl

theorem foo_bar (x : Nat) : x = x := rfl
end HRMA
"""

PY_METNI = """def f(x):
    y = x + 1
    tekil_capa = y * 2
    return tekil_capa
"""


@pytest.fixture
def depo(tmp_path):
    (tmp_path / "formal").mkdir()
    (tmp_path / "pkg").mkdir()
    (tmp_path / "formal" / "L.lean").write_text(LEAN_METNI, encoding="utf-8")
    (tmp_path / "pkg" / "m.py").write_text(PY_METNI, encoding="utf-8")
    return tmp_path


def _kayit(**degis):
    e = {
        "theorem": "HRMA.foo",
        "lean_file": "formal/L.lean",
        "lean_line": 3,
        "python_file": "pkg/m.py",
        "python_line": 3,
        "anchor": "tekil_capa = y * 2",
        "status": "proved",
    }
    e.update(degis)
    return e


class TestCapaSozlesmesi:
    def test_tekil_capa_ve_dogru_ipucu_temiz(self, depo):
        rep = chk.link_check([_kayit()], depo)
        assert rep.errors == [] and rep.stale_hints == [] and rep.checked == 1

    def test_kaymis_ipucu_hata_degil_bilgi(self, depo):
        """Eski davranış: satır kayması = HATA. Yeni: çapa tekilse bağ yerinde."""
        rep = chk.link_check([_kayit(python_line=1, lean_line=99)], depo)
        assert rep.errors == []
        assert sorted(rep.stale_hints) == [(0, "lean_line", 99, 3),
                                          (0, "python_line", 1, 3)]

    def test_capa_yoksa_hata(self, depo):
        rep = chk.link_check([_kayit(anchor="olmayan_capa = 0")], depo)
        assert len(rep.errors) == 1 and "hiç yok" in rep.errors[0]

    def test_capa_iki_satirda_ise_belirsizlik_hatasi(self, depo):
        """İpucu isabetlerden birini gösterse bile 'en yakın' SEÇİLMEZ."""
        rep = chk.link_check([_kayit(anchor="tekil_capa", python_line=3)], depo)
        assert len(rep.errors) == 1
        assert "BELİRSİZ" in rep.errors[0] and "3, 4" in rep.errors[0]

    def test_lean_onek_adi_ayri_teoremle_karismaz(self, depo):
        """`theorem foo` araması `theorem foo_bar`ı ve yorumdaki anılmayı saymaz."""
        rep = chk.link_check([_kayit()], depo)
        assert rep.errors == []
        rep2 = chk.link_check([_kayit(theorem="HRMA.foo_bar", lean_line=5)], depo)
        assert rep2.errors == [] and rep2.stale_hints == []

    def test_lean_cift_bildirim_belirsiz(self, depo):
        yol = depo / "formal" / "L.lean"
        yol.write_text(LEAN_METNI + "theorem foo (y : Nat) : y = y := rfl\n",
                       encoding="utf-8")
        rep = chk.link_check([_kayit()], depo)
        assert len(rep.errors) == 1 and "BELİRSİZ" in rep.errors[0]

    def test_lean_teoremi_yoksa_hata(self, depo):
        rep = chk.link_check([_kayit(theorem="HRMA.yok")], depo)
        assert len(rep.errors) == 1
        assert "HRMA.yok" in rep.errors[0] and "hiç yok" in rep.errors[0]

    @pytest.mark.parametrize("alan,deger,parca", [
        ("python_file", "pkg/yok.py", "dosya yok"),
        ("python_file", "../disari.py", "depo dışına"),
        ("python_file", "/etc/passwd.py", "mutlak yol"),
        ("python_file", "formal/L.lean", "uzantı"),
        ("lean_file", "pkg/m.py", "uzantı"),
    ])
    def test_yol_fail_closed(self, depo, alan, deger, parca):
        rep = chk.link_check([_kayit(**{alan: deger})], depo)
        assert len(rep.errors) == 1 and parca in rep.errors[0], rep.errors

    @pytest.mark.parametrize("degis,parca", [
        ({"anchor": ""}, "anchor"),
        ({"anchor": "   "}, "boş"),
        ({"anchor": "a\nb"}, "tek satır"),
        ({"python_line": 0}, "≥ 1"),
        ({"python_line": True}, "int değil"),
        ({"lean_line": "3"}, "int değil"),
        ({"theorem": None}, "theorem"),
        ({"theorem": "HRMA."}, "kısa"),
    ])
    def test_sema_bozuksa_hata(self, depo, degis, parca):
        rep = chk.link_check([_kayit(**degis)], depo)
        assert rep.errors and any(parca in h for h in rep.errors), rep.errors
        assert rep.checked == 0

    def test_eksik_alan_hata(self, depo):
        e = _kayit()
        del e["anchor"]
        rep = chk.link_check([e], depo)
        assert rep.errors and "'anchor'" in rep.errors[0]


class TestIpucuGuncelleme:
    def test_update_hints_yalniz_ipucunu_yazar(self, depo):
        reg = depo / "formal" / "registry.json"
        veri = {"version": 1, "entries": [_kayit(python_line=1, lean_line=9)]}
        reg.write_text(json.dumps(veri, indent=2, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        hatalar, n = chk.update_hints(veri["entries"], reg, depo)
        assert hatalar == [] and n == 2
        yeni = json.loads(reg.read_text(encoding="utf-8"))
        beklenen = copy.deepcopy(veri)
        beklenen["entries"][0].update(python_line=3, lean_line=3)
        assert yeni == beklenen

    def test_hata_varsa_yazmaz(self, depo):
        reg = depo / "formal" / "registry.json"
        veri = {"version": 1, "entries": [_kayit(python_line=1),
                                          _kayit(anchor="olmayan")]}
        metin = json.dumps(veri, indent=2, ensure_ascii=False) + "\n"
        reg.write_text(metin, encoding="utf-8")
        hatalar, n = chk.update_hints(veri["entries"], reg, depo)
        assert hatalar and n == 0
        assert reg.read_text(encoding="utf-8") == metin


# ---------------------------------------------------------------------------
# Gerçek kayıt defteri
# ---------------------------------------------------------------------------

class TestGercekKayitDefteri:
    def test_butun_baglar_yerinde(self):
        kayitlar = _gercek_kayitlar()
        rep = chk.link_check(kayitlar, DEPO)
        assert rep.errors == [], "\n".join(rep.errors)
        assert rep.checked == len(kayitlar) > 0

    def test_teorem_adlari_tekil(self):
        adlar = [e["theorem"] for e in _gercek_kayitlar()]
        assert len(adlar) == len(set(adlar))

    def test_capa_kaybolunca_kirmizi(self, tmp_path):
        """TERS MUTASYON: gerçek bir kaydın Python dosyası kopyalanır, çapa
        satırı bozulur → kırmızı; özgün kopyayla → yeşil."""
        e = _gercek_kayitlar()[0]
        for rel in (e["lean_file"], e["python_file"]):
            hedef = tmp_path / rel
            hedef.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(DEPO / rel, hedef)
        assert chk.link_check([e], tmp_path).errors == []

        py = tmp_path / e["python_file"]
        metin = py.read_text(encoding="utf-8")
        assert metin.count(e["anchor"]) == 1
        bozuk = e["anchor"][:3] + "§" + e["anchor"][3:]
        py.write_text(metin.replace(e["anchor"], bozuk, 1), encoding="utf-8")
        hatalar = chk.link_check([e], tmp_path).errors
        assert len(hatalar) == 1 and "hiç yok" in hatalar[0]

        py.write_text(metin + "\n# " + e["anchor"] + "\n", encoding="utf-8")
        hatalar = chk.link_check([e], tmp_path).errors
        assert len(hatalar) == 1 and "BELİRSİZ" in hatalar[0]

    def test_registry_capasi_bozulunca_kirmizi(self):
        kayitlar = copy.deepcopy(_gercek_kayitlar())
        kayitlar[5]["anchor"] += " # registry'de bozulmuş çapa"
        hatalar = chk.link_check(kayitlar, DEPO).errors
        assert len(hatalar) == 1 and kayitlar[5]["theorem"] in hatalar[0]

    def test_komut_satiri_cikis_kodu(self):
        sonuc = subprocess.run(
            [sys.executable, str(CHECK_PY), "--links-only"],
            capture_output=True, text=True, timeout=120, cwd=DEPO)
        assert sonuc.returncode == 0, sonuc.stdout + sonuc.stderr
        assert "TAMAM" in sonuc.stdout


class TestDerlemeBaslatilmaz:
    """Mathlib yerelde yoksa bayraksız koşu ağdan indirmeye kalkmaz."""

    def test_mathlib_yoksa_hata_soyler(self, tmp_path):
        ileti = chk.mathlib_error(tmp_path)
        assert ileti and "lake exe cache get" in ileti

    def test_mathlib_varsa_gecer(self, tmp_path):
        paket = tmp_path / ".lake" / "packages" / "mathlib"
        paket.mkdir(parents=True)
        (paket / "lakefile.lean").write_text("", encoding="utf-8")
        assert chk.mathlib_error(tmp_path) is None

    def test_bayraksiz_kosu_lake_cagirmaz(self, monkeypatch, capsys):
        cagrilar = []
        monkeypatch.setattr(chk, "mathlib_error", lambda: "Mathlib yerelde yok")
        monkeypatch.setattr(chk, "run_build", lambda: cagrilar.append("build") or [])
        monkeypatch.setattr(chk, "run_axiom_check",
                            lambda e: cagrilar.append("axiom") or [])
        monkeypatch.setattr(sys, "argv", ["check.py"])
        assert chk.main() == 1
        assert cagrilar == [] and "Mathlib yerelde yok" in capsys.readouterr().out


class TestSatirSorgusu:
    def test_locate_ipucunu_degil_capayi_okur(self, depo):
        assert chk.locate(_kayit(python_line=1, lean_line=99), depo) == {
            "lean_line": 3, "python_line": 3}

    def test_locate_bozuk_bagda_hata(self, depo):
        with pytest.raises(ValueError, match="hiç yok"):
            chk.locate(_kayit(anchor="olmayan"), depo)
