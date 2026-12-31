"""Models the courtroom. Metres; x right, y towards the bench, z up."""
import bpy,bmesh,math,random,sys,os
WORK=os.environ.get('STAGE_WORK','stage-work'); os.makedirs(WORK,exist_ok=True)
from mathutils import Vector,Matrix
random.seed(7)
bpy.ops.wm.read_factory_settings(use_empty=True)
P={}  # material -> bmesh
def bmz(m):
    if m not in P:
        b=bmesh.new(); b.loops.layers.uv.new('UVMap'); P[m]=b
    return P[m]
def uvbox(bm,faces,grain,scale=1.0,off=None):
    uv=bm.loops.layers.uv.active; ou,ov=off or (random.random(),random.random())
    for f in faces:
        n=f.normal; ax=max(range(3),key=lambda i:abs(n[i])); axes=[i for i in range(3) if i!=ax]
        g=grain if grain in axes else axes[0]; o=[i for i in axes if i!=g][0]
        for l in f.loops: c=l.vert.co; l[uv].uv=(c[o]*scale+ou,c[g]*scale+ov)
def add(tmp,mat,grain=0,scale=.5,smooth=False,off=None):
    tmp.normal_update(); dst=bmz(mat); uv=dst.loops.layers.uv.active; vm={}
    if not tmp.loops.layers.uv: tmp.loops.layers.uv.new('UVMap')
    if grain is not None: uvbox(tmp,tmp.faces,grain,scale,off)
    su=tmp.loops.layers.uv.active
    for v in tmp.verts: vm[v]=dst.verts.new(v.co)
    for f in tmp.faces:
        try: nf=dst.faces.new([vm[v] for v in f.verts])
        except ValueError: continue
        nf.smooth=smooth
        for a,b in zip(nf.loops,f.loops): a[uv].uv=b[su].uv
    tmp.free()
def box(x,y,z,sx,sy,sz,mat='wood',bev=.012,grain=None,rot=0,scale=.5):
    """centre x,y ; z is the bottom"""
    t=bmesh.new(); bmesh.ops.create_cube(t,size=1); bmesh.ops.scale(t,vec=(sx,sy,sz),verts=t.verts)
    if bev and min(sx,sy,sz)>bev*2.5: bmesh.ops.bevel(t,geom=t.edges[:],offset=bev,segments=1,affect='EDGES',profile=.7)
    t.normal_update(); g=grain if grain is not None else max(range(3),key=lambda i:(sx,sy,sz)[i]); t.loops.layers.uv.new('UVMap'); uvbox(t,t.faces,g,scale)
    if rot: bmesh.ops.rotate(t,cent=(0,0,0),matrix=Matrix.Rotation(rot,3,'Z'),verts=t.verts)
    bmesh.ops.translate(t,vec=(x,y,z+sz/2),verts=t.verts); add(t,mat,grain=None,smooth=False)
def lathe(x,y,z,prof,mat,seg=16,smooth=True,grain=2,rot=None):
    t=bmesh.new(); rings=[]
    for r,h in prof: rings.append([t.verts.new((math.cos(2*math.pi*i/seg)*r,math.sin(2*math.pi*i/seg)*r,h)) for i in range(seg)])
    uvl=t.loops.layers.uv.new('UVMap')
    for a,b in zip(rings,rings[1:]):
        for i in range(seg):
            j=(i+1)%seg; f=t.faces.new((a[i],a[j],b[j],b[i]))
            for l,(u,v) in zip(f.loops,((i/seg,a[0].co.z),(( i+1)/seg,a[0].co.z),((i+1)/seg,b[0].co.z),(i/seg,b[0].co.z))): l[uvl].uv=(u*.5,v*.5)
    if prof[0][0]>1e-4: t.faces.new(rings[0][::-1])
    if prof[-1][0]>1e-4: t.faces.new(rings[-1])
    if rot is not None: bmesh.ops.transform(t,matrix=rot,verts=t.verts)
    bmesh.ops.translate(t,vec=(x,y,z),verts=t.verts); bmesh.ops.remove_doubles(t,verts=t.verts[:],dist=1e-5); add(t,mat,grain=None,smooth=smooth)
