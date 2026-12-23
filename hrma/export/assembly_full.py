"""Motorun BÜTÜN parçaları: plan + hesap modülleri -> takılabilir tek montaj.

V308 TAM-MOTOR (22 Ara 2026). Kanıt: ``docs/scofield/raw/OH/V308/tam-motor/``.

NE YAPAR
--------
``size_full_motor`` on üç hesap modülünü (``hrma.analysis.part_*``) doğru
sırayla çağırır; her modül kendinden öncekilerin kayıtlarını ``context``
olarak görür. Sonuç ``assembly_model.build_assembly``ın girdisidir.

KURALLAR
--------
* Burada ÖLÇÜ YOKTUR. Parçaların uyuşması için gereken her sayı bir hesap
  modülünün kaydından okunur; bu modül yalnız sıra, kimin kimi gördüğü ve
  kayıtlar arası taşımadır.
* Baş taraf: sıvı ve hibritte kubbe (L02 / H04) + kubbe flanşı; düz kapak
  (L16 / H02) düşer. Katıda düz kapak + segman kalır.
* Kanallı astarda (L05) kanalların uçları kapalıdır: baştaki uç plakaya açılan
  pencerede (L03 kaydı), arkadaki uç soğutucu girişinin penceresinde (L08)
  biter. Plan konum yayımlamadığı için onları boydan boya açık çizer.
"""

import copy

from hrma.export.assembly_model import merge_part_results


def _trim_chain(segments, x0, x1):
    """Kenar zincirinin ``[x0, x1]`` parçası (artan x). Kesilen B-spline'ın
    uç noktası aynı eğriden okunur."""
    from hrma.export.assembly_model import _spline_points
    out = []
    for s in segments:
        p = [list(map(float, q)) for q in s['points']]
        a, b = max(x0, p[0][0]), min(x1, p[-1][0])
        if b <= a:
            continue
        egri = _spline_points(dict(s, points=[tuple(q) for q in p])) \
            if s['type'] == 'bspline_interp' else p

        def r_at(x):
            for (xa, ra), (xb, rb) in zip(egri, egri[1:]):
                if xa <= x <= xb:
                    return ra + (rb - ra) * (x - xa) / (xb - xa)
            return egri[-1][1]
        ic = [q for q in p if a + 1e-9 < q[0] < b - 1e-9]
        yeni = dict(s, points=[[a, p[0][1] if a == p[0][0] else r_at(a)]]
                    + ic + [[b, p[-1][1] if b == p[-1][0] else r_at(b)]])
        if a > p[0][0]:
            yeni.pop('start_tangent', None)
        if b < p[-1][0]:
            yeni.pop('end_tangent', None)
        out.append(yeni)
    return out


def close_channel_ends(liner, ring_records):
    """Kanalları iki uçta pencerelerde bitiren astar kaydı.

    ``ring_records``: L03 (plaka penceresi) ve L08 (giriş penceresi). İkisi de
    yoksa kayıt değişmez: uç konumu tahmin edilmez."""
    baslar, sonlar = [], []
    for rec in ring_records:
        for f in (rec or {}).get('interfaces') or ():
            if f.get('kind') != 'channel_windows':
                continue
            xs = f['x_mm'] if isinstance(f['x_mm'], (list, tuple)) \
                else [f['x_mm']]
            yari = f['length_mm'] / 2.0
            if rec['id'] == 'L03' and 'L05' in f['in_parts']:
                baslar.append(min(xs) - yari)
            elif rec['id'] == 'L08':
                sonlar.append(max(xs) + yari)
    if not baslar and not sonlar:
        return liner
    yeni = copy.deepcopy(liner)
    k = yeni['geometry']['channels']
    x0 = max([k['x_start_mm']] + baslar)
    x1 = min([k['x_end_mm']] + sonlar)
    k['floor_segments'] = _trim_chain(k['floor_segments'], x0, x1)
    # Gaz yüzü ile taban aynı sayıda kenardır (katı kurucusunun sözleşmesi).
    k['x_start_mm'], k['x_end_mm'] = x0, x1
    from hrma.export.motor_assembly import part_volume_mm3
    yeni['volume_mm3'] = part_volume_mm3(yeni)
    yeni['declared'] = [
        d for d in yeni['declared'] if 'channel ends are open' not in d] + [
        'channels end inside the liner: at the plate feed windows (L03 '
        'record) and at the coolant inlet windows (L08 record); the land '
        'rings beyond them close the coolant space']
    return yeni


