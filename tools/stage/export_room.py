"""Exports the unwrapped courtroom for optimize.mjs."""
import bpy,os
WORK=os.path.abspath(os.environ.get('STAGE_WORK','stage-work')); os.makedirs(WORK+'/raw',exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=WORK+'/room_uv.blend')
for o in list(bpy.data.objects):
    if o.type!='MESH': bpy.data.objects.remove(o)
R=bpy.data.objects['Room']; print([u.name for u in R.data.uv_layers],[s.material.name for s in R.material_slots])
R.data.uv_layers['UVMap'].active_render=True
bpy.ops.export_scene.gltf(filepath=WORK+'/raw/room.glb',export_format='GLB',export_animations=False,export_yup=True,export_materials='EXPORT',export_texcoords=True,export_normals=True,export_attributes=False)