class Fr:
    """Local frame on a wall: u along the wall, z up, d out of the wall"""
    def __init__(s,ox,oy,ang): s.o=(ox,oy); s.a=ang; s.c,s.n=(math.cos(ang),math.sin(ang)),(-math.sin(ang),math.cos(ang))
    def box(s,u,z,d,su,sz,sd,mat='wood',bev=.01,grain=None):
        x=s.o[0]+s.c[0]*u+s.n[0]*(d+sd/2); y=s.o[1]+s.c[1]*u+s.n[1]*(d+sd/2)
        box(x,y,z,su,sd,sz,mat,bev,grain,rot=s.a)
    def pt(s,u,d): return (s.o[0]+s.c[0]*u+s.n[0]*d,s.o[1]+s.c[1]*u+s.n[1]*d)
def panel(F,u,z,w,h,d=0,mat='wood',field='wood2'):
    """framed raised panel"""
    fr=.055; F.box(u,z,d,w,fr,.03,mat,.008,0); F.box(u,z+h-fr,d,w,fr,.03,mat,.008,0)
    F.box(u-w/2+fr/2,z+fr,d,fr,h-2*fr,.03,mat,.008,2); F.box(u+w/2-fr/2,z+fr,d,fr,h-2*fr,.03,mat,.008,2)
    if w>.35 and h>.35: F.box(u,z+fr+.05,d-.012,w-2*fr-.1,h-2*fr-.1,.028,field,.013,2)
W,D,H=16,20,6.6   # x -8..8 ; y -10..10
def pilaster(F,u,w=.42,h=5.1,d=.02):
    F.box(u,0,d,w+.14,.32,.2,'wood'); F.box(u,.32,d,w+.06,.08,.16,'wood'); F.box(u,.4,d,w,h-.75,.1,'wood')
    for k in range(4): F.box(u-w/2+.06+k*(w-.12)/3,.52,d+.1,.045,h-1.02,.022,'wood',.008,2)
    F.box(u,h-.35,d,w+.05,.07,.15,'wood'); F.box(u,h-.28,d,w+.12,.14,.2,'wood'); F.box(u,h-.14,d,w+.2,.14,.25,'wood')
def cornice(F,u,l):
    F.box(u,5.1,0,l,.16,.2,'wood'); F.box(u,5.26,0,l,.1,.3,'wood'); F.box(u,5.36,0,l,.08,.42,'wood')
    n=int(l/.22)
    for i in range(n): F.box(u-l/2+(i+.5)*l/n,5.18,.2,.11,.08,.07,'wood',0)
def wall(F,L,bays,skip=()):
    F.box(0,0,-.12,L,H,.12,'wood2',0,2); F.box(0,0,0,L,.2,.06,'wood'); F.box(0,1.16,0,L,.09,.075,'wood'); cornice(F,0,L)
    F.box(0,5.46,0,L,H-5.46,.02,'plaster',0)
    bw=L/bays
    for i in range(bays):
        u=-L/2+(i+.5)*bw
        if i in skip: continue
        n=2; pw=(bw-.75)/n
        for k in range(n):
            pu=u-(n-1)*pw/2+k*pw; panel(F,pu,.27,pw-.12,.8); panel(F,pu,1.36,pw-.12,2.55); panel(F,pu,4.02,pw-.12,.92)
    for i in range(bays+1): pilaster(F,-L/2+i*bw)
    return bw
# --- floor, dais, carpet
def quad(x0,y0,x1,y1,z,mat,scale=1):
    t=bmesh.new(); f=t.faces.new([t.verts.new(p) for p in((x0,y0,z),(x1,y0,z),(x1,y1,z),(x0,y1,z))]); add(t,mat,1,scale,off=(0,0))
