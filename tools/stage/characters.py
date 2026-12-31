"""Converts Rocketbox avatars: python characters.py [name ...]. Add a character by adding a line to CAST."""
import bpy,sys,glob,os,numpy as np
from PIL import Image
WORK=os.path.abspath(os.environ.get('STAGE_WORK','stage-work'))
R=os.environ['ROCKETBOX']+'/Assets/Avatars/'
CAST={ # out: (avatar, tint spec)
 'judge':'Male_Adult_03','vale':'Business_Female_04','okonkwo':'Business_Male_05','crowe':'Female_Adult_11','cho':'Business_Male_02','mendez':'Business_Male_03','park':'Female_Adult_03','shah':'Business_Female_01','ito':'Business_Female_03','bell':'Male_Adult_07','bailiff':'Security_Male_01',
 'g1':'Female_Adult_02','g2':'Female_Adult_14','g3':'Male_Adult_14','g4':'Male_Adult_13','g5':'Business_Female_02','g6':'Male_Adult_02'}
KEEP=['AA_VI_01_PP','AA_VI_02_FF','AA_VI_03_TH','AA_VI_04_DD','AA_VI_05_KK','AA_VI_06_CH','AA_VI_07_SS','AA_VI_08_nn','AA_VI_09_RR','AA_VI_10_aa','AA_VI_11_E','AA_VI_12_I','AA_VI_13_O','AA_VI_14_U',
'AK_01_BrowDownLeft','AK_02_BrowDownRight','AK_03_BrowInnerUp','AK_04_BrowOuterUpLeft','AK_05_BrowOuterUpRight','AK_07_CheekSquintLeft','AK_08_CheekSquintRight','AK_09_EyeBlinkLeft','AK_10_EyeBlinkRight','AK_19_EyeSquintLeft','AK_20_EyeSquintRight','AK_21_EyeWideLeft','AK_22_EyeWideRight','AK_25_JawOpen','AK_30_MouthFrownLeft','AK_31_MouthFrownRight','AK_36_MouthPressLeft','AK_37_MouthPressRight','AK_44_MouthSmileLeft','AK_45_MouthSmileRight','AK_46_MouthStretchLeft','AK_47_MouthStretchRight','AK_50_NoseSneerLeft','AK_51_NoseSneerRight']
def short(n): 
    p=n.split('_'); return ('v_' if p[0]=='AA' else '')+(p[-1] if p[0]=='AA' else p[-1][0].lower()+p[-1][1:])
def tex(src,size,out,fn=None,alpha=False):
    im=Image.open(src); im=im.convert('RGBA' if alpha else 'RGB')
    if im.size[0]>size: im=im.resize((size,int(size*im.size[1]/im.size[0])),Image.LANCZOS)
    if fn: im=fn(im)
    im.save(out); return out
def tint(kind):
    def f(im):
        a=np.asarray(im).astype('f')/255; g=a.mean(2,keepdims=True); mx=a.max(2);mn=a.min(2);sat=(mx-mn)/(mx+1e-4); hue_red=(a[...,0]>a[...,1])&(a[...,1]>=a[...,2]*.92)
        skin=((a[...,0]>.42)&(a[...,0]-a[...,2]>.10)&(a[...,0]-a[...,2]<.48)&(a[...,1]>a[...,2]))
        if kind=='burgundy': m=(~skin)&(mx<.62); t=np.clip(g*np.array([1.75,.42,.55]),0,1)
        if kind=='robe': m=(~skin)|(mx<.3); t=np.clip(g*.09,0,1).repeat(3,2)
        if kind=='slate': m=(a[...,2]>a[...,1]*1.12)&(sat>.18); t=np.clip(g*np.array([.72,.92,1.12])*.95,0,1)
        m=np.asarray(Image.fromarray((m*255).astype('uint8')).filter(__import__('PIL.ImageFilter',fromlist=['x']).GaussianBlur(1.2))).astype('f')[...,None]/255
        return Image.fromarray(((a*(1-m)+t*m)*255).astype('uint8'))
    return f
