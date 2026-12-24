"""Tek kare Blender (Cycles) görüntüsü; önizlemeyle aynı kamera ve ağ (CV-10).

    /opt/homebrew/bin/blender -b --factory-startup -P \
        tools/cad_kabul/render_blender.py -- <ağ.npz> <çıktı.png> <görünüm>
        [örnek sayısı] [ölçek yüzdesi]

Blender 5.3.1 ile denendi. Süre sınırını çağıran koyar (``timeout 300``);
yüklü makinede GPU kuyruğu uzar. Geometri burada üretilmez: ağ STEP'ten gelir.
Tohum sabittir. HDRI Blender'ın kendi stüdyo ışığıdır.
"""

import glob
import json
import os
import sys
import time

import bmesh
import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gorunum import FIT, H, VIEWS, W, look  # noqa: E402

A = sys.argv[sys.argv.index('--') + 1:]
NPZ, PNG, VIEW = A[:3]
SAMPLES = int(A[3]) if len(A) > 3 else 48
SCALE = int(A[4]) if len(A) > 4 else 100
MM = 1e-3


def lin(hexa):
    q = [int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
            for v in q] + [1.0]


def material(ad, renk, metal, puruz, kapak=False):
    m = bpy.data.materials.get(ad)
    if m:
        return m
    m = bpy.data.materials.new(ad)
    m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value = lin(renk)
    b.inputs['Metallic'].default_value = 0.0 if kapak else metal
    b.inputs['Roughness'].default_value = .65 if kapak else puruz
    return m


t0 = time.time()
bpy.ops.wm.read_factory_settings(use_empty=True)
d = dict(np.load(NPZ))
bilgi = json.loads(str(d['bilgi']))
tur, yon, kadraj, _tr, _en = VIEWS[VIEW]
anahtar = 'tam' if tur == 'patlak' else tur
hepsi = []
for i, p in enumerate(bilgi['parts']):
    v, t, k = (d[f'{i}_{anahtar}_{s}'] for s in 'vtk')
    if not len(t) or (kadraj == 'plaka' and p['role'] != 'injector_plate'):
        continue
    v = v.astype(float) + (np.array(p['offset']) if tur == 'patlak' else 0.)
    hepsi.append(v)
    me = bpy.data.meshes.new(p['leaf'])
    me.from_pydata((v * MM).tolist(), [], t.tolist())
    renk, metal, puruz = look(p)
    me.materials.append(material(renk + str(metal), renk, metal, puruz))
    me.materials.append(material(renk + 'k', renk, metal, puruz, True))
    me.polygons.foreach_set('material_index', k.astype(np.int32))
    me.validate()
    # OCC ağı yüz yüz ayrı noktalıdır; birleşmeden yumuşak gölge olmaz.
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-7)
    bm.to_mesh(me)
    bm.free()
    me.shade_smooth()
    me.set_sharp_from_angle(angle=0.4)
    bpy.context.scene.collection.objects.link(bpy.data.objects.new(
        p['leaf'], me))
n = np.concatenate(hepsi)
yon = np.array(yon) / np.linalg.norm(yon)
sag = np.cross([0., 1., 0.], yon)
sag /= np.linalg.norm(sag)
ust = np.cross(yon, sag)
if kadraj == 'kafa':
    x0, x1 = n[:, 0].min(), n[:, 0].max()
    r = np.abs(n[:, 1]).max()
    x1 = min(x0 + max(.30 * (x1 - x0), 1.6 * r), x1)
    n = np.array([[a, b, 0.] for a in (x0, x1) for b in (-r, r)])
a, b = n @ sag, n @ ust
en = max(np.ptp(a), np.ptp(b) * W / H) / FIT * MM
o = (sag * (a.max() + a.min()) / 2 + ust * (b.max() + b.min()) / 2
     + yon * ((n @ yon).max())) * MM
kam = bpy.data.cameras.new('kam')
kam.type = 'ORTHO'
kam.ortho_scale = en
kam.clip_end = 100
ko = bpy.data.objects.new('kam', kam)
from mathutils import Matrix  # noqa: E402
R = Matrix([[sag[i], ust[i], yon[i]] for i in range(3)]).to_4x4()
R.translation = (o + yon * 5).tolist()
ko.matrix_world = R
sc = bpy.context.scene
sc.collection.objects.link(ko)
sc.camera = ko
w = bpy.data.worlds.new('w')
sc.world = w
w.use_nodes = True
nt = w.node_tree
bg = nt.nodes['Background']
hdr = glob.glob(os.path.join(os.path.dirname(bpy.app.binary_path), '..',
                             'Resources', '*', 'datafiles', 'studiolights',
                             'world', 'studio.exr'))
if hdr:
    e = nt.nodes.new('ShaderNodeTexEnvironment')
    e.image = bpy.data.images.load(hdr[0])
    nt.links.new(e.outputs['Color'], bg.inputs['Color'])
    bg.inputs['Strength'].default_value = 1.1
    kb = nt.nodes.new('ShaderNodeBackground')
    kb.inputs['Color'].default_value = (.93, .94, .96, 1)
    yl = nt.nodes.new('ShaderNodeLightPath')
    mx = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(yl.outputs['Is Camera Ray'], mx.inputs['Fac'])
    nt.links.new(bg.outputs[0], mx.inputs[1])
    nt.links.new(kb.outputs[0], mx.inputs[2])
    nt.links.new(mx.outputs[0], nt.nodes['World Output'].inputs['Surface'])
g = bpy.data.lights.new('gunes', 'SUN')
g.energy = 2.0
g.angle = .2
go = bpy.data.objects.new('gunes', g)
go.rotation_euler = (-.9, .35, 0)
sc.collection.objects.link(go)
sc.render.engine = 'CYCLES'
pr = bpy.context.preferences.addons['cycles'].preferences
try:
    pr.compute_device_type = 'METAL'
    pr.get_devices()
    for q in pr.devices:
        q.use = q.type == 'METAL'
    sc.cycles.device = 'GPU'
except Exception as h:                                  # GPU yok: CPU
    print('GPU yok', h)
sc.render.threads_mode = 'FIXED'
sc.render.threads = 2
sc.cycles.samples = SAMPLES
sc.cycles.seed = 0
sc.cycles.use_denoising = True
sc.view_settings.view_transform = 'Standard'
sc.render.resolution_x, sc.render.resolution_y = W, H
sc.render.resolution_percentage = SCALE
sc.render.filepath = os.path.abspath(PNG)
print('KURULUM', round(time.time() - t0, 1), 's', flush=True)
bpy.ops.render.render(write_still=True)
print('BITTI', round(time.time() - t0, 1), 's', bpy.app.version_string,
      flush=True)
