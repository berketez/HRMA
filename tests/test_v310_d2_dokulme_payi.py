"""T15 bulgusunun bugünkü hâli: 10 kN RP-1 motorunun cidarı açıkça söylenir.

24 Ara 2026'da bu motorda hüküm kurumlu cidardan (~600 K, "MET") veriliyor,
erimeye 5 K kalan temiz cidar yalnız "dökülürse" uyarısında duruyordu. 26 Ara
2026 (Z1): kurum direnci hiçbir sayıya girmez; hüküm temiz cidardandır ve bu
motorda sınır aşılır. Beklenti ölçümden gelir: 50 bar, O/F 2,3'te kurumlu
kalorimetrede ~35 MW/m² (NASA TP-2862 Şekil 8, 43 bar) ölçüldü; 5-6 MW/m² değil.
"""
import contextlib
import io

RP1 = dict(motor_name='E', fuel_type='rp1', oxidizer_type='lox', thrust=10000,
           chamber_pressure=50, mixture_ratio=2.3, nozzle_expansion_ratio=8,
           burn_time=10, max_burn_duration=60, feed_pressure=75,
           combustion_efficiency=97, contraction_ratio=4,
           characteristic_length=1.1, safety_factor=2.5,
           injector_type='impinging', engine_cycle='pressure_fed',
           cooling_type='regenerative', chamber_material='cucrzr')


def test_sinir_asimi_kritik_uyari_ve_hukum():
    with contextlib.redirect_stdout(io.StringIO()):
        from hrma.app import app
        r = app.test_client().post('/calculate_liquid', json=RP1)
    assert r.status_code == 200, r.get_json()
    y = r.get_json()
    sm = y['thermal_protection']['station_march']
    # Sıcak cidar (~1200 K) akıyı kalorimetreninkinin altına çeker.
    assert 20.0 < sm['peak_heat_flux_MW_m2'] < 45.0
    assert sm['peak_wall_temperature_K'] > sm['material_allowable_K']
    kritik = {w['code'] for w in y['input_warnings']
              if w['severity'] == 'critical'}
    assert kritik & {'warn.liquid.solved_wall_above_allowable',
                     'warn.liquid.solved_wall_above_melting'}