quad(-8,-10,8,10,0,'floor',.5)
box(0,-.2,0,6.6,8.2,.018,'carpet',.006); box(0,8.2,0,11,3.6,.17,'wood',.02,0); box(0,8.45,.17,9.6,3.1,.17,'wood',.02,0); box(0,8.75,.34,6.6,2.5,.3,'wood',.02,0)
# --- walls
back=Fr(0,10,math.pi); left=Fr(-8,0,-math.pi/2); right=Fr(8,0,math.pi/2); front=Fr(0,-10,0)
wall(right,D,5); wall(front,W,4,skip=(1,2))
# left wall with three windows
F=left; bw=D/5; F.box(0,5.46,0,D,H-5.46,.02,'plaster',0); cornice(F,0,D)
wins=(1,2,3)
for i in range(5):
    u=-D/2+(i+.5)*bw
    if i in wins:
        F.box(u,0,-.12,bw,1.3,.12,'wood2',0,2); F.box(u,4.75,-.12,bw,H-4.75,.12,'wood2',0,2)
        for s in(-1,1): F.box(u+s*(bw/2-.45),1.3,-.12,.9,3.45,.12,'wood2',0,2); panel(F,u+s*(bw/2-.62),1.4,.5,3.3)
        for k in(-1,1): panel(F,u+k*.82,.27,1.5,.8)
        w,h,z=2.2,3.45,1.3
        for s in(-1,1): F.box(u+s*(w/2+.02),z,-.3,.13,h,.38,'wood'); 
        F.box(u,z-.08,-.3,w+.4,.1,.5,'wood'); F.box(u,z+h-.04,-.3,w+.36,.18,.42,'wood')
        for m in(-1,0,1): F.box(u+m*w/4*1.05,z,-.27,.045,h,.05,'wood',.006,2)
        for q in(1,2,3): F.box(u,z+q*h/4,-.27,w,.045,.05,'wood',.006,0)
        x,y=F.pt(u,-.31); box(x,y,z,.01,w,h,'window',0)
        for q in range(26):   # venetian blind, upper part
            zz=z+h-.12-q*.062; x,y=F.pt(u,-.1); t=bmesh.new(); bmesh.ops.create_cube(t,size=1); bmesh.ops.scale(t,vec=(.055,w-.16,.004),verts=t.verts); bmesh.ops.rotate(t,cent=(0,0,0),matrix=Matrix.Rotation(math.radians(38),3,'Y'),verts=t.verts); bmesh.ops.translate(t,vec=(x,y,zz),verts=t.verts); add(t,'blind',1,.5)
    else:
        F.box(u,0,-.12,bw,H,.12,'wood2',0,2)
        pw=(bw-.75)/2
        for k in range(2): pu=u-pw/2+k*pw; panel(F,pu,.27,pw-.12,.8); panel(F,pu,1.36,pw-.12,2.55); panel(F,pu,4.02,pw-.12,.92)
F.box(0,0,0,D,.2,.06,'wood'); F.box(0,1.16,0,D,.09,.075,'wood')
for i in range(6): pilaster(F,-D/2+i*bw)
# back wall: arch, curtain, doors
F=back
for s in(-1,1):
    F.box(s*5,0,-.12,6,H,.12,'wood2',0,2)
F.box(0,4.9,-.12,4,H-4.9,.12,'wood2',0,0); F.box(0,5.46,0,W,H-5.46,.02,'plaster',0); cornice(F,0,W)
def arch(r0,r1,zc,d,sd,mat,seg=28):
    t=bmesh.new(); 
    ang=[math.pi*i/seg for i in range(seg+1)]
    def V(r,a,dd): x,y=back.pt(math.cos(a)*r,dd); return t.verts.new((x,y,zc+math.sin(a)*r))
    A=[[V(r0,a,d),V(r0,a,d+sd),V(r1,a,d+sd),V(r1,a,d)] for a in ang]
    for p,q in zip(A,A[1:]):
        for i in range(4): t.faces.new((p[i],p[(i+1)%4],q[(i+1)%4],q[i]))
    bmesh.ops.recalc_face_normals(t,faces=t.faces[:]); add(t,mat,2,.5)
