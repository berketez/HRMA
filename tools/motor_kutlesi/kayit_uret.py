"""engine_mass_records.json üretici: birincil birimler (lb, psia, lbf) kaynaktaki gibi, SI türetilir."""
import json
LB=0.45359237; LBF=4.4482216152605; PSI=6894.757293168361
SU='Sutton & Biblarz, Rocket Propulsion Elements, 9th ed. (2017), '
T13=SU+'Table 1-3, p. 18'; T112=SU+'Table 11-2, p. 404'; T113=SU+'Table 11-3, pp. 408-409'; T81=SU+'Table 8-1, p. 274'
PU='Purdue University AAE propulsion database (web page, manufacturer data reproduced), page '
REC='hrma/data/validation_records/liquid/'
E=[]
def e(id,fam,cyc,fuel,ox,F,pc,eps,mr,m,src,amb='vacuum',conf='high',**k):
    d=dict(id=id,family=fam,cycle=cyc,fuel=fuel,oxidizer=ox,design_ambient=amb,thrust_n=round(F,1),chamber_pressure_pa=round(pc,1),
           expansion_ratio=eps,mixture_ratio=mr,dry_mass_kg=round(m,3),source=src,confidence=conf); d.update(k); E.append(d)
SC='staged_combustion'; GG='gas_generator'; EX='expander'
e('RS-25','SSME',SC,'lh2','lox',512300*LBF,2994*PSI,69,6.03,7774*LB,REC+'liq-rs25-109pct-spec.json')
e('RS-68A','RS-68',GG,'lh2','lox',797000*LBF,1557*PSI,21.5,5.97,14770*LB,T13)
e('LE-5A','LE-5',EX,'lh2','lox',121.5e3,37.2e5,130,5.0,255,T112,note='expander bleed; the closed expander key is the nearest HRMA 3.0.7 cycle')
e('LE-5B-2','LE-5',EX,'lh2','lox',137.2e3,3.58e6,110,5.0,298,REC+'liq-le5b2-h2a-spec.json',note='expander bleed; the closed expander key is the nearest HRMA 3.0.7 cycle')
e('LE-7','LE-7',SC,'lh2','lox',1080e3,122e5,52,6.0,1720,T112)
e('LE-7A','LE-7',SC,'lh2','lox',1098e3,12.3e6,47,5.9,1800,REC+'liq-le7a-h2a-spec.json')
e('LE-9','LE-9',EX,'lh2','lox',1471e3,10.0e6,37,5.9,2400,REC+'liq-le9-h3-spec.json',note='expander bleed; the closed expander key is the nearest HRMA 3.0.7 cycle')
e('Vulcain','Vulcain',GG,'lh2','lox',1120e3,112e5,45,5.35,1585,T112)
e('HM-7','HM-7',GG,'lh2','lox',62.7e3,36.2e5,45,5.1,155,T112)
e('RL10A-3','RL10',EX,'lh2','lox',73.4e3,32.75e5,61,5.0,132,T112)
e('RL10A-4-2','RL10',EX,'lh2','lox',99.19e3,610*PSI,84.1,5.5,168,T13,conf='medium',note='Table 1-3 row is shifted in print; Pc 610 psia, eps 84.1 and 168 kg read as the RL10A-4-2 entries; mixture ratio 5.5 is the mid of the printed 4.9-5.8 band rounded to the Purdue RL10A-4 value')
e('RL10B-2','RL10',EX,'lh2','lox',110e3,43.6e5,285,5.88,275,T112+'; area ratio 285 from Table 1-3, p. 18 and Table 8-1, p. 274 (Table 11-2 prints 385)')
e('CE-20','CE-20',GG,'lh2','lox',200e3,60e5,100,5.05,588,REC+'liq-ce20-lvm3-spec.json',conf='medium')
e('J-2','J-2',GG,'lh2','lox',230000*LBF,763*PSI,27.5,5.5,3480*LB,REC+'liq-j2-sa503-1968-mr55-spec.json')
e('F-1','F-1',GG,'rp1','lox',1500000*LBF,965*PSI,16,2.27,18616*LB,'dry mass: '+PU+'f1; other inputs: '+REC+'liq-f1-sa503-1968-spec.json',amb='sea_level',conf='medium')
e('H-1','H-1',GG,'rp1','lox',205000*LBF,700*PSI,8,2.23,2009*LB,PU+'h1',amb='sea_level',conf='medium')
e('RS-27A','H-1',GG,'rp1','lox',200000*LBF,700*PSI,12,2.245,2528*LB,PU+'rs27a',amb='sea_level',conf='medium',note='H-1 derivative (same turbopump family)')
e('MA-5A sustainer','MA-5',GG,'rp1','lox',60500*LBF,736*PSI,25,2.27,1035*LB,PU+'ma5a',amb='sea_level',conf='medium',note='the page prints 60 500 lb under vacuum with 220 s, a sea-level specific impulse; read as sea-level thrust')
e('NK-33','NK-33',SC,'rp1','lox',339000*LBF,2109*PSI,27.7,2.59,2725*LB,'mass and thrust: '+PU+'aj26nk33a; other inputs: '+REC+'liq-nk33-n1-spec.json',conf='medium',preburner='ox_rich')
e('RD-120','RD-120',SC,'rp1','lox',85000*9.80665,166*98066.5,106.7,2.6,1125,T113,preburner='ox_rich',throat_diameter_m=0.1835)
e('RD-253','RD-253',SC,'udmh','n2o4',167000*9.80665,150*98066.5,26.2,2.67,1080,T113,preburner='ox_rich',throat_diameter_m=0.2797)
TP='NASA SP-8107 (1974) Table I, p. 3 (read from the page image)'
rows=[('A-7',332,2.22,'monopropellant',False),('MB-3',562,5.40,GG,True),('LR87-AJ-3',720,5.11,GG,True),('LR91-AJ-3',204,7.25,GG,True),('H-1',520,7.98,GG,True),
('MA-5 sustainer',229,7.27,GG,True),('MA-5 booster',875,3.59,GG,True),('F-1',3150,16.6,GG,True),('YLR81-BA-11',60.5,5.81,GG,True),('YLR87-AJ-7',484,10.70,GG,True),
('YLR91-AJ-7',256,8.30,GG,True),('RL10A-3-3',76.1,9.03,EX,False),('J-2 oxidizer',305,7.73,GG,True),('J-2 fuel',369,21.60,GG,True),('SSME HPOTP',555,50.0,SC,False),('SSME HPFTP',701,108.9,SC,False)]
tp=[dict(assembly=a,weight_lbm=w,specific_power_hp_lbm=s,drive=d,in_fit=f) for a,w,s,d,f in rows]

