"""Kör sınama kampanyası: Fraters & Cervone 2016 (N₂O/PMMA, 330-1370 kg/m²·s).

Fraters, A. & Cervone, A., "Experimental Characterization of Combustion
Instabilities in High-Mass-Flux Hybrid Rocket Engines", J. Propul. Power 32(4),
2016. Tablo 2 (test başına) ve Tablo 3 (geometri) elle aktarıldı; yerel metin
``HRMA-kaynaklar/metin-tur3/KARS-YP/Cervone_2016.txt``. Verim kaynağın kendi η_c*'ıdır
(belirsizlik en çok %7,2); yakıt debisi belirsizliği en çok %29.

Doğrulama kayıt dizinine yazılmadı (o dizin bu kulvarın değildir). Son port çapı
kaynakta yoktur; yakıt debisi ve süreden geometriyle çıkar (çıkarım). Art oda ölçüsü
yazılmaz; ön yanma odası 30 mm çap, 10 mm boy.
"""

from __future__ import annotations

import math

import kayitlar  # noqa: F401  (yol kurulumu)

CAMPAIGN = "fraters2016"
#: Ortalama oksitleyici debisinin tanım süresi (kaynak, bölüm VI.A).
BURN_TIME_S = 2.67
#: (test, D0 mm, ṁ_ox g/s, ṁ_f g/s, O/F, Pc bar, η_c*)
TABLE_2 = ((1, 21.0, 114, 14, 7.9, 23.4, 0.99), (3, 12.0, 118, 15, 8.0, 21.3, 0.88),
           (4, 18.0, 142, 13, 10.7, 20.3, 0.90), (5, 12.0, 146, 12, 12.1, 18.8, 0.84),
           (9, 18.0, 142, 14, 10.4, 21.4, 0.94), (10, 12.0, 142, 13, 10.7, 17.9, 0.80),
           (12, 13.5, 140, 15, 9.6, 20.3, 0.89), (14, 13.5, 154, 13, 11.4, 21.7, 0.91),
           (15, 12.0, 155, 16, 9.9, 21.7, 0.87))
#: Boğaz çapı ve port boyu [mm]: test 1-3 enjektör 1; ötekiler 2 ve 3.
THROAT_MM, LENGTH_MM = {True: 10.0, False: 11.0}, {True: 165.0, False: 175.0}


def cases():
    """``kayitlar.load_cases`` ile aynı alan adları (yalnız kullanılanlar)."""
    from hrma.data.propellant_database import HYBRID_FUEL_DENSITY_KG_M3
    rho, out = float(HYBRID_FUEL_DENSITY_KG_M3["pmma"]), []
    for test, d0, m_ox, m_f, of, pc, eta in TABLE_2:
        first = test <= 3
        d0, length = d0 * 1e-3, LENGTH_MM[first] * 1e-3
        d1 = math.sqrt(d0 ** 2 + 4.0 * m_f * 1e-3 * BURN_TIME_S / (math.pi * rho * length))
        d_mean = 0.5 * (d0 + d1)
        out.append({
            "test_id": f"fraters2016-pmma-n2o-t{test:02d}", "campaign": CAMPAIGN,
            "fuel": "pmma", "oxidizer": "n2o", "neat": True, "valid": True,
            "mdot_ox": m_ox * 1e-3, "mdot_fuel": m_f * 1e-3, "t_burn": BURN_TIME_S,
            "d0": d0, "d_final_inferred": d1, "length": length, "d_outer": None,
            "d_throat": THROAT_MM[first] * 1e-3, "l_post": None, "l_chamber": None,
            "of": of, "gox": m_ox * 1e-3 / (math.pi / 4 * d_mean ** 2),
            "gox_initial": m_ox * 1e-3 / (math.pi / 4 * d0 ** 2),
            "rate": 0.5 * (d1 - d0) / BURN_TIME_S, "pc": pc * 1e5, "rho_fuel": rho,
            "c_star": None, "isp": None, "eta_c_star": eta})
    return out


if __name__ == "__main__":
    for c in cases():
        print(c["test_id"], *(round(c[k], 6) for k in ("d0", "d_final_inferred", "gox_initial",
                                                       "gox", "rate", "of", "eta_c_star")))
