"""G3: hücre başına maliyet (µs/hücre/adım, tek iş parçacığı, işlemci zamanı), 10 bar.

`soguk`: 700 K saf oksitleyici; `alev`: her hücresi tepkimede olan yanmış karışım.
`ipucsuz`: adım ipucu her adımda sıfırlanır (tek adımlık çağrılar).
"""
import pathlib
import time

import numpy as np, json
import gercek_ortak as go
from tests.cfd_native.test_rx_ortak import PERIYODIK, tup
out={}
for ad,yak,oks,T in (('h2o2_gri30',dict(H2=1.0),dict(O2=8.0),1e-6),('ch4o2_skeletal17',dict(CH4=1.),dict(O2=4.),1e-6),('n2o_c2h4_skeletal21',dict(C2H4=1.),dict(N2O=9.4),1e-6)):
    Yf,Yo=go.kutle_kesri(ad,**yak),go.kutle_kesri(ad,**oks); z=1/(1+sum(oks.values()))
    g=go.cantera_gaz(ad); g.TPY=700.,1e6,z*Yf+(1-z)*Yo; g.equilibrate('HP'); Yb=np.clip(g.Y,0,None)
    ag=tup(400,0.04)
    for hal,Tb,Y in (('soguk',700.,Yo),('alev',g.T,None)):
        c=go.cozucu(ag,ad,flux_form='conservative',**PERIYODIK); s=ag.zc[:,0]/0.04
        if hal=='alev':
            # yanmis gaz icinde yakit/oksitleyici dalgasi: her hucre tepkimede
            f=0.5*(1+np.sin(2*np.pi*s)); Y=(0.8*Yb+0.2*(f[:,None]*Yf+(1-f[:,None])*Yo))[:,None,:]; Tb=0.8*g.T
        U,RY=go.durum(c,ag,1e6,Tb,20.,0.,Y)
        r={}
        for kim in (True,False):
            c.advance(U,RY,5,cfl=0.5,chemistry=kim)
            t=time.process_time(); d=c.advance(U,RY,60,cfl=0.5,chemistry=kim); r[kim]=(time.process_time()-t)/60/400*1e6
        r['ic']=d['chemistry_steps']
        d=c.advance(U,RY,60,cfl=0.5); ic=d['chemistry_steps']/60/400
        # ipucsuz: 60 ayri tek adimlik cagri (ipucu her cagride sifirlanir)
        V,Q=U,RY; t=time.process_time(); n=0
        for k in range(60): d=c.advance(V,Q,1,cfl=0.5); V,Q=d['U'],d['rhoY']; n+=d['chemistry_steps']
        r1=(time.process_time()-t)/60/400*1e6
        cs=go.cozucu(ag,ad,flux_form='ausm_up',u_ref=20.,limiter='van_albada',viscous=True,**PERIYODIK)
        st={}
        for J in (1,5):
            t=time.process_time(); cs.steady(U,RY,60,cfl=0.3,cfl_start=0.02,ramp_steps=2000,precondition=False,jacobian_interval=J); st[J]=(time.process_time()-t)/60/400*1e6
        out[f'{ad} {hal}']=dict(bolmeli_us=r[True],tasinim_us=r[False],kimya_us=r[True]-r[False],ic_adim=ic,ipucsuz_us=r1,ipucsuz_ic=n/60/400,kararli_viskoz_J1_us=st[1],kararli_viskoz_J5_us=st[5])
        print(ad,hal,{k:round(v,2) for k,v in out[f'{ad} {hal}'].items()},flush=True)
json.dump(out,open(pathlib.Path(__file__).parent / 'cikti' / 'gercek_maliyet.json', 'w'),indent=1,ensure_ascii=False)