#: Bağlantı isteğinin kabul edilen alanları (sayfadaki adlarıyla).
MOUNT_FIELDS = ('engine_mount', 'gimbal_range', 'mount_design_case',
                'bolt_property_class')


def mount_request(mount=None):
    """Bağlantı flanşı (L13) isteği: formdaki girdiler, yanıtta YOKTUR.

    ``mount``: ``{'engine_mount': ..., 'gimbal_range': ±derece, ...}``. Açı
    verilmezse motor SABİT bağlanır (gimbalsız flanş, yanal yük 0); açı
    uydurulmaz. Açı verilip tip verilmezse iki eksenli gimbal."""
    from hrma.export.assembly_feed import FEED_INPUTS
    m = {k: v for k, v in (mount or {}).items() if v is not None}
    bilinmeyen = sorted(set(m) - set(MOUNT_FIELDS) - set(FEED_INPUTS))
    if bilinmeyen:
        raise ValueError(f'mount carries unknown fields {bilinmeyen}; '
                         f'accepted: {list(MOUNT_FIELDS + FEED_INPUTS)}')
    # Hat ve eyleyici girdilerini ek gruplar okur; flanş hesabı görmez.
    m = {k: v for k, v in m.items() if k in MOUNT_FIELDS}
    if m.get('gimbal_range') is None and \
            m.get('mount_design_case') is None:
        # Gimbal seçilip açısı verilmediyse eksik girdi adıyla kalır.
        m.setdefault('engine_mount', 'fixed_mount')
    else:
        m.setdefault('engine_mount', 'gimbal_2axis')
    return m


def size_full_motor(motor_data, motor_type, injector=None, detail='full',
                    mount=None):
    """Bütün parçaların birleşik kaydı (``merge_part_results`` biçimi).

    ``mount``: araca bağlantı girdileri (``mount_request``); yalnız sıvı.

    ``motor_data``: çözücü yanıtı (hibritte ``motor`` bloğu, ``injector``
    ayrı). Modüllerin sırası: plaka → ceket → kubbe → boğaz eki → yalıtım →
    ablatif → lüle gövdesi → flanş → (sıvıda yakıt halkası ikinci geçiş) →
    sabitleme → girişler → ateşleyici → conta → montaj flanşı."""
    from hrma.analysis import (part_ablative, part_cooling_jacket,
                               part_flange_joint, part_igniter, part_inlets,
                               part_injector_plate, part_insulation,
                               part_manifold, part_mount,
                               part_nozzle_housing, part_retention,
                               part_seals, part_throat_insert)
    from hrma.export.motor_assembly import build_plan
    plan = build_plan(motor_data, motor_type, injector=injector,
                      detail=detail)
    veri = dict(motor_data)
    if injector and not veri.get('injector'):
        veri['injector'] = injector
    istek = mount_request(mount)
    kayit = {p['id']: p for p in plan['parts']}
    if motor_type == 'liquid':
        # Plaka deseninin tek yolu ``part_injector_plate``dir: planın düz
        # delikli deseni bağlam olarak verilirse onun verimi hesaplanırdı.
        kayit.pop('L01', None)
    sonuc = {}
    # Karar K5: bombeli ön kapak kasaya kaynaklıdır (``solid_closure``).
    from hrma.export import solid_closure as sc
    kubbe = kayit['S02'] if sc.is_dished(kayit.get('S02')) else None

    def kos(modul):
        eski = {p['id'] for p in (sonuc.get(modul) or {}).get('parts') or ()}
        denetim = {}
        for r in sonuc.values():
            denetim.update(r.get('checks') or {})
        baglam = {'parts': [p for i, p in kayit.items()
                            if i not in eski or i in _KUBBE],
                  'checks': denetim}
        if modul is part_mount:
            baglam.update(istek)
        if modul is part_flange_joint:
            # Kaldıraç katsayısı geometriden; sabit 0,3'ten küçükse 0,3 geçer.
            baglam['flange_prying'] = 'ring_compatibility'
        if modul is part_flange_joint and 'shell_design' in denetim:
            # Ablatif kabuğun iki yarısı astarın çevresinde kaynaklanır.
            baglam['chamber_nozzle_joint'] = 'integral'
        govde = veri
        if modul is part_seals and 'shell_design' in denetim:
            # Conta modülünün ablatif kuralı baş contasını astarın dışına
            # koyar; burada plakanın çevresi metal bileziktir, conta kubbe
            # flanşının kuralına uyar. (Kalıcı düzeltme: yama_part_seals.)
            # Contanın sıcaklığı yine astar arkası kuralındandır: soğutucu
            # çıkış sıcaklığı bu motorda yoktur.
            govde = {k: v for k, v in veri.items() if k != 'cooling_type'}
            govde['cooling_system'] = {
                k: v for k, v in (veri.get('cooling_system') or {}).items()
                if k != 'coolant_exit_temperature'}
        if kubbe is not None:
            ad = modul.__name__.rsplit('.', 1)[-1]
            r = (sc.welded_retention(govde, motor_type, kubbe)
                 if modul is part_retention else sc.dished_result(
                     ad, modul.size_parts(govde, motor_type, sc.dished_context(
                         ad, baglam, kubbe)), kubbe))
        else:
            r = modul.size_parts(govde, motor_type, baglam)
        if modul is part_seals:
            r = _seals_that_fit(r, kayit)
        sonuc[modul] = r
        for p in r['parts']:
            for d in p.get('supersedes') or ():
                kayit.pop(d, None)
            kayit[p['id']] = p
        return r

    # Isıl parçalar gövdenin cebini, gövde de arka birleşimin oturma konisini
    # belirler: flanştan ÖNCE. Kubbe de baş flanştan önce.
    for m in (part_injector_plate, part_cooling_jacket, part_manifold,
              part_throat_insert, part_insulation, part_ablative,
              part_nozzle_housing, part_flange_joint):
        kos(m)
    if motor_type == 'liquid':
        kos(part_manifold)          # halka artık flanşın kutusunu görür
        if 'shell_design' in sonuc[part_ablative]['checks']:
            kos(part_ablative)      # yakıt geçitleri halkanın yerine uzanır
    for m in (part_retention, part_inlets, part_igniter, part_seals,
              part_mount):
        kos(m)
    if (kayit.get('L05') or {}).get('geometry', {}).get('kind') \
            == 'channel_array':
        astar = close_channel_ends(kayit['L05'],
                                   (kayit.get('L03'), kayit.get('L08')))
        plan = dict(plan, parts=[astar if p['id'] == 'L05' else p
                                 for p in plan['parts']])
    for m, r in sonuc.items():
        if m is part_manifold and _has_rim_gallery(kayit.get('L01')):
            sonuc[m] = _feed_rim_gallery(r, (
                sonuc[part_ablative]['checks'].get('shell_design') or {})
                .get('fuel_passages'))
    plaka = sonuc[part_injector_plate]
    galeri = plaka['checks'].get('L01_fuel_gallery')
    if galeri and any(p['id'] == 'L01' for p in plaka['parts']):
        sonuc[part_manifold] = _named_missing_gallery(
            sonuc[part_manifold], galeri)
    out = merge_part_results(plan, *sonuc.values())
    out['schema'] = plan.get('schema')
    out['parts'], ek = part_retention.hold_axially(
        out['parts'], motor_type, out['checks'])
    out['checks'].update(ek)
    out['sources'].update(part_retention.RETENTION_SOURCES)
    return out


