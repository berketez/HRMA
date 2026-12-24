"""Uç aileleri: her görünüm işlevi TAM BİR aileye aittir (veri dosyası).

Kaynak: APP-BÖLME-PLAN §4 (19 Kas 2026). Haritada olmayan bir görünüm işlevi
betiği durdurur (fail-closed) ve betik en yakın aileyi önerir; ya buraya
yazılır ya da komut satırında ``--ata islev=aile`` verilir.
"""
from __future__ import annotations

AILELER = {
    'sayfalar': dict(
        aciklama=('HTML sayfaları ve statik yardımcı GET uçları'),
        islevler=(
            'index', 'eski_acilis', 'hybrid', 'solid', 'liquid', 'formulas',
            'launch_site_page', 'test', 'test_simple', 'favicon',
        ),
    ),
    'uygulama': dict(
        aciklama=('güncelleme, sürüm notu, kullanıcı kılavuzu'),
        islevler=(
            'update_check', 'update_download', 'update_status',
            'update_install', 'update_open_download', 'changelog',
            'user_guide_open', 'user_guide_status',
        ),
    ),
    'motor_hesap': dict(
        aciklama=('motor hesapları (/calculate*), hızlı geometri, geçici '
                  'rejim, parametrik tarama, O/F eniyileme, yanma hızı, '
                  'regresyon'),
        islevler=(
            'calculate', 'calculate_solid', 'calculate_liquid',
            'quick_geometry', 'api_burn_rate_resolve', 'transient_analysis',
            'parametric_analysis', 'find_optimum_of_ratio',
            'regression_analysis', 'n2o_tank_check',
        ),
    ),
    'itki_veri': dict(
        aciklama=('itki/kimya/malzeme katalogları ve özellik sorguları'),
        islevler=(
            'get_chemical_database', 'get_chemical_species',
            'get_fuel_properties', 'get_propellant_properties',
            'get_live_oxidizer_properties', 'validate_fuel_composition',
            'check_database_status', 'get_materials_catalog',
            'get_propellants_catalog',
        ),
    ),
    'akis_analiz': dict(
        aciklama=('akış, CFD, yanma kararlılığı, rejeneratif soğutma, ısıl '
                  'koruma, enjektör, duvar profili, kinetik, '
                  'ileri/karşılaştırmalı analiz'),
        islevler=(
            'flow_analysis', 'perform_cfd_analysis', 'api_cfd_nozzle',
            'combustion_stability_analysis', 'regen_cooling_analysis',
            'thermal_protection_analysis', 'injector_design_api',
            'analyze_wall_profile', 'kinetic_efficiency_analysis',
            'perform_kinetic_analysis',
            'perform_complete_professional_analysis', 'advanced_analysis',
            'advanced_performance_analysis', 'comparative_analysis',
            'liner_life_analysis',
        ),
    ),
    'yapisal_analiz': dict(
        aciklama=('FEA (2B/düzlemsel), güvenlik analizleri, basınçlı kap, '
                  'cıvatalı bağlantı, gimbal bağlantısı'),
        islevler=(
            'api_fea_structural', 'api_fea_thermal', 'api_fea_planar_grain',
            'analyze_safety', 'analyze_structural_safety',
            'analyze_thermal_safety', 'pressure_vessel_analysis',
            'bolted_joint_analysis', 'gimbal_mount_analysis',
        ),
    ),
    'tank_besleme': dict(
        aciklama=('tank çalkantısı, basınçlandırıcı boyutlandırma, su darbesi'),
        islevler=(
            'slosh_analysis_api', 'slosh_analysis_export',
            'slosh_tank_geometry_upload', 'pressurant_sizing_api',
            'water_hammer_api',
        ),
    ),
    'belirsizlik': dict(
        aciklama=('belirsizlik (UQ) işleri, katı Monte Carlo, korelasyon '
                  'raporu, doğrulama CSV yükleme, iş durumu'),
        islevler=(
            'uncertainty_analysis', 'uncertainty_job_status',
            'uncertainty_job_cancel', 'solid_monte_carlo',
            'correlation_report', 'validation_upload_csv', 'get_job_status',
        ),
    ),
    'ucus': dict(
        aciklama=('motorun araç içindeki performansı: 6-DOF, yörünge, araç '
                  'tanımı, irtifa→basınç'),
        islevler=(
            'six_dof_analysis', 'trajectory_analysis', 'flight_vehicle',
            'altitude_to_pressure',
        ),
    ),
    'firlatma_sahasi': dict(
        aciklama=('Fırlatma Sahası: konum çözümü, harita karoları, harita '
                  'paketleri'),
        islevler=(
            'launch_site_resolve', 'tile_proxy', 'tile_cache_status',
            'tile_cache_clear', 'map_packs_list', 'map_packs_download',
            'map_packs_progress', 'map_packs_cancel', 'map_packs_delete',
            'map_packs_labels',
        ),
    ),
    'disa_aktarim': dict(
        aciklama=('CAD/STEP/STL/DXF/PDF/XLSX/ENG/OpenRocket dışa aktarımı, 3B'
                  ' üretim, tam tasarım paketi'),
        islevler=(
            'export_cad_files', 'export_chart_as_pdf', 'export_complete_zip',
            'export_drawings_pdf', 'export_dxf', 'export_eng_file',
            'export_openrocket_files', 'export_pdf_report',
            'export_simulation_file', 'export_step_files', 'export_stl',
            'export_stl_zip', 'export_xlsx',
            'generate_3d', 'generate_complete_design_package',
            'download_stl_file', 'export_liquid_cad',
            'export_solid_motor_cad', 'export_tank_cad',
        ),
    ),
}