arch(1.62,1.86,2.9,0,.14,'wood'); arch(1.80,1.98,2.9,0,.2,'wood'); arch(1.98,2.9,2.9,-.12,.12,'wood2')
for s in(-1,1):
    F.box(s*1.8,.6,0,.38,2.3,.16,'wood'); F.box(s*1.8,2.78,0,.5,.14,.24,'wood'); F.box(s*1.8,.6,0,.5,.2,.22,'wood')
    F.box(s*2.02,.6,-.12,.1,2.3,.12,'wood2',0,2)
    for uu in(2.5,): pilaster(F,s*uu,.4); 
    pilaster(F,s*7.75,.4)
    pilaster(F,s*5.95,.36)
    # door + pediment
    u=s*4.2; F.box(u,.02,-.02,1.5,2.75,.06,'wood'); 
    for k in(-1,1):
        F.box(u+k*.36,.1,.03,.7,2.6,.05,'wood2',.01,2); panel(F,u+k*.36,.3,.5,.85,.08); panel(F,u+k*.36,1.3,.5,1.25,.08)
        F.box(u+k*.86,.02,0,.2,2.8,.13,'wood')
        x,y=F.pt(u+k*.09,.12); lathe(x,y,1.12,[(.0,-.03),(.03,-.02),(.036,0),(.03,.02),(0,.03)],'brass',10)
    F.box(u,2.82,0,2.2,.16,.2,'wood'); F.box(u,2.98,0,2.4,.07,.27,'wood')
    t=bmesh.new(); q=[]
    for dd in(0,.2): q.append([t.verts.new((*F.pt(u+a,dd),b)) for a,b in((-1.15,3.05),(1.15,3.05),(0,3.62))])
    t.faces.new(q[1]); 
    for i in range(3): t.faces.new((q[0][i],q[0][(i+1)%3],q[1][(i+1)%3],q[1][i]))
    bmesh.ops.recalc_face_normals(t,faces=t.faces[:]); add(t,'wood',0,.5)
    panel(F,u,3.75,1.7,1.15); panel(F,s*6.85,.27,1.2,.8); panel(F,s*6.85,1.36,1.2,2.55); panel(F,s*6.85,4.02,1.2,.92); F.box(s*6.85,1.16,0,1.7,.09,.075,'wood')
# curtain in the arch
t=bmesh.new(); uvl=t.loops.layers.uv.new('UVMap'); nx,nz=150,16; G=[]
for i in range(nx+1):
    u=-1.7+3.4*i/nx; col=[]
    for j in range(nz+1):
        z=.6+3.95*j/nz; fold=.06*math.sin(u*21+.6*math.sin(z*1.3))+.025*math.sin(u*47+1); x,y=back.pt(u,-.34+fold*(1.1-.35*j/nz)); col.append(t.verts.new((x,y,z)))
    G.append(col)
for i in range(nx):
    for j in range(nz):
        f=t.faces.new((G[i][j],G[i+1][j],G[i+1][j+1],G[i][j+1])); 
        for l,(a,b) in zip(f.loops,((i,j),(i+1,j),(i+1,j+1),(i,j+1))): l[uvl].uv=(a/nx*3,b/nz*3)
bmesh.ops.recalc_face_normals(t,faces=t.faces[:]); add(t,'curtain',None,smooth=True)
# valance swags
for k in(-1,0,1):
    t=bmesh.new(); n1,n2=22,12; G=[]
    for i in range(n1+1):
        a=i/n1*2-1; col=[]
        for j in range(n2+1):
            b=j/n2; sag=(1-a*a)*.55*b; u=k*1.05+a*.6; top=2.9+math.sqrt(max(0,1.62**2-min(1.6,abs(u))**2)); x,y=back.pt(u,-.16+.05*math.sin(b*16)*(1-abs(a))+.05*(1-a*a)); col.append(t.verts.new((x,y,min(top,4.45)-.02-.18*b-sag)))
        G.append(col)
    uvl=t.loops.layers.uv.new('UVMap')
    for i in range(n1):
        for j in range(n2):
            f=t.faces.new((G[i][j],G[i+1][j],G[i+1][j+1],G[i][j+1])); 
            for l,(a,b) in zip(f.loops,((i,j),(i+1,j),(i+1,j+1),(i,j+1))): l[uvl].uv=(b/n2*2,a/n1*2)
    add(t,'curtain',None,smooth=True)