TINT={'crowe':'burgundy','park':'slate','judge':'robe'}
def build(name,out,gallery=False):
    av=CAST[name]; d=glob.glob(R+f'*/{av}')[0]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=f'{d}/Export/{av}_facial.fbx',use_anim=False)
    arm=next(o for o in bpy.data.objects if o.type=='ARMATURE'); 
    ms=[o for o in bpy.data.objects if o.type=='MESH']; me=max(ms,key=lambda o:len(o.data.polygons))
    for o in ms:
        if o is not me: bpy.data.objects.remove(o)
    T=f'{WORK}/tex/{name}'; os.makedirs(T,exist_ok=True)
    pre=os.path.basename(glob.glob(d+'/Textures/*_body_color.tga')[0]).split('_body')[0]
    hs,bs=(512,512) if gallery else (1024,1024)
    def rough(lo,hi): return lambda im: Image.merge('RGB',[Image.new('L',im.size,255),im.convert('L').point(lambda v:int(255*(hi-(hi-lo)*min(1,v/150)))),Image.new('L',im.size,0)])
    P={'body':{},'head':{}}
    for part,sz,ro in (('body',bs,(.45,.92)),('head',hs,(.38,.68))):
        P[part]['c']=tex(f'{d}/Textures/{pre}_{part}_color.tga',sz,f'{T}/{part}_c.png',tint(TINT[name]) if part=='body' and name in TINT else None)
        P[part]['n']=tex(f'{d}/Textures/{pre}_{part}_normal.tga',sz,f'{T}/{part}_n.png')
        P[part]['r']=tex(f'{d}/Textures/{pre}_{part}_specular.tga',sz,f'{T}/{part}_r.png',rough(*ro))
    op=glob.glob(f'{d}/Textures/{pre}_opacity_color.tga'); 
    if op: P['opacity']={'c':tex(op[0],hs,f'{T}/op_c.png',alpha=True)}
    for s in me.material_slots:
        m=s.material; part='body' if 'body' in m.name else 'head' if 'head' in m.name else 'opacity'
        nt=m.node_tree; nt.nodes.clear(); o=nt.nodes.new('ShaderNodeOutputMaterial'); b=nt.nodes.new('ShaderNodeBsdfPrincipled'); nt.links.new(b.outputs[0],o.inputs[0]); m.name=part
        def img(k,cs):
            t=nt.nodes.new('ShaderNodeTexImage'); t.image=bpy.data.images.load(P[part][k]); t.image.colorspace_settings.name=cs; return t
        if part not in P: P[part]=P['head']; 
        c=img('c','sRGB'); nt.links.new(c.outputs[0],b.inputs['Base Color'])
        if part=='opacity': nt.links.new(c.outputs[1],b.inputs['Alpha']); b.inputs['Roughness'].default_value=.6
        else:
            n=img('n','Non-Color'); nm=nt.nodes.new('ShaderNodeNormalMap'); nt.links.new(n.outputs[0],nm.inputs[1]); nt.links.new(nm.outputs[0],b.inputs['Normal'])
            r=img('r','Non-Color'); sp=nt.nodes.new('ShaderNodeSeparateColor'); nt.links.new(r.outputs[0],sp.inputs[0]); nt.links.new(sp.outputs[1],b.inputs['Roughness'])
    bpy.context.view_layer.objects.active=me; me.select_set(True)
    # shapes
    kb=me.data.shape_keys.key_blocks
    for k in list(kb)[1:]:
        if gallery or k.name not in KEEP: me.shape_key_remove(k)
    if gallery: me.shape_key_clear()
    else:
        for k in me.data.shape_keys.key_blocks[1:]: k.name=short(k.name); k.value=0
    # split body / head
    bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='DESELECT'); 
    bi=[i for i,s in enumerate(me.material_slots) if s.material.name.startswith('body')][0]; me.active_material_index=bi
    bpy.ops.object.material_slot_select(); bpy.ops.mesh.separate(type='SELECTED'); bpy.ops.object.mode_set(mode='OBJECT')
    body=next(o for o in bpy.data.objects if o.type=='MESH' and o is not me); body.name='Body'; me.name='Head'
    if body.data.shape_keys: 
        bpy.context.view_layer.objects.active=body; body.shape_key_clear()
    for o in (me,body):
        bpy.context.view_layer.objects.active=o
        for x in bpy.context.selected_objects: x.select_set(False)
        o.select_set(True); bpy.ops.object.material_slot_remove_unused()
    if name=='judge': robe(arm,body)
    print(name,'body',len(body.data.polygons),'head',len(me.data.polygons),[k.name for k in (me.data.shape_keys.key_blocks if me.data.shape_keys else [])][:3])
    bpy.ops.export_scene.gltf(filepath=out,export_format='GLB',export_animations=False,export_skins=True,export_morph=True,export_morph_normal=True,export_yup=True,export_apply=False,export_image_format='AUTO')