def build_full_assembly(motor_data, motor_type, injector=None, mount=None,
                        use_occ=False, step_path=None, extra_groups=False):
    """Tam motor: boyutlama + montaj + eksenel tutma bekçisi.

    ``extra_groups``: besleme hatları, gimbal ve turbopompa da girsin mi
    (``assembly_feed``; grup numarası 70 ve üstü). Kapalıyken STEP ağacı ve
    parça listesi yalnız motordur. Girdileri ``mount``tadır; girdisi olmayan
    parça çizilmez, nedeniyle parça listesine yazılır.

    Döner ``(plan, montaj)``. ``montaj['axial_hold']``: her parçanın ileri ve
    geri yönde neyle tutulduğu; tutulmayan parça varsa ``montaj['ok']``
    False olur."""
    from hrma.analysis.part_retention import axial_hold_report
    from hrma.export.assembly_model import build_assembly, build_models
    plan = size_full_motor(motor_data, motor_type, injector=injector,
                           mount=mount)
    ek = None
    if extra_groups:
        from hrma.export import assembly_feed
        ek = assembly_feed.size_extra_groups(plan, motor_data, motor_type,
                                             mount=mount)
        plan = assembly_feed.attach_to_plan(plan, ek)
    montaj = build_assembly(plan, motor_type=motor_type,
                            motor_data=motor_data, use_occ=use_occ,
                            step_path=step_path, drop_invalid=True, extra=ek)
    from hrma.export.solid_closure import hold_by_weld
    montaj['axial_hold'] = hold_by_weld(axial_hold_report(
        build_models(plan, drop_invalid=True), montaj['mates']), plan)
    montaj['ok'] = bool(montaj['ok'] and montaj['axial_hold']['ok'])
    return plan, montaj