F.box(0,.0,-.6,4,H,.05,'wood2',0,2)
# brass scales of justice above the arch
def tube(pts,r,mat,seg=8):
    for a,b in zip(pts,pts[1:]):
        a,b=Vector(a),Vector(b); d=b-a; q=d.to_track_quat('Z','Y').to_matrix().to_4x4(); lathe(a.x,a.y,a.z,[(r,0),(r,d.length)],mat,seg,rot=q)
def bp(u,z,d=.1): x,y=back.pt(u,d); return (x,y,z)
Z=5.0
tube([bp(0,Z),bp(0,Z+.95)],.022,'brass'); tube([bp(-.5,Z+.78),bp(0,Z+.86),bp(.5,Z+.78)],.018,'brass')
for s in(-1,1):
    tube([bp(s*.5,Z+.78),bp(s*.66,Z+.3)],.006,'brass',6); tube([bp(s*.5,Z+.78),bp(s*.34,Z+.3)],.006,'brass',6)
    x,y=back.pt(s*.5,.1); lathe(x,y,Z+.22,[(0,0),(.1,.02),(.17,.07),(.185,.09),(.17,.085),(0,.03)],'brass',18)
x,y=back.pt(0,.1); lathe(x,y,Z+.93,[(0,0),(.04,.02),(.05,.06),(.03,.1),(0,.12)],'brass',14); lathe(x,y,Z-.04,[(.16,0),(.16,.03),(.08,.06),(.03,.1)],'brass',18)
# ceiling
box(0,0,H,W,D,.1,'plaster',0)
for i in range(5): box(-6.4+i*3.2,0,H-.28,.34,D,.28,'wood',.02,1)
for j in range(6): box(0,-8+j*3.2,H-.24,W,.3,.24,'wood',.02,0)
# --- bench
bx=4.9; z0=.64
Fb=Fr(0,7.35,math.pi)
Fb.box(0,.17,-.5,bx,1.5,.5,'wood',.02,0)
for i in range(4): panel(Fb,-bx/2+(i+.5)*bx/4,.62,bx/4-.16,.92,0)
for i in range(5): Fb.box(-bx/2+.05+i*(bx-.1)/4,.3,0,.14,1.3,.07,'wood')
Fb.box(0,.17,0,bx+.1,.22,.1,'wood'); Fb.box(0,1.6,-.62,bx+.24,.07,.8,'wood3',.02,0); Fb.box(0,1.67,-.2,bx+.1,.13,.3,'wood',.02,0); Fb.box(0,1.8,-.24,bx+.2,.05,.4,'wood3',.02,0)
for s in(-1,1):
    box(s*(bx/2-.2),8.2,.34,.4,1.3,1.3,'wood',.02,1); box(s*(bx/2-.2),8.2,1.64,.5,1.4,.05,'wood3',.015,1)
# judge chair
def chair(x,y,z,rot,mat='leather',high=1.05,arm=True,seat=.48,w=.62):
    c,s=math.cos(rot),math.sin(rot)
    def b(lx,ly,lz,sx,sy,sz,m,bev=.02): box(x+c*lx-s*ly,y+s*lx+c*ly,z+lz,sx,sy,sz,m,bev,rot=rot)
    b(0,0,seat-.08,w,.56,.12,mat,.04); b(0,.27,seat+.05,w,.1,high-.1,mat,.045); b(0,.33,seat,w+.06,.05,high+.0,'wood',.02)
    if arm:
        for k in(-1,1): b(k*(w/2+.02),.02,seat+.16,.07,.5,.05,'wood',.015); b(k*(w/2+.02),-.2,.0 if seat<.6 else .1,.05,.05,seat+.18,'wood',.012); b(k*(w/2+.02),.27,0,.05,.05,seat+.2,'wood',.012)
    else:
        for k in(-1,1):
            for q in(-.24,.27): b(k*(w/2-.03),q,0,.05,.05,seat,'wood',.01)
