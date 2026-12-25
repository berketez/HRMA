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
        'rings beyond them close the coolant space' if baslar and sonlar else
        'channels end inside the liner at the '
        + ('plate feed windows (L03 record)' if baslar else
           'coolant inlet windows (L08 record)')
        + '; the other channel ends are open, because the ring there is not '
        'drawn']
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
                    mount=None, head_joint_bar=None):
    """Bütün parçaların birleşik kaydı (``merge_part_results`` biçimi).

    ``mount``: araca bağlantı girdileri (``mount_request``); yalnız sıvı.

    ``head_joint_bar``: baş flanş birleşiminin boyutlanacağı basınç (gimballi
    motorda itki çerçevesinin momentiyle, ``carry_thrust_frame``).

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
    from hrma.export.assembly_details import grain_spacers
    from hrma.export.dome_rim import thicken_dome_rim
    from hrma.export.motor_assembly import build_plan
    plan = build_plan(motor_data, motor_type, injector=injector,
                      detail=detail)
    veri = dict(motor_data)
    if injector and not veri.get('injector'):
        veri['injector'] = injector
    istek = mount_request(mount)
    kayit = {p['id']: p for p in plan['parts']}
    if motor_type == 'liquid':
        veri = _head_takes_jacket_material(veri)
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
            if head_joint_bar is not None and 'L02' in kayit:
                # Birleşim basıncı kubbenin yük hâllerinden okunur; çerçevenin
                # eşdeğer basıncı ek bir yük hâlidir. Kubbe kaydı değişmez.
                k = copy.deepcopy(kayit['L02'])
                k.setdefault('safety', {}).setdefault('load_cases', {})[
                    'thrust_frame'] = {'pressure_bar': float(head_joint_bar)}
                baglam['parts'] = [k if p['id'] == 'L02' else p
                                   for p in baglam['parts']]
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
        if motor_type == 'liquid':
            r = _one_wall(r, plan)
        if motor_type == 'liquid' and 'L01' not in kayit:
            r = _without_plate(r, sonuc.get(part_injector_plate))
        sonuc[modul] = r
        for p in r['parts']:
            for d in p.get('supersedes') or ():
                kayit.pop(d, None)
            kayit[p['id']] = p
        return r

    # Isıl parçalar gövdenin cebini, gövde de arka birleşimin oturma konisini
    # belirler: flanştan ÖNCE. Kubbe de baş flanştan önce.
    def agiz():
        """Kubbe ağzı contanın dudağına göre kalınlaşır (``dome_rim``);
        kubbe flanşı bu kaydı görüp ağza oturur."""
        k = kayit.get('L02')
        gerek = part_seals.dome_rim_need(veri, k) if k else None
        if gerek is None:
            return
        yeni = thicken_dome_rim(k, **{
            'outer_radius_mm': gerek['outer_radius_mm'],
            'groove_depth_mm': gerek['groove_depth_mm'],
            'land_mm': gerek['land_mm']})
        kayit['L02'] = yeni
        sonuc[part_manifold]['parts'] = [
            yeni if p['id'] == 'L02' else p
            for p in sonuc[part_manifold]['parts']]

    for m in (part_injector_plate, part_cooling_jacket, part_manifold,
              part_throat_insert, part_insulation, part_ablative,
              part_nozzle_housing, part_flange_joint):
        kos(m)
        if m is part_manifold and motor_type == 'liquid':
            agiz()
    kubbe_id, flans_id, birlesim_adi = _KUBBE_FLANSI.get(
        motor_type, (None, None, None))
    if motor_type == 'liquid':
        giris_red = _open_dome_flange(sonuc[part_flange_joint], kayit)
    agiz_red = _groove_dome_flange(sonuc[part_flange_joint], kayit, kubbe_id,
                                   flans_id, birlesim_adi)
    if motor_type == 'liquid':
        kos(part_manifold)          # halka artık flanşın kutusunu görür
        agiz()
        if 'shell_design' in sonuc[part_ablative]['checks']:
            kos(part_ablative)      # yakıt geçitleri halkanın yerine uzanır
    for m in (part_retention, part_inlets, part_igniter, part_seals,
              part_mount):
        kos(m)
        if m is part_inlets and motor_type == 'liquid' and giris_red:
            sonuc[m] = _refuse_ox_inlets(sonuc[m], kayit, giris_red)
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
    if motor_type == 'liquid':
        out = _weld_plate_to_dome(out, veri)
    if motor_type == 'hybrid':
        out['not_modelled'] = list(out['not_modelled']) + _missing_pintle(
            veri, out['parts'])
    out['parts'] = list(out['parts']) + grain_spacers(out['parts'])
    if flans_id is not None:
        out = _weld_dome_flange(out, kubbe_id, flans_id, birlesim_adi,
                                agiz_red)
    out['parts'], ek = part_retention.hold_axially(
        out['parts'], motor_type, out['checks'])
    out['checks'].update(ek)
    out['sources'].update(part_retention.RETENTION_SOURCES)
    return out


#: Baş birleşimin itki çerçevesiyle yeniden boyutlanma turu üst sınırı.
#: Her tur en kötü emniyeti hedefine taşır; örneklerde iki tur yetti.
THRUST_FRAME_ITERATIONS = 5


def carry_thrust_frame(motor_data, plan, mount, injector=None):
    """Gimballi sıvı motorda baş flanş birleşimini itki çerçevesinin yüküyle
    denetler, tutmuyorsa yeniden boyutlar.

    Döner ``(plan, besleme)``; besleme ``size_extra_groups``e verilir. Denetim
    kaydı ``plan['checks']['thrust_frame_on_flange']`` ve kubbe flanşının
    ``load_check`` alanıdır. Gimbal çizilmiyorsa plan değişmez."""
    from hrma.analysis.thrust_frame_flange import (check_dome_flange,
                                                   joint_pressure_for)
    from hrma.export import assembly_feed
    besleme = assembly_feed.size_feed(plan, motor_data, mount)
    denetim = check_dome_flange(besleme['gimbal'], plan)
    if denetim is None:
        return plan, besleme
    taban, p = denetim.get('design_pressure_bar'), None
    for _tur in range(THRUST_FRAME_ITERATIONS):
        if denetim['ok'] is not False:
            break
        p = joint_pressure_for(denetim)
        yeni = size_full_motor(motor_data, 'liquid', injector=injector,
                               mount=mount, head_joint_bar=p)
        if not {'L12', 'L12-dome'} <= {q['id'] for q in yeni['parts']}:
            break               # bu yükü taşıyan birleşim kurulamıyor
        yeni['checks']['thrust_frame_allowance'] = {
            'base_pressure_bar': taban, 'sized_for_bar': p}
        b = assembly_feed.size_feed(yeni, motor_data, mount)
        d = check_dome_flange(b['gimbal'], yeni)
        if d is None:
            break
        plan, besleme, denetim = yeni, b, d
    plan = dict(plan, checks=dict(plan['checks'],
                                  thrust_frame_on_flange=denetim),
                parts=[dict(q, load_check=denetim)
                       if q['id'] == 'L12-dome' else q
                       for q in plan['parts']])
    return plan, besleme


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
    from hrma.export.assembly_solids import assembly_chambers
    odalar = assembly_chambers(motor_data)
    bir_oda = one_chamber_view(motor_data, odalar)
    plan = _free_pintle_centre(size_full_motor(
        bir_oda, motor_type, injector=injector, mount=mount))
    ek = None
    if odalar > 1:
        plan = dict(plan, not_modelled=list(plan['not_modelled'])
                    + _shared_by_chambers(odalar))
    elif extra_groups:
        from hrma.export import assembly_feed
        besleme = None
        if motor_type == 'liquid':
            plan, besleme = carry_thrust_frame(motor_data, plan, mount,
                                               injector)
        ek = assembly_feed.size_extra_groups(plan, motor_data, motor_type,
                                             mount=mount, feed=besleme)
        plan = assembly_feed.attach_to_plan(plan, ek)
    plan = draw_true_curves(plan)
    montaj = build_assembly(plan, motor_type=motor_type,
                            motor_data=motor_data, use_occ=use_occ,
                            step_path=step_path, drop_invalid=True, extra=ek)
    from hrma.export.solid_closure import hold_by_weld
    montaj['axial_hold'] = hold_by_weld(axial_hold_report(
        build_models(plan, drop_invalid=True), montaj['mates']), plan)
    montaj['axial_hold'] = _unwelded_dome(montaj['axial_hold'], plan)
    montaj['ok'] = bool(montaj['ok'] and montaj['axial_hold']['ok'])
    return plan, montaj


#: Bir odanın kubbesine giren kol sayısı (yerleşim varsayımı; kaynak
#: doğrulanmadı). Tek kol, hız sınırındaki çapıyla kubbeye sığmıyor.
BRANCHES_PER_CHAMBER = 2


def one_chamber_view(motor_data, chambers):
    """Çok odalı motorun BİR odasının girdisi: itki ve debi oda payıdır; hat,
    odaya giden iki kolun çapıdır (toplam hattaki hız korunur). Yanıtın
    oda kapsamlı alanları (boğaz, enjektör, ceket) zaten bir odanındır
    (``multi_chamber.engine_scope_fields``).

    Eskiden bir odanın kubbesine bütün motorun hattı takılmaya çalışılıyor,
    giriş sığmadığı için kubbe hiç çizilmiyordu."""
    if chambers <= 1:
        return motor_data
    out = copy.deepcopy(motor_data)
    kapsam = (motor_data.get('multi_chamber') or {}).get(
        'engine_scope_fields') or ()
    for ad in kapsam:
        if isinstance(out.get(ad), (int, float)) and \
                not isinstance(out[ad], bool):
            out[ad] = out[ad] / chambers
    for s in out.get('altitude_performance') or ():
        if isinstance(s, dict) and isinstance(s.get('thrust'), (int, float)):
            s['thrust'] /= chambers
    kayip = (out.get('feed_system') or {}).get('pressure_drops') or {}
    for ad in ('oxidizer_line', 'fuel_line'):
        hat = kayip.get(ad)
        if isinstance(hat, dict) and isinstance(
                hat.get('line_diameter_mm'), (int, float)):
            n = hat.get('n_parallel_lines') or 1
            hat['line_diameter_mm'] *= (
                n / (BRANCHES_PER_CHAMBER * chambers)) ** 0.5
            hat['n_parallel_lines'] = BRANCHES_PER_CHAMBER
    return out


def _shared_by_chambers(chambers):
    """Odaların ortak donanımı: adlı eksikler."""
    neden = (f'one of {chambers} identical chambers is drawn; the feed lines '
             'and pumps shared by the chambers have no layout yet')
    return [{'id': i, 'catalog_id': i, 'name': ad, 'group': g,
             'role': 'feed', 'class': 'pressure_boundary',
             'kind': 'not_modelled', 'reason_code': 'calc_not_available',
             'reason': neden, 'fields_looked_for': []}
            for i, ad, g in (('L20', 'feed_lines', '70_feed'),
                             ('TO00', 'ox_turbopump', '95_turbopump_ox'),
                             ('TF00', 'fuel_turbopump', '90_turbopump_fuel'))]


def draw_true_curves(plan):
    """CAD'e giden planda örneklenmiş yaylar gerçek kenara çevrilir. Hesap
    yolu (``size_full_motor``: kütle, uçuş) değişmez; fark kiriş okudur."""
    from hrma.export.assembly_details import groove_corner_radii
    from hrma.export.true_curves import with_true_curves
    return with_true_curves(groove_corner_radii(plan))


def _free_pintle_centre(plan):
    """Pintle motorunda plakanın ortası direğindir. Ateşleyici modülü yeri hep
    plakanın ortası seçer: aynı deliğe iki parça çizilirdi. Çizimden düşer ve
    nedeniyle eksik listesine geçer; motorun kütle hesabı (``size_full_motor``)
    onu saymayı sürdürür."""
    if not any(n['id'] == 'H03-post' for n in plan['not_modelled']):
        return plan
    p = next((q for q in plan['parts'] if q['id'] == 'H15'), None)
    if p is None:
        return plan
    return dict(plan, parts=[q for q in plan['parts'] if q is not p],
                not_modelled=list(plan['not_modelled']) + [{
                    **{k: p.get(k) for k in ('id', 'name', 'group', 'role',
                                             'class')},
                    'kind': 'not_modelled',
                    'reason_code': 'calc_not_available',
                    'reason': 'the centre of the faceplate belongs to the '
                              'pintle, and the igniter is only sized for that '
                              'position; its mass stays in the motor mass, '
                              'not in this assembly',
                    'fields_looked_for': []}])


def _missing_pintle(motor_data, parts):
    """Pintle direği tam motorda çizilmez; ortası delik plaka sessizce
    kalmasın diye nedeniyle eksik listesine yazılır."""
    from hrma.export.cad_visualization import pintle_type_claimed
    plaka = next((p for p in parts if p['id'] == 'H03'), None)
    if plaka is None or not pintle_type_claimed(motor_data):
        return []
    return [{**{k: plaka.get(k) for k in ('group', 'role', 'class')},
             'id': 'H03-post', 'catalog_id': 'H03', 'name': 'pintle_post',
             'kind': 'not_modelled', 'reason_code': 'calc_not_available',
             'reason': 'the pintle post stands in the annulus of the '
                       'faceplate and is held from the dome side; that '
                       'support is not sized. The main-parts STEP file '
                       'carries the post.',
             'fields_looked_for': []}]


def _head_takes_jacket_material(motor_data):
    """Baş tarafın (plaka, kubbe, flanşı, girişler) varsayılan malzemesi
    soğutma ceketinin dış kabuğununkidir (karar A5-2, 23 Ara 2026).

    Parça modülleri malzeme seçilmemişse oda malzemesini kalıtıyordu; örnek
    sıvıda bu gaz tarafı için seçilen CuCrZr bakırıydı. Kullanıcı enjektör
    malzemesi seçtiyse o geçerlidir. Ceketi olmayan motorda değişmez."""
    sa = motor_data.get('structural_analysis') or {}
    katman = next((k for k in (sa.get('chamber_structure') or {}).get(
        'wall_layers') or () if isinstance(k, dict)
        and k.get('role') == 'closeout'), None)
    key = (katman or {}).get('material_key')
    if not isinstance(key, str) or not key:
        return motor_data
    son = dict(sa.get('end_cap_analysis') or {}, material_key=key)
    return dict(motor_data, structural_analysis=dict(
        sa, end_cap_analysis=son))


def _refused(result, parcalar, pid, neden, alanlar):
    """``parcalar`` düşer; yerine tek adlı eksik (``pid``) yazılır."""
    p = parcalar[0]
    return dict(result, parts=[q for q in result['parts']
                               if q not in parcalar],
                not_modelled=list(result.get('not_modelled') or ()) + [{
                    'id': pid, 'catalog_id': pid.split('-')[0],
                    **{k: p[k] for k in ('name', 'group', 'role', 'class')},
                    'kind': 'not_modelled', 'reason_code': 'fit_failed',
                    'reason': neden, 'fields_looked_for': list(alanlar)}])


def _one_wall(result, plan):
    """Soğutma kanalları çizilemeyen rejeneratif motorda cidar tek katıdır.

    Plan o durumda oda ve nozulu cidarın BÜTÜN etiyle çizer (astar + kanal
    katmanı + ceket); ceket (L07) ayrıca çizilince aynı metal iki kez duruyor,
    flanşın ve kaynağın da içine giriyordu. Ceket adıyla reddedilir; halkalar
    (L03, L08) dış yüzü aynı olan cidara oturur, kanal pencereleri kanalı
    olmayan cidara açılmaz."""
    kanal = next((n for n in plan.get('not_modelled') or ()
                  if n['id'] == 'L06'), None)
    astar = next((p for p in plan['parts'] if p['id'] == 'L05'), None)
    if kanal is None or astar is None or \
            astar['geometry'].get('kind') == 'channel_array':
        return result
    ceket = [p for p in result.get('parts') or () if p['id'] == 'L07']
    if ceket:
        result = _refused(
            result, ceket, 'L07', 'the chamber and nozzle walls are drawn '
            'with their full thickness, jacket included; a separate jacket '
            'would double the metal (' + str(kanal.get('reason')) + ')',
            ['L06'])
    x_nozul = astar['bbox_mm']['x_mm'][1]
    parcalar = []
    for p in result.get('parts') or ():
        ara = p.get('interfaces')
        if p['id'] in ('L03', 'L08') and ara:
            cidar = 'L05' if p['bbox_mm']['x_mm'][0] < x_nozul else 'L10'
            p = dict(p, interfaces=[
                dict(f, **{'with': cidar}) if f.get('with') == 'L07' else f
                for f in ara if f.get('kind') != 'channel_windows'])
            if p.get('joins') == 'L07':
                p['joins'] = cidar
            p['declared'] = list(p.get('declared') or ()) + [
                'the feed windows into the cooling channels are not drawn, '
                'because the channels are not drawn']
        parcalar.append(p)
    return dict(result, parts=parcalar)


def _without_plate(result, plate):
    """Enjektör plakası çizilemeyen sıvı motorda yakıt halkası (L03) ve ona
    kaynaklanan yakıt girişi de çizilmez: halkanın delikleri plakaya açılır,
    halka tek başına bir işe yaramaz. Neden, plakanın kendi nedenidir."""
    halka = [p for p in result.get('parts') or () if p['id'] == 'L03']
    # Rejeneratifte yakıt girişi ceketin halkasındadır (L08): kalır.
    giris = [p for p in result.get('parts') or ()
             if p['id'].startswith('L04-fuel') and any(
                 f.get('with') == 'L03' for f in p.get('interfaces') or ())]
    if not halka and not giris:
        return result
    eksik = next((n for n in (plate or {}).get('not_modelled') or ()
                  if n['id'] == 'L01'), None)
    neden = 'the injector plate is not drawn' + (
        '' if eksik is None else f" ({eksik['reason']})")
    if halka:
        result = _refused(result, halka, 'L03', 'the fuel ring feeds the '
                          'injector plate and ' + neden, ['L01'])
    if giris:
        result = _refused(result, giris, 'L04-fuel', 'the fuel inlet is '
                          'welded to the fuel ring, which is not drawn: '
                          + neden, ['L03', 'L01'])
    return result


def _weld_plate_to_dome(out, motor_data):
    """Enjektör plakasının kenar kaynağı (``part_plate_joint``): kayıt,
    denetim ya da adlı eksik. Plaka çizilmediyse değişmez."""
    from hrma.analysis import part_plate_joint as pj
    parca = {p['id']: p for p in out['parts']}
    if 'L01' not in parca:
        return out
    if 'L02' in parca:
        kaynak, denetim, eksik = pj.size_edge_weld(
            parca['L01'], parca['L02'], motor_data.get('chamber_pressure'),
            (out['checks'].get('joints') or {}).get('head_end'))
    else:
        neden = next((n.get('reason') for n in out['not_modelled']
                      if n['id'] == 'L02'), None)
        kaynak, denetim, eksik = pj.without_dome(parca['L01'], neden)
    return dict(out, parts=list(out['parts']) + ([kaynak] if kaynak else []),
                not_modelled=list(out['not_modelled'])
                + ([eksik] if eksik else []),
                checks=dict(out['checks'], **denetim),
                sources=dict(out['sources'], **pj.SOURCES))


def _open_dome_flange(result, kayit):
    """Kubbe flanşının deliğini oksitleyici girişlerine göre açar
    (``dome_flange_fit``); sığmıyorsa nedeni döner."""
    from hrma.export.dome_flange_fit import widen_dome_flange
    eski = kayit.get('L12-dome')
    if eski is None or 'L02' not in kayit:
        return None
    birlesim = (result['checks'].get('joints') or {}).get('head_end') or {}
    sf = birlesim.get('structural_safety_factors') or {}
    yeni, neden = widen_dome_flange(
        eski, kayit['L02'], sf.get('mate_weld_throat'),
        birlesim.get('target_safety_factor'))
    if yeni is eski:
        return neden
    kayit['L12-dome'] = yeni
    result['parts'] = [yeni if p['id'] == 'L12-dome' else p
                       for p in result['parts']]
    if sf.get('mate_weld_throat'):          # kapasite ∝ ayak x çap
        ayak = [p['dims']['weld_leg_mm']['value'] for p in (yeni, eski)]
        sf['mate_weld_throat'] *= (
            yeni['bbox_mm']['r_mm'][0] / eski['bbox_mm']['r_mm'][0]
            * ayak[0] / ayak[1])
    return None


#: Kubbe flanşı: (kubbe, flanş, birleşim denetiminin adı).
_KUBBE_FLANSI = {'liquid': ('L02', 'L12-dome', 'head_end'),
                 'hybrid': ('H04', 'H04-flange', 'forward_closure')}


def _groove_dome_flange(result, kayit, kubbe_id, flans_id, ad):
    """Kubbe flanşının deliğine kaynak ağzı açar (``cut_weld_groove``);
    sığmıyorsa nedeni döner."""
    from hrma.export.dome_flange_fit import cut_weld_groove
    eski = kayit.get(flans_id)
    if eski is None or kubbe_id not in kayit:
        return None
    yeni, neden = cut_weld_groove(eski, kayit[kubbe_id])
    if yeni is eski:
        return neden
    kayit[flans_id] = yeni
    result['parts'] = [yeni if p['id'] == flans_id else p
                       for p in result['parts']]
    sf = ((result['checks'].get('joints') or {}).get(ad) or {}).get(
        'structural_safety_factors') or {}
    if sf.get('mate_weld_throat'):          # kapasite ∝ dikişin çapı
        sf['mate_weld_throat'] *= (yeni['bbox_mm']['r_mm'][0]
                                   / eski['bbox_mm']['r_mm'][0])
    return None


def _weld_dome_flange(out, kubbe_id, flans_id, ad, agiz_red):
    """Kubbe flanşının kordonunu ekler. Kurulamıyorsa adlı eksik yazar ve
    birleşimin hükmünü düşürür: kaynaksız flanş kubbeyi tutmaz."""
    from hrma.export.assembly_details import dome_flange_weld_or_reason
    var = {p['id']: p for p in out['parts']}
    if kubbe_id in var and flans_id not in var:
        return _missing_dome_flange(out, var[kubbe_id], flans_id)
    kordon, neden = dome_flange_weld_or_reason(out['parts'], kubbe_id,
                                               flans_id)
    if kordon:
        return dict(out, parts=list(out['parts']) + kordon)
    neden = agiz_red or neden
    if neden is None:
        return out
    fl = var[flans_id]
    birlesim = dict(out['checks'].get('joints') or {})
    birlesim[ad] = dict(birlesim.get(ad) or {}, ok=False, dome_weld={
        'ok': False, 'reason': neden})
    return dict(out, checks=dict(out['checks'], joints=birlesim),
                not_modelled=list(out['not_modelled']) + [{
                    **{k: fl.get(k) for k in ('group', 'role', 'class')},
                    'id': flans_id + '-weld', 'catalog_id': fl.get(
                        'catalog_id'), 'name': fl['name'] + '_weld',
                    'kind': 'not_modelled', 'reason_code': 'fit_failed',
                    'reason': neden, 'fields_looked_for': [flans_id]}])


def _missing_dome_flange(out, kubbe, flans_id):
    """Kubbesi çizilip flanşı boyutlanamayan motor: flanşın kendi satırı.
    Neden, baş birleşimin nedenidir."""
    if any(n['id'] == flans_id for n in out['not_modelled']):
        return out
    es = next((n for n in out['not_modelled']
               if n['id'] in ('L12', 'H01-fwd')), None)
    return dict(out, not_modelled=list(out['not_modelled']) + [{
        **{k: kubbe.get(k) for k in ('group', 'role', 'class')},
        'id': flans_id, 'catalog_id': kubbe.get('catalog_id'),
        'name': 'dome_flange', 'kind': 'not_modelled',
        'reason_code': 'fit_failed',
        'reason': 'the bolted joint that holds the dome could not be sized'
                  + ('' if es is None else f" ({es['reason']})"),
        'fields_looked_for': [es['id'] if es else flans_id]}])


def _unwelded_dome(hold, plan):
    """Kordonu kurulamayan kubbe öne (-x) tutulmuyordur: flanşın konik deliği
    ona değer ama dikiş olmadan yük aktarmaz."""
    acik = [[k, '-x'] for k, f, _ad in _KUBBE_FLANSI.values()
            if any(n['id'] == f + '-weld' for n in plan['not_modelled'])
            and [k, '-x'] not in hold['unheld']]
    return hold if not acik else dict(
        hold, ok=False, unheld=list(hold['unheld']) + acik)


def _refuse_ox_inlets(result, kayit, neden):
    """Flanş kordonuna sığmayan oksitleyici girişleri adlı eksiğe döner."""
    cikan = [p for p in result['parts'] if p['id'].startswith('L04-ox')]
    if not cikan:
        return result
    for p in cikan:
        kayit.pop(p['id'], None)
    return _refused(result, cikan, 'L04-ox', 'oxidizer inlets: ' + neden, [
        'feed_system.pressure_drops.oxidizer_line.n_parallel_lines'])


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
        if c and ana is None and p['id'].startswith('L15-'):
            # Oluğun açılacağı parça çizilmedi (ör. flanşı boyutlanamayan
            # kubbeli motorda düz kapak): conta boşta, kubbenin içinde kalır.
            eksik.append({
                **{k: p[k] for k in ('id', 'name', 'group', 'role',
                                     'class')},
                'kind': 'not_modelled', 'reason_code': 'fit_failed',
                'reason': f"the seal groove belongs in part {c.get('parent')}"
                          ', which is not drawn in this motor',
                'missing_inputs': [], 'fields_looked_for': [
                    str(c.get('parent'))]})
            continue
        if not c or not prof or p['id'] != 'L15-2':
            parcalar.append(p)
            continue
        r = [q[1] for q in c['profile_rz_mm']]
        x = max(q[0] for q in c['profile_rz_mm'])
        yuz = [q[1] for q in prof if abs(q[0] - x) <= 1e-6]
        # Conta modülünün kendi istediği en küçük dış yarıçap (oluk + dış
        # kenar payı): sağlanmazsa oluğun dışında ince bir dudak kalır.
        gerek = ((result.get('checks') or {}).get(p['id']) or {}).get(
            'flange_outer_radius_min_mm')
        if yuz and min(yuz) - 1e-9 <= min(r) and max(r) <= max(yuz) + 1e-9 \
                and (gerek is None or max(yuz) >= gerek - 1e-9):
            parcalar.append(p)
            continue
        eksik.append({
            **{k: p[k] for k in ('id', 'name', 'group', 'role', 'class')},
            'kind': 'not_modelled', 'reason_code': 'fit_failed',
            'reason': f"the groove (r = {min(r):.2f} to {max(r):.2f} mm) does "
                      f"not fit the face of part {ana['id']} (r = "
                      f"{min(yuz, default=0.0):.2f} to "
                      f"{max(yuz, default=0.0):.2f} mm); a thicker dome rim "
                      'or a smaller seal section is needed'
                      + ('' if gerek is None else
                         f'; the seal needs an outer radius of at least '
                         f'{gerek:.2f} mm for its outer land'),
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

__all__ = ['build_full_assembly', 'carry_thrust_frame',
           'close_channel_ends', 'mount_request',
           'size_full_motor']