def _seals_that_fit(result, kayit):
    """Oluğu ebeveyninin yüzüne sığmayan yüz contası adlı eksiğe döner.

    Conta modülü kubbe contasını cidar kalınlığını sormadan seçer (metal
    halkanın kesiti çapa göre tablodandır); ince kubbede oluk komşu flanşa
    taşar. (Kalıcı düzeltme: yama_part_seals.)"""
    parcalar, eksik = [], list(result.get('not_modelled') or ())
    for p in result.get('parts') or ():
        c = next((q for q in p.get('cuts') or ()
                  if q.get('type') == 'face'), None)
        ana = kayit.get((c or {}).get('parent'))
        prof = ((ana or {}).get('geometry') or {}).get('profile_rz_mm')
        if not c or not prof or p['id'] != 'L15-2':
            parcalar.append(p)
            continue
        r = [q[1] for q in c['profile_rz_mm']]
        x = max(q[0] for q in c['profile_rz_mm'])
        yuz = [q[1] for q in prof if abs(q[0] - x) <= 1e-6]
        if yuz and min(yuz) - 1e-9 <= min(r) and max(r) <= max(yuz) + 1e-9:
            parcalar.append(p)
            continue
        eksik.append({
            **{k: p[k] for k in ('id', 'name', 'group', 'role', 'class')},
            'kind': 'not_modelled', 'reason_code': 'fit_failed',
            'reason': f"the groove (r = {min(r):.2f} to {max(r):.2f} mm) does "
                      f"not fit the face of part {ana['id']} (r = "
                      f"{min(yuz, default=0.0):.2f} to "
                      f"{max(yuz, default=0.0):.2f} mm); a thicker dome rim "
                      'or a smaller seal section is needed',
            'missing_inputs': ['dome rim width for the seal groove'],
            'fields_looked_for': []})
    return dict(result, parts=parcalar, not_modelled=eksik)


def _has_rim_gallery(plaka):
    return 'gallery_layer_mm' in ((plaka or {}).get('dims') or {})


def _feed_rim_gallery(result, passages=None):
    """Plakanın çevre galerisi varken L03'ün plakaya açtığı pencere düşer.

    Kanal uçlarındaki pencereler (astarda) doğrudan galeriye açılır; plakaya
    ayrıca pencere kesmek orifis havşasıyla üst üste biner (T9) ve yalnız dış
    yakıt dairesine ulaşırdı. Galerinin adlı eksiği de kapanır.

    ``passages``: ablatif kabuğun ön bileziğindeki eksenel yakıt geçitleri;
    halkanın delikleri kamaraya değil onlara açılır (dip = geçit ekseni)."""
    parcalar = []
    for p in result.get('parts') or ():
        if p['id'] == 'L03':
            ara = []
            for f in p.get('interfaces') or ():
                hedef = [i for i in f.get('in_parts') or () if i != 'L01']
                if f.get('in_parts') and not hedef:
                    continue
                if hedef and f['kind'] == 'radial_bores' and \
                        (passages or {}).get('ring_radius_mm'):
                    f = dict(f, r_to_mm=passages['ring_radius_mm'])
                ara.append(dict(f, in_parts=hedef) if hedef else f)
            p = dict(p, interfaces=ara)
        parcalar.append(p)
    return dict(result, parts=parcalar, not_modelled=[
        n for n in result.get('not_modelled') or ()
        if n['id'] != 'L01-fuel-gallery'])


def _named_missing_gallery(result, check):
    """Galerisi kurulamayan plaka: ölçülen neden, adlı eksik parça olarak."""
    from hrma.export.motor_assembly import PART_CATALOG
    _i, ad, grup, rol, sinif = next(
        q for q in PART_CATALOG['liquid'] if q[0] == 'L01')
    eksik = [n for n in result.get('not_modelled') or ()
             if n['id'] != 'L01-fuel-gallery']
    eksik.append({
        'id': 'L01-fuel-gallery', 'catalog_id': 'L01', 'name': ad,
        'group': grup, 'role': rol, 'class': sinif, 'kind': 'not_modelled',
        'reason_code': check['reason_code'],
        'reason': 'fuel galleries inside the injector plate: '
                  + check['reason'],
        'fields_looked_for': list(check['fields'])})
    return dict(result, not_modelled=eksik)


#: İkinci geçişte de kendi kaydını görmesi gereken parçalar (kubbe flanşı
#: kubbenin üstüne boyutlanır).
_KUBBE = ('L02', 'H04')

__all__ = ['build_full_assembly', 'close_channel_ends', 'mount_request',
           'size_full_motor']
