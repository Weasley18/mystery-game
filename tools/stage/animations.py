"""Packs mocap clips into anims.json + anims.bin: 16-bit rotations at 20 fps, then hip positions."""
import bpy,sys,os,json,struct,numpy as np
A=os.environ['ROCKETBOX']+'/Assets/Animations/all_animations_max_motextr_static/'
WORK=os.path.abspath(os.environ.get('STAGE_WORK','stage-work')); OUT=os.environ.get('STAGE_OUT','frontend/public/stage')
# name: (file, start_s, len_s)
CL={
'talk_measured':('m_gestic_talk_neutral_01',1,14),'talk_measured2':('f_gestic_talk_neutral_02',1,14),
'talk_confident':('f_gestic_talk_self-assured_01',1,14),'talk_confident2':('f_gestic_talk_self-assured_02',1,12),
'talk_indignant':('f_gestic_talk_angry_01',1,16),'talk_scornful':('m_gestic_talk_cool',1,12),
'talk_grave':('m_gestic_talk_sad_01',1,14),'talk_urgent':('m_gestic_talk_excited_01',1,14),
'talk_sympathetic':('m_gestic_talk_relaxed_01',1,14),'talk_hushed':('f_gestic_talk_relaxed_02',1,12),
'talk_triumphant':('f_gestic_talk_excited_02',1,12),'talk_rattled':('f_gestic_talk_nervous_01',1,14),
'listen':('m_gestic_listen_neutral_01',0,12),'listen2':('f_gestic_listen_neutral_02',0,12),
'listen_deny':('m_gestic_listen_deny_02',0,6),'listen_accept':('m_gestic_listen_accept_02',0,6),'thinking':('m_gestic_thoughtful_01',0,8),
'idle_m':('m_idle_neutral_01',0,12),'idle_f':('f_idle_neutral_02',0,12),'idle_nervous':('f_idle_nervous_01',0,14),'idle_nervous_m':('m_idle_nervous_01',0,14),
'sit_judge':('m_sit_table_idle_neutral_01',0,14),'sit_think':('m_sit_table_gestic_thoughtful',0,8),
'sit_a':('m_sit_chair_idle_neutral_01',0,12),'sit_b':('f_sit_chair_idle_neutral_01',0,12),'sit_c':('f_sit_chair_idle_look_around',0,10),
}
def one(n,f,s,l):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=A+f+'.max.fbx')
    arm=next(o for o in bpy.data.objects if o.type=='ARMATURE')
    for o in list(bpy.data.objects):
        if o is not arm: bpy.data.objects.remove(o)
    end=arm.animation_data.action.frame_range[1]; sc=bpy.context.scene; sc.frame_start=int(1+s*30); sc.frame_end=int(min(end,1+(s+l)*30))
    p=f'{WORK}/raw/a_{n}.glb'
    bpy.ops.export_scene.gltf(filepath=p,export_format='GLB',export_animations=True,export_animation_mode='ACTIVE_ACTIONS',export_force_sampling=True,export_frame_range=True,export_skins=True,export_yup=True,export_optimize_animation_size=False)
    b=open(p,'rb').read(); jl=struct.unpack('<I',b[12:16])[0]; J=json.loads(b[20:20+jl]); B=b[20+jl+8:]
    def acc(i):
        a=J['accessors'][i]; v=J['bufferViews'][a['bufferView']]; c={'SCALAR':1,'VEC3':3,'VEC4':4}[a['type']]
        return np.frombuffer(B,'<f4',a['count']*c,v.get('byteOffset',0)+a.get('byteOffset',0)).reshape(-1,c)
    an=J['animations'][0]; out={}
    for ch in an['channels']:
        nm=J['nodes'][ch['target']['node']]['name']; pth=ch['target']['path']; sm=an['samplers'][ch['sampler']]
        out[(nm,pth)]=(acc(sm['input'])[:,0],acc(sm['output']))
    return out,J
if __name__=='__main__':
    os.makedirs(WORK+'/raw',exist_ok=True); FPS=20; blob=bytearray(); H={'fps':FPS,'clips':{}}
    face=('Eye','Jaw','Lip','Tongue','Mouth','Masseter','Caninus','Cheek','brow','Nose','Nub')
    bones=None
    for n,(f,s,l) in CL.items():
        o,J=one(n,f,s,l)
        q={k[0]:v for k,v in o.items() if k[1]=='rotation' and k[0].startswith('Bip01') and 'Foot' + 'steps' not in k[0] and not any(x.lower() in k[0].lower() for x in face)}
        if bones is None: bones=sorted(q); H['bones']=bones; print(len(bones),bones)
        t=next(iter(q.values()))[0]; t0=t[0]; T=np.arange(0,t[-1]-t0,1/FPS); 
        idx=np.searchsorted(t-t0,T).clip(0,len(t)-1); R=[]
        miss=[b for b in bones if b not in q]
        if miss: print(n,'missing',miss)
        for b in bones:
            v=q[b][1][idx].copy()
            for i in range(1,len(v)):
                if (v[i]*v[i-1]).sum()<0: v[i]*=-1
            R.append(v)
        R=np.stack(R,1); P=o[('Bip01','translation')][1][idx]
        H['clips'][n]={'frames':len(T),'offset':len(blob),'hip':[round(float(x),3) for x in P[0]]}
        blob+=(R*32767).round().astype('<i2').tobytes(); 
        while len(blob)%4: blob+=b'\0'
        blob+=P.astype('<f4').tobytes(); print(n,len(T),P[0].round(1),P.std(0).round(1),flush=True)
    open(OUT+'/anims.bin','wb').write(blob); json.dump(H,open(OUT+'/anims.json','w'),separators=(',',':')); print(len(blob))