chair(0,8.72,.64,0,high=1.15,w=.78)
# bench clutter
def lamp(x,y,z,rot=0):
    lathe(x,y,z,[(.09,0),(.09,.015),(.05,.03),(.014,.05),(.012,.3),(.02,.31),(.012,.33)],'brass',14)
    t=bmesh.new(); n=14; seg=10; G=[]
    for i in range(n+1):
        a=math.pi*(i/n); G.append([t.verts.new((( j/seg-.5)*.34,math.cos(a)*.085,math.sin(a)*.07+.30)) for j in range(seg+1)])
    for i in range(n):
        for j in range(seg): t.faces.new((G[i][j],G[i+1][j],G[i+1][j+1],G[i][j+1]))
    bmesh.ops.rotate(t,cent=(0,0,0),matrix=Matrix.Rotation(rot,3,'Z'),verts=t.verts); bmesh.ops.translate(t,vec=(x,y,z),verts=t.verts); add(t,'shade',0,1,smooth=True)
    t=bmesh.new(); bmesh.ops.create_cube(t,size=1); bmesh.ops.scale(t,vec=(.24,.05,.02),verts=t.verts); bmesh.ops.rotate(t,cent=(0,0,0),matrix=Matrix.Rotation(rot,3,'Z'),verts=t.verts); bmesh.ops.translate(t,vec=(x,y,z+.305),verts=t.verts); add(t,'emit',0,1)
LAMPS=[]
def L(x,y,z,rot=0): lamp(x,y,z,rot); LAMPS.append((x,y,z+.27,'desk'))
def papers(x,y,z,n=3,r=0):
    for i in range(n): box(x+random.uniform(-.02,.02),y+random.uniform(-.02,.02),z+i*.004,.21,.297,.004,'paper',0,rot=r+random.uniform(-.2,.2))
def books(x,y,z,r=0,n=3):
    for i in range(n): box(x,y,z+i*.045,.18+.02*random.random(),.25,.044,random.choice(['book1','book2','book3']),.006,rot=r+random.uniform(-.15,.15))
L(-1.75,7.65,1.67,.2); papers(.35,7.85,1.67,4); books(1.6,7.75,1.67,.2,4); papers(-.4,7.9,1.67,2,.3)
# --- dock (right)
def rail(x0,y0,x1,y1,z,h=.95,bal=True):
    dx,dy=x1-x0,y1-y0; l=math.hypot(dx,dy); a=math.atan2(dy,dx); cx,cy=(x0+x1)/2,(y0+y1)/2
    box(cx,cy,z+h-.06,l+.1,.14,.07,'wood3',.02,0,rot=a); box(cx,cy,z+.06,l,.09,.07,'wood',.012,0,rot=a); box(cx,cy,z+h-.16,l,.08,.06,'wood',.01,0,rot=a)
    n=max(2,int(l/.16))
    for i in range(n):
        t=(i+.5)/n; lathe(x0+dx*t,y0+dy*t,z+.13,[(.026,0),(.026,.05),(.016,.08),(.03,.2),(.034,.28),(.018,.42),(.014,.5),(.022,.56),(.026,h-.32),(.026,h-.29)],'wood',8)
