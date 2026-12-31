"""Generates the tileable wood, parquet, carpet, velvet, leather and plaster textures."""
import numpy as np
from PIL import Image
import os
OUT=os.environ.get('STAGE_OUT','frontend/public/stage')+'/tex/'
rng=np.random.default_rng(3); N=1024
fy=np.fft.fftfreq(N)[:,None]*N; fx=np.fft.fftfreq(N)[None]*N
def noise(sx,sy,p=1.0,seed=None):
    """tileable noise; sx, sy = characteristic feature frequencies across x (across grain) and y (along grain)"""
    r=np.random.default_rng(seed) if seed is not None else rng
    F=np.fft.fft2(r.normal(size=(N,N))); R=np.sqrt((fx/sx)**2+(fy/sy)**2); A=1/(1+R**2)**(p); A[0,0]=0
    a=np.fft.ifft2(F*A).real; return (a-a.mean())/a.std()
def lerp(c0,c1,t): return np.array(c0)[None,None]*(1-t[...,None])+np.array(c1)[None,None]*t[...,None]
S=lambda x:1/(1+np.exp(-x))
def normal(h,k):
    dx=(np.roll(h,-1,1)-np.roll(h,1,1))*k; dy=(np.roll(h,-1,0)-np.roll(h,1,0))*k; n=np.stack([-dx,dy,np.ones_like(h)],-1); n/=np.linalg.norm(n,axis=-1,keepdims=True); return ((n*.5+.5)*255).round().astype('uint8')
def save(name,rgb,nrm=None,rough=None,sz=1024,q=86):
    im=Image.fromarray((np.clip(rgb,0,1)*255).round().astype('uint8')); im=im.resize((sz,sz),Image.LANCZOS) if sz!=N else im; im.save(f'{OUT}{name}_c.webp',quality=q,method=6)
    if nrm is not None: Image.fromarray(nrm).resize((sz,sz),Image.LANCZOS).save(f'{OUT}{name}_n.webp',quality=88,method=6)
    if rough is not None: Image.fromarray((np.clip(rough,0,1)*255).astype('uint8')).resize((sz//2,sz//2)).convert('RGB').save(f'{OUT}{name}_r.webp',quality=80,method=6)
def wood(seed):
    u=np.linspace(0,1,N,endpoint=False)[None].repeat(N,0)
    warp=noise(2.4,.7,1.5,seed)*.034+noise(9,1.6,1.2,seed+1)*.008
    ring=np.sin(2*np.pi*(u*7+warp*4.5)); ring2=np.sin(2*np.pi*(u*31+warp*13)+noise(6,1.2,1.2,seed+2)*.8)*(.55+.45*np.tanh(noise(5,1,1.2,seed+7)))
    fine=noise(260,5,.9,seed+3); pores=(noise(420,16,.7,seed+4)>1.55).astype(float); broad=noise(4,1.5,1.5,seed+5)
    v=.5+.10*ring+.10*ring2+.11*fine+.15*broad; return v,fine,pores
v,fine,pores=wood(11)
col=lerp((.215,.108,.058),(.52,.30,.175),np.clip(v,0,1)); col*=(1-.35*pores[...,None]); save('wood',col,normal(fine*.5-pores*1.6,.22),.42+.1*fine*.4+.25*pores+.06*(1-v))
# parquet herringbone, tile = 8 planks
P=N//8; L=P*4; c=np.zeros((N,N,3)); h=np.zeros((N,N)); r=np.zeros((N,N)); vs=[wood(s) for s in(21,37)]
idx=np.indices((N,N)); 
def plank(x0,y0,w,l,vert,k):
    global c,h,r
    rr=np.random.default_rng(k); vv,ff,pp=vs[k%2]; oy,ox=rr.integers(0,N,2); t=rr.uniform(-.16,.16)
    ys=np.arange(l); xs=np.arange(w); 
    if vert: Y,X=np.meshgrid(ys,xs,indexing='ij'); src=(vv[(Y+oy)%N,(X+ox)%N],ff[(Y+oy)%N,(X+ox)%N],pp[(Y+oy)%N,(X+ox)%N]); ty,tx=(Y+y0)%N,(X+x0)%N
    else: X,Y=np.meshgrid(ys,xs,indexing='ij'); src=(vv[(X+oy)%N,(Y+ox)%N],ff[(X+oy)%N,(Y+ox)%N],pp[(X+oy)%N,(Y+ox)%N]); ty,tx=(Y+y0)%N,(X+x0)%N
    e=np.minimum(np.minimum(X if vert else Y,(w-1)-(X if vert else Y)),np.minimum(Y if vert else X,(l-1)-(Y if vert else X))); edge=np.clip(e/2.5,0,1)
    tone=np.clip(src[0]+t,0,1); cc=lerp((.185,.105,.062),(.47,.30,.185),tone)*(1-.3*src[2][...,None])*(.35+.65*edge[...,None])
    c[ty,tx]=cc; h[ty,tx]=edge*1.3+src[1]*.05; r[ty,tx]=.34+.2*(1-edge)+.12*src[2]+rr.uniform(-.04,.04)
k=0
for i in range(-8,16):
    for j in range(-3,4):
        x=i*P+j*2*L//2*1; y=i*P
        plank((i*P+j*2*L)%N if False else i*P+j*L*2, y, P, L, True, k*7+1); plank(i*P+P+j*L*2, y, P, L, False, k*7+4); k+=1
save('floor',c,normal(h,1.1),r)
# carpet
f=noise(300,300,.6,5); b=noise(8,8,1.3,6); y,x=idx/N; d=np.abs(((x*8)%1)-.5)+np.abs(((y*8)%1)-.5); m=(np.abs(d-.5)<.035)|(d<.07)
col=lerp((.27,.05,.055),(.40,.085,.085),np.clip(.5+.18*f+.12*b,0,1)); col=np.where(m[...,None],col*.4+np.array([.52,.36,.18])*.6*(1+.15*f[...,None]),col); save('carpet',col,normal(f,.5),np.full((N,N),.95),512)
# velvet, leather, plaster
f=noise(200,40,.8,8); save('velvet',lerp((.36,.03,.04),(.60,.05,.065),np.clip(.5+.2*f,0,1)),normal(f,.25),np.full((N,N),.85),512)
f=noise(60,60,1.1,9); cr=np.abs(noise(45,45,1.4,10)); g=np.clip(cr*2.2,0,1); save('leather',lerp((.085,.045,.034),(.25,.13,.09),np.clip(g*.8+.1*f+.1,0,1)),normal(g*1.5,.9),.55-.15*g,512)
f=noise(30,30,.8,12); b=noise(3,3,1.5,13); save('plaster',lerp((.36,.30,.225),(.5,.43,.335),np.clip(.5+.13*f+.2*b,0,1)),normal(f,.3),np.full((N,N),.9),512)
