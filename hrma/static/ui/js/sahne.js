import { T } from './cekirdek.js';
import { PACK, akkor } from './jet.js';
const THREE = window.THREE;
/* ================= TEK WEBGL BAĞLAMI ================= */
export const R3 = (() => {
  const cv = document.createElement('canvas'); cv.className = 'gl'; cv.setAttribute('aria-hidden', 'true');
  if (/[?&]webgl=yok/.test(location.search) || typeof window.THREE === 'undefined') return { yok: true };
  { const d = document.createElement('canvas').getContext('webgl2'); if (!d) return { yok: true }; const e = d.getExtension('WEBGL_lose_context'); if (e) e.loseContext(); }
  let r; try { r = new THREE.WebGLRenderer({ canvas: cv, alpha: true, antialias: false, powerPreference: 'high-performance' }); } catch (e) { return { yok: true }; }
  if (!r.capabilities.isWebGL2) return { yok: true };
  r.autoClear = false; r.setClearColor(0, 0); r.localClippingEnabled = true; r.toneMapping = THREE.NoToneMapping; r.outputEncoding = THREE.LinearEncoding;
  r.shadowMap.enabled = true; r.shadowMap.type = THREE.PCFSoftShadowMap; r.shadowMap.autoUpdate = false;
  const HF = THREE.HalfFloatType, LF = THREE.LinearFilter, opt = { type: HF, format: THREE.RGBAFormat, minFilter: LF, magFilter: LF, depthBuffer: false, stencilBuffer: false, generateMipmaps: false };
  const ucg = new THREE.BufferGeometry(); ucg.setAttribute('position', new THREE.BufferAttribute(new Float32Array([-1, -1, 0, 3, -1, 0, -1, 3, 0]), 3));
  const fm = new THREE.Mesh(ucg, null), fs = new THREE.Scene(), fc = new THREE.Camera(); fm.frustumCulled = false; fs.add(fm);
  const gecis = (m, h) => { fm.material = m; r.setRenderTarget(h); r.render(fs, fc); };
  const SM = (f, u) => new THREE.ShaderMaterial({ glslVersion: THREE.GLSL3, uniforms: u, depthTest: false, depthWrite: false, blending: THREE.NoBlending,
    vertexShader: 'out vec2 vUv;void main(){vUv=position.xy*.5+.5;gl_Position=vec4(position.xy,0.,1.);}', fragmentShader: 'precision highp float;precision highp sampler3D;in vec2 vUv;out vec4 renk;\n' + f });
  const veri = (d, w, h, f = THREE.RGBAFormat) => { const u = new Uint16Array(d.length); for (let i = 0; i < d.length; i++) u[i] = THREE.DataUtils.toHalfFloat(Math.max(-65000, Math.min(65000, d[i]))); const t = new THREE.DataTexture(u, w, h, f, HF); t.minFilter = t.magFilter = LF; t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping; t.needsUpdate = true; return t; };
  const veriYaz = (t, d) => { const u = t.image.data; for (let i = 0; i < d.length; i++) u[i] = THREE.DataUtils.toHalfFloat(Math.max(-65000, Math.min(65000, d[i]))); t.needsUpdate = true; };

  /* 3B gürültü (türbülans dokusu): kutucuklanabilir, iki bağımsız kanal */
  const gurultu = (() => {
    const N = 64, d = new Uint8Array(N * N * N * 2); let h = 7919; const rn = () => (h = (h * 48271) % 2147483647) / 2147483647;
    for (let k = 0; k < 2; k++) {
      const o = [[4, .55], [8, .29], [16, .16]].map(([P, g]) => { const v = new Float32Array(P * P * P); for (let i = 0; i < v.length; i++) v[i] = rn(); return [P, g, v]; });
      const f = new Float32Array(N * N * N); let mn = 9, mx = -9;
      for (let z = 0; z < N; z++) for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) { let s = 0; for (const [P, g, v] of o) { const a = [x, y, z].map(q => { const u = q * P / N, i = Math.floor(u); let t = u - i; t = t * t * t * (t * (t * 6 - 15) + 10); return [i % P, (i + 1) % P, t]; }), q = (i, j, l) => v[(l * P + j) * P + i], [X, Y, Z] = a, L = (p, q, t) => p + (q - p) * t; s += g * L(L(L(q(X[0], Y[0], Z[0]), q(X[1], Y[0], Z[0]), X[2]), L(q(X[0], Y[1], Z[0]), q(X[1], Y[1], Z[0]), X[2]), Y[2]), L(L(q(X[0], Y[0], Z[1]), q(X[1], Y[0], Z[1]), X[2]), L(q(X[0], Y[1], Z[1]), q(X[1], Y[1], Z[1]), X[2]), Y[2]), Z[2]); } f[(z * N + y) * N + x] = s; if (s < mn) mn = s; if (s > mx) mx = s; }
      for (let i = 0; i < f.length; i++) d[i * 2 + k] = (f[i] - mn) / (mx - mn) * 255;
    }
    const t = new THREE.DataTexture3D(d, N, N, N); t.format = THREE.RGFormat; t.internalFormat = 'RG8'; t.type = THREE.UnsignedByteType; t.minFilter = t.magFilter = LF; t.wrapS = t.wrapT = t.wrapR = THREE.RepeatWrapping; t.unpackAlignment = 1; t.needsUpdate = true; return t;
  })();
  const pack = veri(PACK.v, PACK.W, PACK.H, THREE.RedFormat);
  const akkorLut = (() => { const d = []; for (let i = 0; i < 256; i++) d.push(...akkor(600 + i / 255 * 2800), 1); return veri(d, 256, 1); })();

  /* stüdyo ortamı: karanlık oda, uzun ışık kutuları */
  const ortam = (() => {
    const s = new THREE.Scene(), k = (w, h, c, g, p) => { const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(c).multiplyScalar(g), side: THREE.DoubleSide })); m.position.set(...p); m.lookAt(0, 0, 0); s.add(m); };
    s.add(new THREE.Mesh(new THREE.SphereGeometry(30, 24, 16), new THREE.ShaderMaterial({ side: THREE.BackSide, vertexShader: 'varying vec3 n;void main(){n=normalize(position);gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}', fragmentShader: 'varying vec3 n;void main(){float h=n.y*.5+.5;gl_FragColor=vec4(mix(vec3(.018,.02,.024),vec3(.075,.085,.1),h*h),1.);\n#include <encodings_fragment>\n}' })));
    k(16, 2.2, '#ffffff', 9, [0, 9, 5]); k(14, 1.1, '#dff2ff', 7, [2, 3.5, 10]); k(10, 3, '#9fd8ff', 2.2, [-2, -5, 9]); k(3, 9, '#ffffff', 3.4, [-11, 2, 3]); k(3, 9, '#ffe9d2', 1.6, [12, 1, -3]); k(14, 1.4, '#c9ecff', 5, [0, 6, -9]);
    const pm = new THREE.PMREMGenerator(r), t = pm.fromScene(s, .012, .1, 60).texture; pm.dispose(); return t;
  })();

  /* ---- gölgelendiriciler ---- */
  const U = {
    uIVP: { value: new THREE.Matrix4() }, uDerin: { value: null }, uGur: { value: gurultu }, uPack: { value: pack }, uAkkor: { value: akkorLut }, uLut: { value: null }, uIcLut: { value: null },
    uXe: { value: 0 }, uXb: { value: 0 }, uS: { value: 1 }, uRe: { value: 1 }, uKoni: { value: new THREE.Vector2() }, uBas: { value: new THREE.Vector2(.8, 8.5) }, uRb: { value: 1 }, uDel: { value: 0 }, uUs: { value: .17 }, uTj: { value: 1500 }, uTe: { value: 1500 },
    uT: { value: 0 }, uAtes: { value: 0 }, uOn: { value: 0 }, uIs: { value: new THREE.Vector3() }, uKenar: { value: new THREE.Vector3() }, uKap: { value: 1 }, uTur: { value: 1 }, uGen: { value: 0 }, uElmas: { value: 1 }, uCekGuc: { value: 1 }, uIcGuc: { value: 1 }, uKes: { value: new THREE.Vector4(0, 0, 0, 0) }, uIcR: { value: 1 }, uIcT: { value: 0 }, uAdim: { value: 1 }
  };
  const jetMat = SM(`
uniform mat4 uIVP;uniform sampler2D uDerin,uPack,uAkkor,uLut,uIcLut;uniform sampler3D uGur;
uniform float uXe,uXb,uS,uRe,uRb,uDel,uUs,uTj,uTe,uT,uAtes,uOn,uKap,uTur,uGen,uElmas,uCekGuc,uIcGuc,uIcR,uAdim,uIcT;uniform vec2 uKoni,uBas;uniform vec3 uIs,uKenar;uniform vec4 uKes;
vec3 dun(vec2 u,float z){vec4 p=uIVP*vec4(u*2.-1.,z*2.-1.,1.);return p.xyz/p.w;}
vec3 akr(float T){return texture(uAkkor,vec2((T-600.)/2800.,.5)).rgb;}
float isik(float T){return exp(11500.*(1./2000.-1./max(T,500.)));} // Wien ışıması, 550-650 nm bandı için yumuşatılmış üs
bool koni(vec3 o,vec3 d,float x0,float x1,float a,float b,out float t0,out float t1){
  float k=a+b*(o.x-x0),kd=b*d.x,A=dot(d.yz,d.yz)-kd*kd,B=dot(o.yz,d.yz)-k*kd,C=dot(o.yz,o.yz)-k*k;
  if(A<1e-4){float R=a+b*(x1-x0);A=max(dot(d.yz,d.yz),1e-6);B=dot(o.yz,d.yz);C=dot(o.yz,o.yz)-R*R;}
  float D=B*B-A*C;if(D<0.)return false;D=sqrt(D);t0=(-B-D)/A;t1=(-B+D)/A;
  float ix=1./(abs(d.x)<1e-6?1e-6:d.x),ta=(x0-o.x)*ix,tb=(x1-o.x)*ix;t0=max(t0,min(ta,tb));t1=min(t1,max(ta,tb));return t1>t0;}
/* jet: çıkış düzleminden sonrası */
void dis(vec3 p,float dt,inout vec3 I,inout float G){
  float s=p.x-uXe,u=s/uS;vec4 L=texture(uLut,vec2(u,.5));float rb=L.r,w=L.g,r=length(p.yz);
  if(r>rb+w*2.6)return;
  float ak=uT*uTur,D=2.*uRe,sD=s/D,gn=1.+1.6*uGen;
  // akış boyunca uzamış çalkantı: iri, ince ve çok iri ölçek
  vec3 q1=vec3(p.x*.17-ak*2300.,p.yz)/(D*.78*gn),q2=vec3(p.x*.13-ak*2600.,p.yz)/(D*.27*gn),q3=vec3(p.x*.30-ak*1900.,p.yz)/(D*2.4*gn);
  float n1=texture(uGur,q1).r-.5,n2=texture(uGur,q2+.31).g-.5,n3=texture(uGur,q3+.67).r-.5,bz=smoothstep(2.,9.,sD);
  float n=(n1*1.15+n2*.62+n3*bz*.9)*1.7;
  float rr=r-n*w*.95;
  float ic=1.-smoothstep(rb-w*1.1,rb+w*.3,rr);
  float kb=(rr-rb+.05*w)/(w*.72),kab=exp(-kb*kb);
  float et=clamp(r/rb,0.,1.),xi=s/uRb;
  float es=smoothstep(-.1,.8,uDel),F=0.; // genişleme yelpazesi şoktan yayvandır
  for(int i=-3;i<=3;i++)F+=texture(uPack,vec2(clamp((xi+float(i)*(.05+.42*et+.075*xi)*es)/${PACK.XM.toFixed(3)},0.,.999),et)).r*(4.-abs(float(i)))/16.;F*=L.b;
  float p0=max(1.+uDel,.12),pp=p0*pow(clamp(1.+uDel*F,.12,6.)/p0,1.-.45*es);
  float T=mix(uTj*pow(pp,uUs),uTe*pow(clamp(uRe/rb,.02,1.),uUs*1.15)*(1.10-.30*et*et),uGen);
  float yog=L.a,ek=exp(-1.5*et*et);
  // çekirdek: genişlemiş gaz ve is; ışıması yerel sıcaklıktan
  float pr=mix(1.,exp(-2.2*et*et)*1.5,uGen);
  vec3 cek=mix(akr(max(T*1.16,1760.+160.*es)),mix(vec3(1.,.80,.60),vec3(.72,.80,1.),smoothstep(1.2,7.,sD)),.9*uGen)*mix(pow(isik(T),.72)*.72,isik(T),uGen)*mix(1.,pow(pp,.85),uElmas)*pr*ic*yog*uCekGuc*(1.+.9*es*(1.-uGen))*mix(.62+.6*ek,1.,uGen)*mix(1.,exp(-.17*sD),uGen)*(.9+.8*n2+.5*n1);
  // karışım katmanı: havayla yanan is (yakıta göre); içe doğru daha sıcak ve ak, dışta turuncu
  float bas=smoothstep(uBas.x,uBas.y,sD),bit=L.b*.6+.4,dil=smoothstep(-.42,.62,n);
  float dolu=smoothstep(uBas.y*.45,uBas.y*1.5,sD);
  vec3 ak1=mix(uIs,vec3(1.25,.86,.42)*uIs.r,ek*(.35+.4*dolu));
  vec3 kat=mix(1.,.3*yog,uGen)*(uIs*kab*(.35+1.3*dil)*bas+ak1*ic*dolu*(.25+1.5*ek)*(.95+.9*n1+.7*n2))*bit;
  float sg=1./(1.+1.3*u);kat*=mix(vec3(.86,.56,.36),vec3(1.),sg)*mix(.5,1.,sg);
  vec3 mv=uKenar*(kab*.9*smoothstep(-.1,.5,sD)+ic*.03)*exp(-s/(D*(2.+6.*uGen)))*yog;
  mv+=uGen*vec3(.135,.155,.195)*ic*pow(yog,.8)*(exp(-3.*et*et)*.45+.2+.35*smoothstep(.72,.97,et))*(.9+.5*n1);
  float sig=(uKap*(.35*ic*yog+kab*bas*(.3+.7*dil)+.5*ic*dolu))/uRe;
  float on=smoothstep(uOn,uOn-.25*uS,s)*(1.-smoothstep(.45,.985,u+.10*n1));
  vec3 j=(cek+kat+mv)*on*uAtes/uRe;float e=sig*on*uAtes*dt,a=exp(-e);
  I+=G*j*dt*(e>1e-4?(1.-a)/e:1.);G*=a;}
/* motorun içi: gaz, hesaplanan iç konturun içinde */
void icg(vec3 p,float dt,inout vec3 I,inout float G){
  if(uKes.w>.5&&uKes.w<1.5&&p.z>uKes.x&&(uKes.y<=0.||p.x<uKes.y))return;
  if(uKes.w>1.5){float a=atan(p.z,p.y);if(a<0.)a+=6.2831853;if(a>uKes.x&&a<uKes.y)return;}
  float u=(p.x-uXb)/(uXe-uXb);vec4 L=texture(uIcLut,vec2(u,.5));float r=length(p.yz);if(r>L.r)return;
  float n=texture(uGur,vec3(p.x*.4-uT*uTur*1500.,p.yz)/(uIcR*1.5)).r-.5;
  float q=r/L.r,k=(.12+1.9*exp(-3.*q*q))*(1.-smoothstep(.9,1.,q)*.5),T=L.g;
  float n4=texture(uGur,vec3(p.x*.16-uT*uTur*1900.,p.yz)/(uIcR*.52)).g-.5;vec3 j=akr(uIcT>0.?900.+(T-900.)*uIcT:clamp(T*.84,mix(2250.,1860.,q),2480.))*L.b*k*max(1.+1.3*n+1.1*n4,.1)*uIcGuc*uAtes/uIcR;float e=L.a*min(1.,uIcGuc*6.)*uAtes*dt/uIcR,a=exp(-e);
  I+=G*j*dt*(e>1e-4?(1.-a)/e:1.);G*=a;}
void main(){
  if(uAtes<.002){renk=vec4(0.);return;}
  vec3 o=dun(vUv,0.),f=dun(vUv,1.),d=f-o;d=normalize(d);float z=texture(uDerin,vUv).r,tS=z>=1.?1e9:length(dun(vUv,z)-o);
  float ig=fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))));
  vec3 I=vec3(0.);float G=1.,a0,a1,b0,b1;
  bool A=koni(o,d,uXe,uXe+uS,uKoni.x,uKoni.y,a0,a1),B=koni(o,d,uXb,uXe,uIcR,0.,b0,b1);
  a0=max(a0,0.);a1=min(a1,tS);b0=max(b0,0.);b1=min(b1,tS);
  bool once=d.x>0.;
  for(int g=0;g<2;g++){
    bool icte=(g==0)==once;
    if(icte){if(B&&b1>b0){float h=(b1-b0)/34.;for(int i=0;i<34;i++)icg(o+d*(b0+(float(i)+ig)*h),h,I,G);}}
    else if(A&&a1>a0){float N=floor(64.*uAdim),h=(a1-a0)/N;for(float i=0.;i<N;i++){dis(o+d*(a0+(i+ig)*h),h,I,G);if(G<.015)break;}}
  }
  renk=vec4(I,1.-G);}`, U);
  const T1 = { value: null }, T2 = { value: null }, px = { value: new THREE.Vector2() };
  const asagi = SM('uniform sampler2D uA,uP;uniform vec2 uPx;uniform float uIlk;vec3 al(vec2 u){vec3 c=texture(uA,u).rgb;if(uIlk>.5){vec4 p=texture(uP,u);c=c*(1.-p.a)+p.rgb;c=min(c,vec3(24.));float m=max(c.r,max(c.g,c.b));c*=smoothstep(.55,1.6,m);}return c;}void main(){vec3 c=al(vUv)*4.;c+=al(vUv+uPx)+al(vUv-uPx)+al(vUv+uPx*vec2(1.,-1.))+al(vUv-uPx*vec2(1.,-1.));renk=vec4(c/8.,1.);}', { uA: T1, uP: T2, uPx: px, uIlk: { value: 0 } });
  const yukari = SM('uniform sampler2D uA,uP;uniform vec2 uPx;uniform float uK;void main(){vec3 c=texture(uA,vUv).rgb*4.;vec2 x=vec2(uPx.x,0.),y=vec2(0.,uPx.y);c+=2.*(texture(uA,vUv+x).rgb+texture(uA,vUv-x).rgb+texture(uA,vUv+y).rgb+texture(uA,vUv-y).rgb);c+=texture(uA,vUv+uPx).rgb+texture(uA,vUv-uPx).rgb+texture(uA,vUv+x-y).rgb+texture(uA,vUv-x+y).rgb;renk=vec4(texture(uP,vUv).rgb+c/16.*uK,1.);}', { uA: T1, uP: T2, uPx: px, uK: { value: 1 } });
  /* çevre kapanması (isteğe bağlı): parçaların birleştiği yerde ortam ışığı azalır.
     Yarı çözünürlükte derinlikten hesaplanır, derinliğe duyarlı bulanıklaştırılır. */
  const aoMat = SM(`uniform sampler2D uD;uniform mat4 uIP;uniform vec2 uPx,uRp;uniform float uR;
vec3 vp(vec2 u){vec4 p=uIP*vec4(u*2.-1.,texture(uD,u).r*2.-1.,1.);return p.xyz/p.w;}
void main(){if(texture(uD,vUv).r>=1.){renk=vec4(1.,-1e4,0.,1.);return;}
  vec3 p=vp(vUv),a=vp(vUv+vec2(uPx.x,0.))-p,b=p-vp(vUv-vec2(uPx.x,0.)),c=vp(vUv+vec2(0.,uPx.y))-p,d=p-vp(vUv-vec2(0.,uPx.y));
  vec3 n=normalize(cross(abs(a.z)<abs(b.z)?a:b,abs(c.z)<abs(d.z)?c:d));
  float ig=fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))))*6.2831853,s=0.;
  for(int i=0;i<16;i++){float r=(float(i)+.5)/16.,t=ig+float(i)*2.3999632;vec3 q=vp(vUv+vec2(cos(t),sin(t))*r*uRp/-p.z)-p;float l=length(q);s+=max(dot(q,n)/max(l,1e-4)-.06,0.)*max(0.,1.-l*l/(uR*uR));}
  renk=vec4(clamp(1.-s*.17,0.,1.),p.z,0.,1.);}`, { uD: { value: null }, uIP: { value: new THREE.Matrix4() }, uPx: { value: new THREE.Vector2() }, uRp: { value: new THREE.Vector2() }, uR: { value: 1 } });
  const aoYum = SM(`uniform sampler2D uA;uniform vec2 uPx;uniform float uR;void main(){vec4 o=texture(uA,vUv);float s=o.r,w=1.;for(int i=1;i<=4;i++)for(int k=-1;k<=1;k+=2){vec4 q=texture(uA,vUv+uPx*float(i*k));float g=exp(-float(i*i)*.09)*max(0.,1.-abs(q.g-o.g)/(uR*.35));s+=q.r*g;w+=g;}renk=vec4(s/w,o.g,0.,1.);}`, { uA: { value: null }, uPx: { value: new THREE.Vector2() }, uR: { value: 1 } });
  const beyaz = veri([1, 1, 1, 1], 1, 1); let AO = null;
  function kapanma(kam, R) {
    const w = Math.max(2, W >> 1), h = Math.max(2, H >> 1); if (!AO || AO[0].width !== w || AO[0].height !== h) { if (AO) AO.forEach(t => t.dispose()); AO = [0, 1].map(() => new THREE.WebGLRenderTarget(w, h, opt)); }
    const u = aoMat.uniforms; u.uD.value = A.depthTexture; u.uIP.value.copy(kam.projectionMatrixInverse); u.uPx.value.set(1 / W, 1 / H); u.uRp.value.set(kam.projectionMatrix.elements[0] * R * .5, kam.projectionMatrix.elements[5] * R * .5); u.uR.value = R; gecis(aoMat, AO[0]);
    const b = aoYum.uniforms; b.uR.value = R; b.uA.value = AO[0].texture; b.uPx.value.set(1 / w, 0); gecis(aoYum, AO[1]); b.uA.value = AO[1].texture; b.uPx.value.set(0, 1 / h); gecis(aoYum, AO[0]); return AO[0].texture;
  }
  const son = SM(`uniform sampler2D uA,uP,uB,uAO;uniform float uPoz,uBl,uZemin,uAOg;
vec3 aces(vec3 x){return clamp(x*(2.51*x+.03)/(x*(2.43*x+.59)+.14),0.,1.);}
void main(){vec4 a=texture(uA,vUv),p=texture(uP,vUv);a.rgb*=mix(1.,texture(uAO,vUv).r,uAOg);vec3 b=texture(uB,vUv).rgb*uBl;
  vec3 c=a.rgb*(1.-p.a)+p.rgb+b;c*=uPoz;
  vec3 k=aces(c*.78);float m=max(c.r,max(c.g,c.b));k=mix(k,vec3(dot(k,vec3(.3,.55,.15))),.28*smoothstep(3.,14.,m));
  k=mix(k*12.92,1.055*pow(max(k,1e-5),vec3(1./2.4))-.055,step(.0031308,k));
  float al=1.-(1.-a.a)*(1.-p.a);al=max(al,max(k.r,max(k.g,k.b)));
  k+=(fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))))-.5)/255.;
  renk=vec4(max(k,0.),al);}`, { uA: { value: null }, uP: { value: null }, uB: { value: null }, uPoz: { value: 1 }, uBl: { value: .5 }, uZemin: { value: 0 }, uAO: { value: beyaz }, uAOg: { value: 0 } });

  let W = 0, H = 0, PO = 0, A, P, Z = [], ZU = [], kalite = 1;
  function boyut(w, h, po) {
    if (w === W && h === H && po === PO) return; W = w; H = h; PO = po; [A, P, ...Z, ...ZU].forEach(t => t && (t.dispose(), t.depthTexture && t.depthTexture.dispose())); Z = []; ZU = [];
    r.setPixelRatio(1); r.setSize(w, h, false);
    A = new THREE.WebGLMultisampleRenderTarget(w, h, Object.assign({}, opt, { depthBuffer: true, minFilter: LF })); A.samples = 4; A.depthTexture = new THREE.DepthTexture(w, h, THREE.UnsignedIntType);
    const pw = Math.max(2, Math.round(w * po)), ph = Math.max(2, Math.round(h * po)); P = new THREE.WebGLRenderTarget(pw, ph, opt);
    for (let i = 1; i <= 6; i++) { const a = Math.max(2, w >> i), b = Math.max(2, h >> i); Z.push(new THREE.WebGLRenderTarget(a, b, opt)); if (i < 6) ZU.push(new THREE.WebGLRenderTarget(a, b, opt)); }
  }
  /* ao: çevre kapanmasının yarıçapı [mm]; 0 = kapalı */
  function ciz({ sahne, kam, jet, poz = 1, bloom = .5, ao = 0, aoGuc = .85 }) {
    r.setRenderTarget(A); r.clear(); r.render(sahne, kam);
    r.setRenderTarget(P); r.clear();
    if (jet && jet.guc > .002) { U.uIVP.value.multiplyMatrices(kam.projectionMatrix, kam.matrixWorldInverse).invert(); U.uDerin.value = A.depthTexture; jet.uygula(U); gecis(jetMat, P); }
    const kap = ao > 0 ? kapanma(kam, ao) : null;
    T1.value = A.texture; T2.value = P.texture; asagi.uniforms.uIlk.value = 1; px.value.set(.75 / W, .75 / H); gecis(asagi, Z[0]); asagi.uniforms.uIlk.value = 0; T2.value = null;
    for (let i = 1; i < Z.length; i++) { T1.value = Z[i - 1].texture; px.value.set(1 / Z[i - 1].width, 1 / Z[i - 1].height); gecis(asagi, Z[i]); }
    let ust = Z[Z.length - 1]; for (let i = Z.length - 2; i >= 0; i--) { T1.value = ust.texture; T2.value = Z[i].texture; px.value.set(1 / ust.width, 1 / ust.height); yukari.uniforms.uK.value = .9; gecis(yukari, ZU[i]); ust = ZU[i]; }
    const u = son.uniforms; u.uA.value = A.texture; u.uP.value = P.texture; u.uB.value = ust.texture; u.uPoz.value = poz; u.uBl.value = bloom * .22; u.uAO.value = kap || beyaz; u.uAOg.value = kap ? aoGuc : 0; gecis(son, null);
  }
  return { r, cv, ortam, SM, gecis, veri, veriYaz, boyut, ciz, gurultu, get W() { return W; }, get H() { return H; } };
})();

