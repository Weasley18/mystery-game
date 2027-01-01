"""Bakes light into a second UV set: python bake.py SIZE SAMPLES lamp,window"""
import bpy,os,sys,time,numpy as np; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
WORK=os.path.abspath(os.environ.get('STAGE_WORK','stage-work'))
SZ=int(sys.argv[1]); SPP=int(sys.argv[2]); groups=sys.argv[3].split(',')
bpy.ops.wm.open_mainfile(filepath=WORK+'/room.blend')
from light import *
D=bpy.data
if not os.path.exists(WORK+'/room_uv.blend'):
    objs=[o for o in D.objects if o.type=='MESH' and o.name not in('window','emit','glass')]
    for o in objs: o.select_set(True)
    bpy.context.view_layer.objects.active=D.objects['wood']; bpy.ops.object.join(); R=bpy.context.view_layer.objects.active; R.name='Room'
    lm=R.data.uv_layers.new(name='LM'); R.data.uv_layers.active=lm; lm.active_render=True
    bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT'); t=time.time()
    bpy.ops.uv.smart_project(angle_limit=math.radians(60),island_margin=.0006,area_weight=0,correct_aspect=True,scale_to_bounds=False); print('uv',time.time()-t)
    bpy.ops.object.mode_set(mode='OBJECT'); bpy.ops.wm.save_as_mainfile(filepath=WORK+'/room_uv.blend')
for g in groups:
    bpy.ops.wm.open_mainfile(filepath=WORK+'/room_uv.blend'); D=bpy.data; setup(g); s=bpy.context.scene
    R=D.objects['Room']; bpy.context.view_layer.objects.active=R
    for o in bpy.context.selected_objects: o.select_set(False)
    R.select_set(True); R.data.uv_layers.active=R.data.uv_layers['LM']
    im=D.images.new('lm',SZ,SZ,float_buffer=True,is_data=True)
    for sl in R.material_slots:
        nt=sl.material.node_tree; n=nt.nodes.new('ShaderNodeTexImage'); n.image=im; nt.nodes.active=n
    s.cycles.samples=SPP; s.cycles.use_denoising=False; s.cycles.max_bounces=6; s.cycles.diffuse_bounces=5; s.cycles.sample_clamp_indirect=6
    s.render.bake.use_pass_direct=True; s.render.bake.use_pass_indirect=True; s.render.bake.use_pass_color=False; s.render.bake.margin=6; s.render.bake.margin_type='EXTEND'
    t=time.time(); bpy.ops.object.bake(type='DIFFUSE'); a=np.array(im.pixels[:],'f').reshape(SZ,SZ,4); np.save(f'{WORK}/lm_{g}.npy',a[...,:3].mean(2)); print(g,time.time()-t,np.percentile(a[...,:3],[1,25,50,75,95,99,99.9]),flush=True)
