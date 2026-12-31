"""Denoises baked layers and stores them as square-root encoded WebP: python lightmaps.py lamp window"""
import numpy as np,sys,os
WORK=os.environ.get('STAGE_WORK','stage-work'); OUT=os.environ.get('STAGE_OUT','frontend/public/stage')
from PIL import Image
from scipy.ndimage import gaussian_filter, median_filter
def denoise(a):
    # edge-aware: small bilateral-ish filter in log space; islands are separated by black
    m=a>1e-6; l=np.log(np.maximum(a,1e-4)); 
    med=median_filter(l,3); l=np.where(np.abs(l-med)>.35,med,l)
    out=np.zeros_like(l); wt=np.zeros_like(l); R=3
    g=gaussian_filter(np.where(m,l,0),1.0)/np.maximum(gaussian_filter(m.astype('f'),1.0),1e-3)
    for dy in range(-R,R+1):
        for dx in range(-R,R+1):
            s=np.roll(l,(dy,dx),(0,1)); sm=np.roll(m,(dy,dx),(0,1)); sg=np.roll(g,(dy,dx),(0,1))
            w=np.exp(-(dx*dx+dy*dy)/6)*np.exp(-((sg-g)**2)/(2*.09**2))*sm; out+=w*s; wt+=w
    return np.where(m,np.exp(out/np.maximum(wt,1e-6)),0)
for g in sys.argv[1:]:
    a=np.load(f'{WORK}/lm_{g}.npy'); d=denoise(a); rng=np.random.default_rng(0)
    e=np.sqrt(np.clip(d/4,0,1))*255; e=np.where(d>0,np.floor(e+rng.random(e.shape)),0).clip(0,255).astype('uint8')
    im=Image.fromarray(e[::-1]); o=f'{OUT}/tex/light_{g}.webp'; im.save(o,quality=88,method=6); print(g,os.path.getsize(o)//1024,'KB',np.percentile(d[d>0],[5,25,50,75,95,99]).round(3))