dx,dy=4.35,5.3; box(dx,dy,0,1.9,1.7,.3,'wood',.02,0); box(dx-.0,dy-1.02,0,1.3,.34,.15,'wood',.02,0)
for a in((dx-.88,dy-.78,dx+.88,dy-.78),(dx-.88,dy-.78,dx-.88,dy+.78),(dx+.88,dy-.78,dx+.88,dy+.78)): rail(*a,.3,.82)
for sx,sy in((-1,-1),(1,-1),(-1,1),(1,1)): box(dx+sx*.88,dy+sy*.78,.3,.13,.13,.95,'wood',.015); lathe(dx+sx*.88,dy+sy*.78,1.25,[(.05,0),(.06,.03),(.045,.08),(0,.11)],'wood3',12)
chair(dx+.1,dy+.45,.3,0,'leather',.55,True,.46,.5)
# --- clerk desk (left)
box(-4.35,5.6,0,2.0,.9,.12,'wood',.02,0); Fc=Fr(-4.35,5.15,math.pi); Fc.box(0,.12,-.06,1.9,.95,.06,'wood'); 
for k in(-1,0,1): panel(Fc,k*.6,.2,.54,.72,0)
box(-4.35,5.5,1.05,2.05,.85,.05,'wood3',.015,0)
for s in(-1,1): box(-4.35+s*.93,5.55,.12,.06,.8,.94,'wood')
L(-4.95,5.5,1.1,.1); papers(-4.2,5.5,1.1,5,.1); books(-3.65,5.55,1.1,.1,3); chair(-4.35,6.3,.0,0,'leather',.6,True)
# --- counsel tables
def table(x,y,rot,w=2.1,d=.95,h=.78):
    c,s=math.cos(rot),math.sin(rot)
    def T(lx,ly): return x+c*lx-s*ly,y+s*lx+c*ly
    box(x,y,h-.05,w,d,.05,'wood3',.015,0,rot=rot); box(x,y,h-.16,w-.16,d-.16,.11,'wood',.01,0,rot=rot)
    for a in(-1,1):
        for b in(-1,1): px,py=T(a*(w/2-.12),b*(d/2-.12)); lathe(px,py,0,[(.035,0),(.045,.04),(.03,.08),(.036,.3),(.05,.5),(.032,.55),(.05,.6),(.05,.66)],'wood',10)
    return T
T1=table(-3.55,2.7,.16); T2=table(3.55,2.7,-.16)
for T,s in((T1,1),(T2,-1)):
    x,y=T(-s*.75,.1); L(x,y,.78,.3*s); x,y=T(.15,-.1); papers(x,y,.78,5,.2*s); x,y=T(s*.62,.12); books(x,y,.78,.3,4)
    for k in(-.5,.5): x,y=T(k,.85); chair(x,y,0,(.16 if s>0 else -.16)+random.uniform(-.15,.15),'leather',.5,True,.46,.5)
    x,y=T(-s*.2,.22); lathe(x,y,.78,[(.03,0),(.034,.1),(.032,.1),(.028,.006)],'glass',12)
# --- evidence table (centre)
table(0,3.55,0,1.7,.8,.86); box(0,3.55,.862,1.5,.62,.004,'felt',0); L(-.72,3.75,.86,.1)
# --- jury rail (foreground)
Fj=Fr(0,-2.75,math.pi); 
Fj.box(0,0,-.05,7.6,.86,.1,'wood')
for i in range(6): panel(Fj,-3.8+(i+.5)*7.6/6,.16,7.6/6-.14,.6,.05)
for i in range(7): Fj.box(-3.8+i*7.6/6,0,.05,.12,.86,.05,'wood')
Fj.box(0,.86,-.13,7.75,.07,.3,'wood3',.025,0)
Fk=Fr(0,-2.75,0); Fk.box(0,0,.05,7.6,.86,.02,'wood2',0,2)
box(0,-4.6,0,7.8,3.6,.2,'wood',.02,0)
for i in range(5):
    if i!=2: chair(-2.8+i*1.4,-4.1,.2,math.pi,'leather',.55,True,.46,.54)
# --- public pews both sides, facing the well
def pew(x,y,l,rot,z=0):
    c,s=math.cos(rot),math.sin(rot)
    def b(lx,ly,lz,sx,sy,sz,m,bev=.015,g=0): box(x+c*lx-s*ly,y+s*lx+c*ly,z+lz,sx,sy,sz,m,bev,g,rot=rot)
    b(0,0,.4,l,.46,.05,'wood3'); b(0,.26,.42,l,.05,.56,'wood'); b(0,.27,.96,l+.04,.09,.05,'wood3'); b(0,-.14,.08,l,.03,.32,'wood')
    for k in(-1,1): b(k*l/2,.03,0,.06,.6,.72,'wood',.02,2); b(k*l/2,-.05,.72,.08,.5,.05,'wood3')
for s in(-1,1):
    box(s*7.2,.6,0,1.5,6.2,.22,'wood',.02,1)
    pew(s*5.7,.6,5.4,-s*math.pi/2); pew(s*7.05,.6,5.4,-s*math.pi/2,.22)
