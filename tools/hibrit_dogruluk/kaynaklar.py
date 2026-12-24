"""Hibrit doğruluk kulvarı — yayımlanmış regresyon yasaları (kaynaklı sabitler).

Bağıntı her yerde ``r = a * G_ox**n``; kaynak birimi r [mm/s], G [g/cm²·s].
Bu modül HRMA'nın kendi katsayısını KOPYALAMAZ; ürün çifti çalışma anında
``hrma.data.propellant_database`` içinden okunur (``product_law``).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PowerLaw:
    """r[mm/s] = a * (G_ox[g/cm²·s])**n"""

    key: str
    a: float
    n: float
    source: str
    access: str

    def rate_mmps(self, gox_gpcm2s):
        return self.a * gox_gpcm2s ** self.n

    @property
    def a_si(self) -> float:
        """r[m/s] = a_si * (G_ox[kg/m²·s])**n için katsayı (1 g/cm²·s = 10 kg/m²·s)."""
        return self.a * 1e-3 * 10.0 ** (-self.n)


# HTPB/N2O — Doran ve ark. 2007. Birincil bildiri (AIAA 2007-5352) ücretli,
# tam metni OKUNMADI. Sayı üç bağımsız ikincil izle ve bir eğriyle bağlıdır:
#   (1) Wikipedia "Hybrid rocket fuel regression", katsayı tablosu, N2O/HTPB
#       satırı: a = 0.1876, n = 0.347, künye "Doran et al. (2007), AIAA"
#       (SI akı; 0.417 * 10**-0.347 = 0.18757). Okundu 22 Ara 2026.
#   (2) Politecnico di Milano YL tezi (Paquot): 0.188 / 0.35, künye [97] Doran.
#       Yalnız arama özetinden görüldü; belge 403 verdi.
#   (3) Rezaei ve ark. 2018 Şekil 11, "Doran et al., 2007, HTPB/N2O" eğrisi —
#       yerelde okunan açık PDF; ``sekil11.py`` eğriyi sayısallaştırır.
# Aynı bildirinin HDPE satırı ayrı bir hakemli makalede doğrulanır: Hokkaido
# (JPP, huscap 81670) "Doran et al. report a = 0.116 and n = 0.33" (kg/m²·s);
# 0.248 * 10**-0.331 = 0.1157.
DORAN_2007_HTPB_N2O = PowerLaw(
    "doran2007_htpb_n2o", 0.417, 0.347,
    "Doran, Dyer, Lohner, Dunn, Cantwell, Zilliac, AIAA 2007-5352 (HTPB/N2O)",
    "birincil okunmadı; Rezaei 2018 Şekil 11 eğrisi + Wikipedia tablosu")

# Rezaei, Soltani, Mohammadi, Scientia Iranica B 25(1) 2018, Eş. (10), s. 259.
REZAEI_2018_EQ10 = PowerLaw(
    "rezaei2018_eq10", 0.3977, 0.3667,
    "Rezaei et al., Scientia Iranica B 25(1):253-265, 2018, Eq. (10)",
    "birincil okundu (açık PDF)")

# Whitmore 2020 (Aerospace) Tablo 4 derlemesi, N2O/HTPB satırı; depodaki kayıt
# hyb-whitmore2020-multi-regfit-literature: a = 0.00795 cm/s, n = 0.773.
WHITMORE_2020_HTPB_N2O = PowerLaw(
    "whitmore2020_htpb_n2o", 0.0795, 0.773,
    "Whitmore, Aerospace 7(4) 2020, Table 4 (N2O/HTPB row)",
    "depo kaydı hyb-whitmore2020-multi-regfit-literature")


def product_law(fuel_key: str) -> PowerLaw:
    """HRMA'nın bugün kullandığı çift (üründen okunur, kopyalanmaz)."""
    from hrma.data.propellant_database import (HYBRID_REGRESSION_COEFFICIENTS,
                                               HYBRID_REGRESSION_SOURCES)
    row = HYBRID_REGRESSION_COEFFICIENTS[fuel_key]
    n = float(row["n"])
    return PowerLaw(f"hrma_{fuel_key}", float(row["a"]) * 1e3 * 10.0 ** n, n,
                    HYBRID_REGRESSION_SOURCES[fuel_key]["citation"],
                    "ürün tablosu")