#: SP-8107 Tablo II, s. 4: birim -> [(itici, devir rpm, güç hp ya da None, debi lbm/s, basma ft)]
T2={'A-7':[('oxygen',4718,320,205,616),('alcohol',4718,418,150,1139)],'MB-3':[('oxygen',6303,1830,456,1651),('RJ-1',6303,1210,202,2337)],
'LR87-AJ-3':[('oxygen',7949,None,412.7,1510),('RP-1',8780,None,183.3,2881)],'LR91-AJ-3':[('oxygen',8945,None,175.6,1613),('RP-1',25207,None,74.1,3024)],
'H-1':[('oxygen',6680,2340,537,1851),('RP-1',6680,1670,240,2719)],'MA-5 sustainer':[('oxygen',10160,1018,193.2,1879),('RP-1',10160,620,91.6,2616)],
'MA-5 booster':[('oxygen',6314,1800,458,1679),('RP-1',6314,1151,211,2184)],'F-1':[('oxygen',5488,30200,4070,3097),('RP-1',5488,22100,1715,5168)],
'YLR81-BA-11':[('IRFNA',25389,None,39.3,1360),('UDMH',14410,None,15.3,2110)],'YLR87-AJ-7':[('N2O4',8382,2560,550,1740),('A-50',9209,2480,274,3381)],
'YLR91-AJ-7':[('N2O4',8405,960,207,1713),('A-50',23685,1090,115,2981)],'RL10A-3-3':[('oxygen',12100,94,28.2,1120),('hydrogen',30250,592,5.6,31800)],
'J-2 oxidizer':[('oxygen',8753,2358,460.4,2185)],'J-2 fuel':[('hydrogen',27130,7977,83.6,38000)],'SSME HPOTP':[('oxygen',31000,27400,None,None)],'SSME HPFTP':[('hydrogen',37400,76400,160.5,193900)]}
for r in tp:
    r['pumps']=[dict(propellant=q[0],speed_rpm=q[1],power_hp=q[2],weight_flow_lbm_s=q[3],head_ft=q[4]) for q in T2[r['assembly']]]