def robe(arm,body):
    """Judicial robe: a loose shell over the suit that keeps the skin weights, plus white collar bands."""
    import bmesh
    from mathutils import Vector
    ro=body.copy(); ro.data=body.data.copy(); ro.name='Robe'; bpy.context.collection.objects.link(ro)
    vg={g.index:g.name for g in ro.vertex_groups}
    def region(v):
        w={}
        for g in v.groups: w[vg[g.group]]=w.get(vg[g.group],0)+g.weight
        return max(w,key=w.get) if w else ''
    bm=bmesh.new(); bm.from_mesh(ro.data); dl=bm.verts.layers.deform.active
    def reg(v):
        d=v[dl]; return vg[max(d.keys(),key=lambda k:d[k])] if len(d) else ''
    bmesh.ops.delete(bm,geom=[v for v in bm.verts if any(k in reg(v) for k in('Finger','Hand','Head','Foot','Toe','Eye','Jaw'))],context='VERTS')
    bmesh.ops.remove_doubles(bm,verts=bm.verts[:],dist=.25)
    # keep only the outermost skin: drop shirt and lining islands hidden under the jacket
    bm.normal_update()
    base={v:v.co.copy() for v in bm.verts}
    for _ in range(5): bmesh.ops.smooth_vert(bm,verts=bm.verts[:],factor=.5,use_axis_x=True,use_axis_y=True,use_axis_z=True)
    bm.normal_update()
    off={}
    for v in bm.verts:
        r=reg(v); a=4.0
        if 'Forearm' in r: a=6.5
        elif 'UpperArm' in r: a=5.0
        elif 'Calf' in r or 'Thigh' in r: a=7
        elif 'Clavicle' in r or 'Neck' in r: a=2.6
        off[v]=a
    for v in bm.verts:
        n=v.normal; c=v.co+n*off[v]; b0=base[v]+n*1.4
        # never closer to the body than the suit underneath
        v.co=c if (c-base[v]).dot(n)>1.4 else b0
    for _ in range(3): bmesh.ops.smooth_vert(bm,verts=[v for v in bm.verts if not v.is_boundary],factor=.4,use_axis_x=True,use_axis_y=True,use_axis_z=True)
    for f in bm.faces: f.smooth=True
    bm.to_mesh(ro.data); bm.free()
    m=bpy.data.materials.new('robe'); m.use_nodes=True; b=m.node_tree.nodes['Principled BSDF']; b.inputs['Base Color'].default_value=(.014,.014,.017,1); b.inputs['Roughness'].default_value=.72; m.use_backface_culling=False
    ro.data.materials.clear(); ro.data.materials.append(m)
    # white bands at the throat, in world space, facing -Y
    M=body.matrix_world; neck=arm.matrix_world@arm.pose.bones['Bip01 Neck'].head; R=ro.matrix_world
    pts=[R@v.co for v in ro.data.vertices]
    def front(x,z):
        near=[p.y for p in pts if abs(p.x-x)<.035 and abs(p.z-z)<.03]; return (min(near) if near else neck.y-.1)-.008
    vs=[];fs=[];uv=[]; seg=9
    for s in(-1,1):
        base_i=len(vs)
        for i in range(seg+1):
            t=i/seg; z=neck.z+.012-t*.17; cx=s*(.016+t*.016); w=.017+t*.006
            for k in(-1,0,1): x=cx+k*w; vs.append(Vector((x,front(x,z)-(.004 if k==0 else 0),z)))
        for i in range(seg):
            for k in(0,1): q=base_i+i*3+k; fs.append((q,q+1,q+4,q+3))
    base_i=len(vs); n=26; rad=[]
    import math
    for i in range(n+1):   # collar ring
        a=2*math.pi*i/n
        for h,r in((-.012,.071),(.028,.066)): vs.append(Vector((neck.x+math.sin(a)*r,neck.y-.004-math.cos(a)*r*1.08,neck.z+h+.018*(1-math.cos(a))*.5)))
    for i in range(n): q=base_i+i*2; fs.append((q,q+2,q+3,q+1))
    me=bpy.data.meshes.new('Bands'); me.from_pydata([M.inverted()@v for v in vs],[],fs); me.update()
    for p in me.polygons: p.use_smooth=True
    ob=bpy.data.objects.new('Bands',me); bpy.context.collection.objects.link(ob); ob.parent=body.parent; ob.matrix_parent_inverse=body.matrix_parent_inverse; ob.matrix_world=M
    g=ob.vertex_groups.new(name='Bip01 Neck'); g2=ob.vertex_groups.new(name='Bip01 Spine2')
    for i,v in enumerate(vs):
        k=max(0,min(1,(v.z-(neck.z-.05))/.06)); g.add([i],k,'REPLACE'); g2.add([i],1-k,'REPLACE')
    md=ob.modifiers.new('a','ARMATURE'); md.object=arm
    w=bpy.data.materials.new('bands'); w.use_nodes=True; q=w.node_tree.nodes['Principled BSDF']; q.inputs['Base Color'].default_value=(.62,.61,.57,1); q.inputs['Roughness'].default_value=.8; w.use_backface_culling=False; me.materials.append(w)
if __name__=='__main__':
    os.makedirs(WORK+'/raw',exist_ok=True)
    for n in (sys.argv[1:] or CAST): build(n,f'{WORK}/raw/{n}.glb',gallery=n.startswith('g') and n[1:].isdigit())