/* ---- sahne sırası: ekranda en çok bir canlı WebGL sahnesi ---- */
export const SAHNE = (() => {
  const l = new Set(); let et = null, son = 0, kirli = true, ort = 8, po = 0, sayac = 0; const durum = { ms: 0 };
  const gor = s => { const e = s.el; if (!e.isConnected || e.offsetParent === null) return 0; const b = e.getBoundingClientRect(); const y = Math.max(0, Math.min(innerHeight, b.bottom) - Math.max(0, b.top)); return y > 40 && b.width > 0 ? y * b.width * (s.agirlik == null ? 1 : s.agirlik) : 0; };
  const dondur = s => { if (!s.donuk) { s.donuk = document.createElement('canvas'); s.donuk.className = 'gl'; s.el.prepend(s.donuk); } s.donuk.width = R3.cv.width; s.donuk.height = R3.cv.height; try { kareCiz(s, performance.now(), 0); s.donuk.getContext('2d').drawImage(R3.cv, 0, 0); } catch (e) { } };
  const oran = (w, h) => Math.min(2, po ? devicePixelRatio || 1 : Math.max(1.6, devicePixelRatio || 1), Math.sqrt(4.4e6 / w / h));
  function kareCiz(s, t, dt) {
    const w = s.el.clientWidth, h = s.el.clientHeight; if (!w || !h) return; const q = oran(w, h);
    const W = Math.round(w * q), H = Math.round(h * q); R3.boyut(W, H, (q > 1.3 ? .62 : 1) * (po ? .6 : 1)); s.w = w; s.h = h; s.kare(dt, t, W, H);
  }
  function dongu(t) {
    requestAnimationFrame(dongu); const dt = Math.min(.05, (t - son) / 1000); son = t;
    let en = null, d = 0; for (const s of l) { const g = gor(s); if (g > d) { d = g; en = s; } }
    if (en !== et) { if (et && et.birak) et.birak(); else if (et && et.el.isConnected && et.el.offsetParent !== null) dondur(et); et = en; if (et) { if (et.donuk) { et.donuk.remove(); et.donuk = null; } et.el.prepend(R3.cv); if (et.uyan) et.uyan(); kirli = true; } sayac = 0; }
    if (!et) return; if (!et.canli() && !kirli && !et.kirli) { sayac = 0; return; }
    kirli = false; et.kirli = false; kareCiz(et, t, dt);
    if (et.canli() && ++sayac > 20) { ort += (dt * 1000 - ort) * .05; durum.ms = ort; if (!po && ort > 27 && sayac > 90) { po = 1; kirli = true; } }
  }
  return { ekle: s => { if (R3.yok) { yedek(s.el, s.resim); return s; } l.add(s); if (l.size === 1) requestAnimationFrame(dongu); return s; }, /* ekrandan kalkan sahne listeden çıkar (geometrisi bellekte kalmaz) */ cikar: s => { l.delete(s); if (et === s) { R3.cv.remove(); et = null; } }, kirlet: () => { kirli = true; }, oran, durum, simdiki: () => et };
})();
const yedek = (el, resim = true) => { el.classList.add('yedek'); if (!resim) return; const d = document.createElement('div'); d.className = 'yedek-not'; const p = document.createElement('p'); p.textContent = T('ui.webglYok'); d.append(p); el.prepend(d); };
addEventListener('resize', () => SAHNE.kirlet());