# --- sconces and chandeliers
GL=[]
def globe(x,y,z,r=.13): lathe(x,y,z-r,[(math.sin(math.pi*i/10)*r,(1-math.cos(math.pi*i/10))*r) for i in range(11)],'emit',18); GL.append((x,y,z,r))
def sconce(F,u,z=2.95):
    F.box(u,z-.35,.02,.1,.32,.05,'brass',.01); x0,y0=F.pt(u,.07); x1,y1=F.pt(u,.3); tube([(x0,y0,z-.2),(x1,y1,z-.26),(x1,y1,z-.14)],.013,'brass'); lathe(x1,y1,z-.17,[(.03,0),(.07,.02),(.075,.035),(.05,.04)],'brass',14); globe(x1,y1,z)
for u in(-2.5,2.5,-5.95,5.95): sconce(back,u,3.05)
for u in(-6,-2,2,6): sconce(right,u)
for u in(-6,-2,2,6): sconce(left,u)
for u in(-4,4): sconce(front,u)
def chandelier(x,y,z=4.75):
    tube([(x,y,H-.1),(x,y,z+.1)],.014,'brass'); lathe(x,y,z-.12,[(0,0),(.05,.03),(.09,.09),(.05,.16),(.03,.3),(.05,.34),(.02,.4)],'brass',16)
    n=8; pts=[(x+math.cos(2*math.pi*i/24)*.85,y+math.sin(2*math.pi*i/24)*.85,z) for i in range(25)]; tube(pts,.018,'brass',6)
    for i in range(n): a=2*math.pi*i/n; q=(x+math.cos(a)*.85,y+math.sin(a)*.85); tube([(x,y,z+.02),(q[0],q[1],z)],.01,'brass',6); lathe(q[0],q[1],z,[(.02,0),(.05,.03),(.055,.05)],'brass',10); globe(q[0],q[1],z+.14,.095)
chandelier(0,4.4); chandelier(0,-1.6)
# entrance doors
F=front
for i,uu in enumerate((0,)):
    F.box(uu,0,0,2.6,3.3,.05,'wood')
    for k in(-1,1): F.box(uu+k*.63,.05,.05,1.22,3.1,.05,'wood2',.01,2); panel(F,uu+k*.63,.3,.95,.95,.1); panel(F,uu+k*.63,1.4,.95,1.55,.1); F.box(uu+k*1.42,0,0,.26,3.4,.16,'wood')
    F.box(uu,3.36,0,3.3,.2,.24,'wood')
F.box(0,3.6,0,5.4,1.3,.02,'wood2',0,0); panel(F,0,3.75,3,1.1)
for s in(-1,1): panel(F,s*2.6,.27,1.5,.8); panel(F,s*2.6,1.36,1.5,2.55)
F.box(0,0,-.12,W,H,.12,'wood2',0,2)
# ---------- to objects
MATS={'wood':.15,'wood2':.13,'wood3':.2,'floor':.18,'carpet':.09,'plaster':.4,'curtain':.12,'leather':.06,'brass':.35,'blind':.55,'paper':.75,'book1':.1,'book2':.1,'book3':.15,'felt':.06,'shade':.12,'glass':.5,'window':0,'emit':0}
objs=[]
for m,b in P.items():
    bmesh.ops.recalc_face_normals(b,faces=b.faces[:]) if m in('brass','shade') else None
    me=bpy.data.meshes.new(m); b.to_mesh(me); b.free(); o=bpy.data.objects.new(m,me); bpy.context.collection.objects.link(o); mt=bpy.data.materials.new(m); me.materials.append(mt); objs.append(o)
print('tris',{o.name:sum(len(p.vertices)-2 for p in o.data.polygons) for o in objs}); print('total',sum(sum(len(p.vertices)-2 for p in o.data.polygons) for o in objs))
import json; json.dump({'globes':GL,'desk':LAMPS,'wins':[list(left.pt(-D/2+(i+.5)*bw,-.31))+[1.3,2.2,3.45] for i in wins]},open(WORK+'/lights.json','w'))
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(WORK+'/room.blend'))
