"""Lamps and windows, set up separately so each can be baked into its own layer."""
import bpy,json,math,os,sys
WORK=os.path.abspath(os.environ.get('STAGE_WORK','stage-work'))
from mathutils import Vector
LJ=json.load(open(WORK+'/lights.json'))
ALB={'wood':(.17,.085,.045),'wood2':(.14,.07,.038),'wood3':(.24,.115,.055),'floor':(.2,.12,.07),'carpet':(.12,.03,.03),'plaster':(.42,.36,.28),'curtain':(.22,.018,.02),'leather':(.05,.03,.024),'brass':(.5,.36,.14),'blind':(.5,.42,.32),'paper':(.75,.7,.6),'book1':(.13,.05,.03),'book2':(.04,.08,.06),'book3':(.1,.1,.14),'felt':(.03,.07,.05),'shade':(.05,.18,.09),'glass':(.5,.5,.5),'window':(0,0,0),'emit':(0,0,0)}
def setup(group):
    sc=bpy.context.scene; sc.render.engine='CYCLES'; sc.cycles.device='CPU'
    for m in bpy.data.materials:
        nt=m.node_tree; nt.nodes.clear(); o=nt.nodes.new('ShaderNodeOutputMaterial'); d=nt.nodes.new('ShaderNodeBsdfDiffuse'); d.inputs[0].default_value=(*ALB[m.name],1); nt.links.new(d.outputs[0],o.inputs[0])
    w=bpy.data.worlds.new('w'); sc.world=w; w.node_tree.nodes['Background'].inputs[0].default_value=(0,0,0,1); w.node_tree.nodes['Background'].inputs[1].default_value=0
    for n in('emit','window'): 
        if n in bpy.data.objects: bpy.data.objects[n].hide_render=True
    def lt(kind,loc,e,size=.1,col=(1,1,1),rot=None,sy=None,spread=None):
        l=bpy.data.lights.new('l',kind); l.energy=e; l.color=col; o=bpy.data.objects.new('l',l); bpy.context.collection.objects.link(o); o.location=loc
        if kind=='AREA': l.shape='RECTANGLE'; l.size=size; l.size_y=sy or size; 
        elif kind=='SPOT': l.spot_size=spread or 2; l.shadow_soft_size=size; l.spot_blend=.6
        elif kind=='POINT': l.shadow_soft_size=size
        if spread and kind=='AREA': l.spread=spread
        if rot is not None: o.rotation_euler=rot
        return o
    warm=(1,.62,.3) if group=='preview' else (1,1,1); cool=(.75,.86,1) if group=='preview' else (1,1,1)
    if group in('lamp','preview'):
        for x,y,z,r in LJ['globes']: lt('POINT',(x,y,z),34 if r>.1 else 20,r*.9,warm)
        for x,y,z,k in LJ['desk']: lt('AREA',(x,y,z+.02),7,.24,warm,rot=(0,0,0),sy=.06)
        # fills hidden in the ceiling: bench, well, dock, jury rail
        for p,t,e,a in(((0,3.5,6.2),(0,7.9,1.4),420,.75),((-2.2,-.5,6.2),(-1.9,1.9,.8),380,.7),((2.2,-.5,6.2),(1.9,1.9,.8),380,.7),((3.2,1.5,6.2),(4.35,5.3,1),300,.6),((-3,2,6.2),(-4.35,5.6,1),170,.6)):
            o=lt('SPOT',p,e,.25,warm,spread=a); o.rotation_euler=(Vector(t)-Vector(p)).to_track_quat('-Z','Y').to_euler()
    if group in('window','preview'):
        for x,y,z,w,h in LJ['wins']:
            lt('AREA',(x-.35,y,z+h/2),260,w,cool,rot=(0,math.radians(-90),0) if False else (0,math.radians(90),math.radians(180)),sy=h)
            o=lt('AREA',(x-3.4,y+1.5,z+h/2+2.9),2600,1.2,cool,sy=1.6,spread=math.radians(16)); o.rotation_euler=(Vector((x+3.6,y-1.6,.2))-o.location).to_track_quat('-Z','Y').to_euler()
def cam(loc,tgt,lens=24,res=(960,540)):
    c=bpy.data.cameras.new('c'); c.lens=lens; o=bpy.data.objects.new('c',c); bpy.context.collection.objects.link(o); o.location=loc; o.rotation_euler=(Vector(tgt)-Vector(loc)).to_track_quat('-Z','Y').to_euler(); s=bpy.context.scene; s.camera=o; s.render.resolution_x,s.render.resolution_y=res
