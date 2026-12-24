"""Köprünün yedek yolu: plan nozul gövdesini çizemediğinde motorun tek cidarı.

3.1.0'dan beri (V310 G6/H6) katı ve hibritte nozul çizilen gövdeyi taşır; plan
kurulamazsa köprü 3.0.x'in yolunu sürer (gaz konturu, tek et, dik öteleme) ve
nedeni ``nozul_cidari.unresolved``da yazar. Eski yakınsama çapaları (D22–D31)
bu yolda ölçülmüştü; yol ürün kodunda durduğu için çapalar da durur."""
import contextlib


@contextlib.contextmanager
def tek_etli_yol():
    from hrma.fea import bridge
    asil = bridge.drawn_nozzle_wall
    bridge.drawn_nozzle_wall = lambda *a, **k: (None, 'housing_not_sized:test')
    try:
        yield
    finally:
        bridge.drawn_nozzle_wall = asil