SS='NASA MSFC, R. Ryan, "The SSME Weight Growth History" (NTRS 20090017765), chart 11'
C=[
 dict(engine='LE-7',item='thrust_chamber',mass_kg=round(1560*LB,3),source=T81),dict(engine='LE-7',item='gimbal',mass_kg=round(57.3*LB,3),source=T81),
 dict(engine='RS-27A',item='thrust_chamber',mass_kg=round(730*LB,3),source=T81+' (RS-27, area ratio 8; the engine record is the RS-27A, area ratio 12)'),dict(engine='RS-27A',item='gimbal',mass_kg=round(70*LB,3),source=T81+' (RS-27)'),
 dict(engine='RL10B-2',item='thrust_chamber_upper_bound',mass_kg=round(150*LB,3),source=T81+' ("<150" lbf)'),
 dict(engine='RS-25',item='turbopump_fuel_hp',mass_kg=round(775*LB,3),source=SS),dict(engine='RS-25',item='turbopump_oxidizer_hp',mass_kg=round(575*LB,3),source=SS),
 dict(engine='RS-25',item='gimbal',mass_kg=round(105*LB,3),source='Boeing/Rocketdyne, Space Shuttle Main Engine Orientation (1998), gimbal bearing section (enginehistory.org copy)'),
 dict(engine='J-2',item='turbopump',mass_kg=round((305+369)*LB,3),source=TP),dict(engine='F-1',item='turbopump',mass_kg=round(3150*LB,3),source=TP),
 dict(engine='H-1',item='turbopump',mass_kg=round(520*LB,3),source=TP),dict(engine='MA-5A sustainer',item='turbopump',mass_kg=round(229*LB,3),source=TP+' (MA-5 sustainer)'),
 dict(engine='RL10A-3',item='turbopump',mass_kg=round(76.1*LB,3),source=TP+' (RL10A-3-3)')]
X=[dict(engine='YF-73',reason='four chambers; HRMA 3.0.7 has one'),dict(engine='YF-75',reason=T112+' lists 550 kg beside "2 required": one engine or the pair is not stated'),
 dict(engine='RD-170 / RD-180 / LR87-AJ-11 / MA-5A booster',reason='more than one chamber per engine; HRMA 3.0.7 has one'),dict(engine='LR91-AJ-11',reason='Aerozine-50 is not a fuel of the HRMA 3.0.7 liquid form'),
 dict(engine='SSME (Table 11-2), RS-68 (Table 11-2), LE-5B-3',reason='same hardware as a listed engine (RS-25, RS-68A, LE-5B-2)'),
 dict(engine='RD-0120, Vinci, Vulcain 2.1, Merlin 1D',reason='no dry mass from a source that was read')]
DE=dict(engine='A-2 stage engine (SP-125 worked example, LOX/LH2, 150 000 lbf)',status='design example, not flight hardware; not used in any fit or score',
 source='NASA SP-125 (Huzel & Huang, 1967) Table 2-1, current status column',items_lbm=dict(thrust_chamber=730,gimbal_bearing=52,turbopump_fuel=250,mount_fuel_pump=27,turbopump_oxidizer=224,mount_oxidizer_pump=28,fuel_feed_system=95,oxidizer_feed_system=87,controls=111,exhaust_system=96,propellant_utilization=12,start_system=135),dry_total_lbm=1850)
KM=dict(engine='S5.92 (Fregat)',cycle=GG,fuel='udmh',oxidizer='n2o4',thrust_vacuum_n=19600.0,isp_vacuum_s=327.0,chamber_pressure_pa=9.8e6,mixture_ratio=2.0,dry_mass_kg=75.0,
 source='Starsem press file ST-07, "Soyuz-Fregat qualification flight" (February 2000), p. 3',note='area ratio not printed; not used in any fit. S5.98M (19.62 kN) 95 kg: Wikipedia only, source not verified')
json.dump(dict(schema='hrma-engine-mass/1',date_checked='2026-12-22',engines=E,turbopumps=dict(source=TP,pump_source='NASA SP-8107 (1974) Table II, p. 4',rows=tp),components=C,design_example=DE,small_engine_check=KM,excluded=X),open('/Users/apple/HRMA-wt/v310/motor-kutlesi/hrma/data/engine_mass_records.json','w'),ensure_ascii=False,indent=1)
print(len(E),len({x['family'] for x in E}))
