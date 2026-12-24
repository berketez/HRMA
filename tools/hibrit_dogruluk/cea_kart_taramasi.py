"""Rezaei Şekil 13'ün kuramsal c* eğrisi standart HTPB kartlarıyla çıkıyor mu?

RocketCEA (NASA CEA) ile 4 HTPB kartı × sıvı/gaz N₂O, Pc = 28,6 bar (test 26).
Kart entalpileri: R-45 (RocketCEA 'HTPB'); C4H6 (HRMA'nın birimi); kürlenmiş
HTPB/IPDI ve PEP R45 kartları kaynak doğrulanmadan duyarlılık için alındı.
"""

import json
import pathlib

import numpy as np

FUELS = {
    "R45": "C 7.3165 H 10.3360 O 0.1063 wt%=100.0\n h,cal=1200.0 t(k)=298.15",
    "C4H6": "C 4 H 6 wt%=100.0\n h,kj/mol=2.7 t(k)=298.15",
    "IPDI": "C 7.075 H 10.65 O 0.223 N 0.063 wt%=100.0\n h,kj/mol=-58.0 t(k)=298.15",
    "PEPR45": "C 10 H 15.4 O 0.07 wt%=100.0\n h,kj/mol=-51.9 t(k)=298.15",
}
OXIDIZERS = {"N2Osivi": 15500.0, "N2Ogaz": 19610.0}  # cal/mol


def main():
    from rocketcea.cea_obj import CEA_Obj, add_new_fuel, add_new_oxidizer
    data = json.loads((pathlib.Path(__file__).with_name("sekil_noktalari.json"))
                      .read_text(encoding="utf-8"))
    p = np.asarray(data["fig13"]["cea_c_star"])
    ofs = p[::5, 0]
    target = p[::5, 1]
    print(f"makale eğrisi: tepe O/F {p[p[:, 1].argmax(), 0]:.2f}, {p[:, 1].max():.0f} m/s")
    for ox, h in OXIDIZERS.items():
        add_new_oxidizer("H_" + ox, f" oxid {ox} N 2 O 1 wt%=100.0\n h,cal={h} t(k)=298.15")
        for fuel, card in FUELS.items():
            add_new_fuel("H_" + fuel, f" fuel {fuel} {card}")
            cea = CEA_Obj(oxName="H_" + ox, fuelName="H_" + fuel)
            c = np.array([cea.get_Cstar(Pc=28.6 * 14.5038, MR=float(o)) * 0.3048
                          for o in ofs])
            d = (c / target - 1.0) * 100.0
            print(f"{ox:8s} {fuel:7s} tepe O/F {ofs[c.argmax()]:.2f}  "
                  f"fark %{d.min():+.1f}…%{d.max():+.1f}")


if __name__ == "__main__":
    main()
