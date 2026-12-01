"""Inside views of the organs (1 Dec 2026), from the HuBMAP CCF 3D Reference Object Library
(Visible Human male and female, CC BY 4.0, https://github.com/hubmapconsortium/ccf-3d-reference-object-library).

For each organ: keep the named inner parts, give each a natural colour (baked as vertex colours), cut the organ
open where a cut helps (the cut face is drawn solid in the app: extras.cut / extras.capcol), turn it so the useful
view faces the viewer, and store one node per part with extras {display_name, description, anatomy_kind, source}.
A second step (tools/inside_pins.py) adds extras.pin: a point on the part's visible surface in that front view.

    python3 tools/make_inside.py /path/to/ccf-3d-reference-object-library  out_dir
"""
import json, os, re, struct, sys
import numpy as np
import trimesh

SRC = 'HuBMAP CCF 3D Reference Organs (Visible Human), CC BY 4.0'

# (pattern on the mesh name without its VH_M_/VH_F_ prefix, display name, description, colour, cap colour or None)
ORG = {
 'kidney': dict(dim=0.5, files={'m': 'VH_Male/v1.2/VH_M_Kidney_L.glb', 'f': 'VH_Female/v1.2/VH_F_Kidney_L.glb'}, az=90, el=8, clip=('x', .03),
  parts=[(r'kidney_capsule', 'Kidney capsule', 'A thin tough layer around the kidney. Cut open here: the solid red under it is the cortex, where about a million tiny filters clean the blood.', '#7a2a22', '#9c3f35'),
         (r'renal_pyramid', 'Medullary pyramids', 'Cone-shaped parts of the inner kidney. Their tubes concentrate urine so the body keeps water.', '#5e1f1c', '#6a2420'),
         (r'renal_papilla', 'Renal papillae', 'The tips of the pyramids, where urine drips into the collecting cups.', '#d78f86', '#d78f86'),
         (r'renal_column', 'Renal columns', 'Strips of cortex between the pyramids; blood vessels run through them.', '#a64b40', '#a64b40'),
         (r'hilum', 'Renal pelvis and hilum', 'Urine collects in the pelvis and leaves through the ureter; the artery and vein enter here.', '#e2c27e', '#e2c27e')]),
 'heart': dict(dim=0.5, files={'m': 'VH_Male/v1.2/VH_M_Heart.glb', 'f': 'VH_Female/v1.2/VH_F_Heart.glb'}, az=0, el=8, clip=('z', 0),
  parts=[(r'aortic_valve', 'Aortic valve', 'Opens to let blood out of the left ventricle into the aorta, then shuts so it cannot flow back.', '#efd9a8', '#efd9a8'),
         (r'pulmonary_valve', 'Pulmonary valve', 'Lets blood leave the right ventricle for the lungs.', '#efd9a8', '#efd9a8'),
         (r'mitral_valve', 'Mitral valve', 'Two thin leaflets between the left atrium and left ventricle. Echo reports often comment on it.', '#efd9a8', '#efd9a8'),
         (r'tricuspid_valve', 'Tricuspid valve', 'Three leaflets between the right atrium and right ventricle.', '#efd9a8', '#efd9a8'),
         (r'left_ventricle', 'Left ventricle', 'The strongest chamber. It pumps blood to the whole body; the ejection fraction (EF) on an echo says how much it pushes out each beat.', '#8f2e28', '#a33a33'),
         (r'right_ventricle', 'Right ventricle', 'Pumps blood to the lungs to pick up oxygen.', '#8c2d27', '#a03a33'),
         (r'interventricular_septum', 'Septum', 'The muscle wall between the two ventricles. Echo reports measure its thickness.', '#7a2621', '#93332c'),
         (r'left_cardiac_atrium', 'Left atrium', 'Receives oxygen-rich blood from the lungs.', '#9a3a33', '#ad4740'),
         (r'right_cardiac_atrium', 'Right atrium', 'Receives blood returning from the body.', '#96362f', '#a9443c'),
         (r'papillary', 'Papillary muscles', 'Small muscles that hold the valve leaflets shut while the heart squeezes.', '#b5564b', '#b5564b')]),
 'liver': dict(dim=0.4, files={'m': 'VH_Male/v1.2/VH_M_Liver.glb', 'f': 'VH_Female/v1.2/VH_F_Liver.glb'}, az=0, el=10, clip=None,
  parts=[(r'caudate_lobe', 'Segment I (caudate lobe)', 'A small segment at the back, next to the main vein.', '#a8742a', None),
         (r'left_posterolateral', 'Segment II', 'Left lobe, upper outer part.', '#6a2418', None),
         (r'left_anterolateral', 'Segment III', 'Left lobe, lower outer part.', '#7c3020', None),
         (r'left_superi?omedial', 'Segment IVa', 'Left of the gallbladder line, upper part.', '#86361f', None),
         (r'left_inferomedial|quadrate', 'Segment IVb', 'Left of the gallbladder line, lower part (the quadrate lobe).', '#70281a', None),
         (r'right_anteroinferior', 'Segment V', 'Right lobe, lower front part, beside the gallbladder.', '#5e1e15', None),
         (r'right_posteroinferior', 'Segment VI', 'Right lobe, lower back part.', '#6a2318', None),
         (r'right_posterosuperior', 'Segment VII', 'Right lobe, upper back part, under the diaphragm.', '#622116', None),
         (r'right_anterosuperior', 'Segment VIII', 'Right lobe, upper front part, under the diaphragm.', '#74291b', None),
         (r'falciform|round_ligament', 'Falciform ligament', 'A fold that ties the liver to the front wall of the belly and marks the left and right lobes.', '#efe4c8', None)]),
 'lung': dict(dim=0.72, files={'m': 'VH_Male/v1.4/3d-vh-m-lung.glb', 'f': 'VH_Female/v1.2/VH_F_Lung.glb'}, az=0, el=5, clip=None,
  parts=[(r'right_apical_b', 'Right apical segment (S1)', 'The top of the right upper lobe.', '#d39088', None),
         (r'right_posterior_bronchop', 'Right posterior segment (S2)', 'Right upper lobe, back part.', '#c98078', None),
         (r'right_anterior_bronchop', 'Right anterior segment (S3)', 'Right upper lobe, front part.', '#d99a92', None),
         (r'right_lateral_bronchop', 'Right lateral segment (S4)', 'The outer half of the right middle lobe.', '#c47a73', None),
         (r'right_medial_bronchop', 'Right medial segment (S5)', 'The inner half of the right middle lobe.', '#cf8a82', None),
         (r'right_superior_bronchop', 'Right superior segment (S6)', 'Top of the right lower lobe, at the back.', '#bd7069', None),
         (r'right_medial_basal', 'Right medial basal segment (S7)', 'Right lower lobe, base, inner part.', '#c27870', None),
         (r'right_anterior_basal_bronchop', 'Right anterior basal segment (S8)', 'Right lower lobe, base, front part.', '#cc8780', None),
         (r'right_lateral_basal_bronchop', 'Right lateral basal segment (S9)', 'Right lower lobe, base, outer part.', '#b86a63', None),
         (r'right_posterior_basal(_bronchop)?', 'Right posterior basal segment (S10)', 'Right lower lobe, base, back part.', '#b3655e', None),
         (r'left_apical_b', 'Left apical segment', 'The top of the left upper lobe.', '#d39088', None),
         (r'left_posterior_bronchop', 'Left posterior segment', 'Left upper lobe, back part.', '#c98078', None),
         (r'left_anterior_bronchop', 'Left anterior segment (S3)', 'Left upper lobe, front part.', '#d99a92', None),
         (r'lingula_superior', 'Lingula, upper part (S4)', 'A tongue of the left upper lobe that lies against the heart.', '#c47a73', None),
         (r'lingula_inferior', 'Lingula, lower part (S5)', 'The lower part of the lingula.', '#cf8a82', None),
         (r'left_superior_bronchop', 'Left superior segment (S6)', 'Top of the left lower lobe, at the back.', '#bd7069', None),
         (r'left_(anterior|medial)_basal_bronchop', 'Left anteromedial basal segment (S7-8)', 'Left lower lobe, base, front and inner part.', '#cc8780', None),
         (r'left_lateral_basal_bronchop', 'Left lateral basal segment (S9)', 'Left lower lobe, base, outer part.', '#b86a63', None),
         (r'left_pos(te|et)rior_basal', 'Left posterior basal segment (S10)', 'Left lower lobe, base, back part.', '#b3655e', None)]),
 'eye': dict(dim=0.55, files={'m': 'VH_Male/v1.2/VH_M_Eye_L.glb', 'f': 'VH_Female/v1.2/VH_F_Eye_L.glb'}, az=62, el=5, clip=('x', 0),
  parts=[(r'^sclera', 'Sclera', 'The white of the eye: a tough outer wall that keeps the eyeball’s shape.', '#efe9df', '#f4efe6'),
         (r'^cornea', 'Cornea', 'The clear front window. It does most of the focusing.', '#a9cde3', '#c4dcea'),
         (r'^iris', 'Iris', 'The coloured ring. Its muscles make the pupil smaller or larger.', '#4e7393', '#4e7393'),
         (r'^lens', 'Lens', 'Changes shape to focus near or far. When it turns cloudy, that is a cataract.', '#ead9a0', '#efe0ac'),
         (r'^retina|ora_serrata', 'Retina', 'The light-sensing layer at the back. Diabetes can damage its small vessels: the yearly retina check looks for this.', '#c9574c', '#c9574c'),
         (r'macula', 'Macula', 'The centre of the retina, for sharp reading vision.', '#c9a23a', '#c9a23a'),
         (r'fovea', 'Fovea', 'The tiny pit in the middle of the macula with the sharpest vision.', '#7d4f15', '#7d4f15'),
         (r'optic_disc', 'Optic disc', 'Where the optic nerve leaves the eye. A glaucoma check looks at its shape.', '#f2e4a6', '#f2e4a6'),
         (r'optic_choroid', 'Choroid', 'A layer of blood vessels that feeds the retina.', '#6b2420', '#6b2420'),
         (r'ciliary', 'Ciliary body', 'Holds the lens and makes the clear fluid at the front of the eye.', '#8e4a3c', '#8e4a3c'),
         (r'suspensory', 'Lens ligaments', 'Fine fibres that hold the lens in place.', '#ddd0b2', None)]),
 'placenta': dict(dim=0.55, files={'f': 'VH_Female/v1.2/VH_F_Placenta.glb'}, az=20, el=40, clip=None,
  parts=[(r'basal_plate', 'Maternal side', 'The side attached to the wall of the womb, where the mother’s blood flows.', '#7d2b2b', None),
         (r'chorionic_plate', 'Fetal side', 'The side that faces the baby, covered by the membranes.', '#9c4045', None),
         (r'placenta_vessels', 'Placental vessels', 'The baby’s vessels branch across the placenta to take up oxygen and food.', '#3f4fa0', None),
         (r'umbilical_cord', 'Umbilical cord', 'Links the baby to the placenta. It holds two arteries and one vein.', '#d9d2c4', None),
         (r'umbilical_artery', 'Umbilical arteries', 'Carry the baby’s used blood to the placenta. Doppler scans check their flow.', '#b8302b', None),
         (r'umbilical_vein', 'Umbilical vein', 'Brings oxygen-rich blood from the placenta to the baby.', '#36459e', None)]),
}
KIND = {'heart': 'Heart', 'kidney': 'Kidney', 'liver': 'Liver', 'lung': 'Lung', 'eye': 'Eye', 'placenta': 'Placenta'}


def srgb(h):
    c = np.array([int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)])
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def load_parts(path):
    sc = trimesh.load(path, force='scene', process=False)
    out = []
    for node in sc.graph.nodes_geometry:
        T, g = sc.graph[node]
        m = sc.geometry[g].copy()
        m.apply_transform(T)
        nm = re.sub(r'^vh_[mf]_', '', node.lower())
        out.append((nm, m))
    return out


def clip_tris(V, N, F, axis, cval):
    """keep the side with coordinate <= cval; triangles that cross the plane are cut exactly"""
    a = 'xyz'.index(axis)
    d = V[F][:, :, a] - cval               # >0 means outside
    inside = (d <= 0).all(1); cross = ~inside & (d <= 0).any(1)
    V2, N2, F2 = list(V), list(N), [f for f in F[inside]]
    for t in np.where(cross)[0]:
        poly = []
        idx = F[t]
        for k in range(3):
            i, j = idx[k], idx[(k + 1) % 3]
            di, dj = V[i][a] - cval, V[j][a] - cval
            if di <= 0: poly.append(i)
            if (di <= 0) != (dj <= 0):
                s = di / (di - dj)
                V2.append(V[i] + s * (V[j] - V[i]))
                n = N[i] + s * (N[j] - N[i]); N2.append(n / (np.linalg.norm(n) + 1e-12))
                poly.append(len(V2) - 1)
        for k in range(1, len(poly) - 1):
            F2.append([poly[0], poly[k], poly[k + 1]])
    return np.array(V2), np.array(N2), np.array(F2, dtype=np.int64).reshape(-1, 3)


def rot(az, el):
    y, x = np.radians(-az), np.radians(el)
    Ry = np.array([[np.cos(y), 0, np.sin(y)], [0, 1, 0], [-np.sin(y), 0, np.cos(y)]])
    Rx = np.array([[1, 0, 0], [0, np.cos(x), -np.sin(x)], [0, np.sin(x), np.cos(x)]])
    return Rx @ Ry


def build(ccf, organ, sex, out):
    S = ORG[organ]
    raw = load_parts(os.path.join(ccf, S['files'][sex]))
    groups = {}
    for nm, m in raw:
        for spec in S['parts']:
            if re.search(spec[0], nm):
                groups.setdefault(spec[1], (spec, []))[1].append(m)
                break
    allv = np.concatenate([m.vertices for _, (s, ms) in groups.items() for m in ms])
    c = (allv.min(0) + allv.max(0)) / 2
    size = (allv.max(0) - allv.min(0)).max()
    R = rot(S['az'], S['el'])
    k = 0.3 / size
    nodes, meshes, acc, views, mats, bins = [], [], [], [], [], bytearray()

    def view(b, t):
        nonlocal bins
        o = len(bins); bins += b; bins += b'\0' * ((-len(bins)) % 4)
        views.append({'buffer': 0, 'byteOffset': o, 'byteLength': len(b), 'target': t}); return len(views) - 1
    for name, (spec, ms) in groups.items():
        Vs, Ns, Fs, off = [], [], [], 0
        for m in ms:
            V = np.asarray(m.vertices, np.float64); F = np.asarray(m.faces, np.int64)
            N = np.asarray(m.vertex_normals, np.float64)
            if S['clip']:
                ax, frac = S['clip']; a = 'xyz'.index(ax)
                V, N, F = clip_tris(V, N, F, ax, c[a] + frac * size)
            if not len(F): continue
            Vs.append(V); Ns.append(N); Fs.append(F + off); off += len(V)
        if not Vs: continue
        V = (np.concatenate(Vs) - c) @ R.T * k; N = np.concatenate(Ns) @ R.T; F = np.concatenate(Fs)
        used = np.unique(F); remap = np.full(len(V), -1); remap[used] = np.arange(len(used)); V, N, F = V[used], N[used], remap[F]
        V = V.astype(np.float32); N = (N / (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)).astype(np.float32)
        lin = srgb(spec[3])
        # the app's studio light (HDRI + key light + sheen) brightens plain colours a lot: tissue is dimmed to read
        # like the textured outer models; pale parts (sclera, lens, valves, ligaments, cord) only a little
        lum = lin @ np.array([.2126, .7152, .0722])
        lin = lin * (S['dim'] if lum < .35 else .85)
        C = np.tile(lin.astype(np.float32), (len(V), 1)); I = F.astype(np.uint32).ravel()
        a0 = len(acc)
        acc += [{'bufferView': view(V.tobytes(), 34962), 'componentType': 5126, 'count': len(V), 'type': 'VEC3', 'min': V.min(0).tolist(), 'max': V.max(0).tolist()},
                {'bufferView': view(N.tobytes(), 34962), 'componentType': 5126, 'count': len(N), 'type': 'VEC3'},
                {'bufferView': view(C.tobytes(), 34962), 'componentType': 5126, 'count': len(C), 'type': 'VEC3'},
                {'bufferView': view(I.tobytes(), 34963), 'componentType': 5125, 'count': len(I), 'type': 'SCALAR'}]
        mats.append({'name': f'm{len(mats)}', 'pbrMetallicRoughness': {'baseColorFactor': [1, 1, 1, 1], 'metallicFactor': 0, 'roughnessFactor': .5},
                     'doubleSided': bool(S['clip'])})
        meshes.append({'name': name, 'primitives': [{'attributes': {'POSITION': a0, 'NORMAL': a0 + 1, 'COLOR_0': a0 + 2}, 'indices': a0 + 3, 'material': len(mats) - 1}]})
        nodes.append({'mesh': len(meshes) - 1, 'name': name})
        ex = {'anatomy_kind': KIND[organ], 'display_name': name, 'description': spec[2], 'system': '', 'source': SRC}
        if S['clip'] and spec[4]: ex['cut'] = 1; ex['capcol'] = spec[4]
        nodes.append({'name': name.replace(' ', '_'), 'children': [len(nodes) - 1], 'extras': ex})
    nodes.append({'name': f'in-{organ}', 'children': [i for i, n in enumerate(nodes) if 'extras' in n], 'extras': {'metres_per_unit': 1 / k}})
    gl = {'asset': {'version': '2.0', 'generator': 'Urban Health make_inside.py'}, 'scene': 0, 'scenes': [{'nodes': [len(nodes) - 1]}],
          'nodes': nodes, 'meshes': meshes, 'materials': mats, 'accessors': acc, 'bufferViews': views, 'buffers': [{'byteLength': len(bins)}]}
    write_glb(gl, bytes(bins), out)
    print(os.path.basename(out), len(groups), 'parts', sorted(groups), round(os.path.getsize(out) / 1e6, 2), 'MB')


def write_glb(gl, bins, out):
    js = json.dumps(gl, separators=(',', ':')).encode(); js += b' ' * ((-len(js)) % 4)
    open(out, 'wb').write(struct.pack('<III', 0x46546C67, 2, 28 + len(js) + len(bins)) + struct.pack('<II', len(js), 0x4E4F534A) + js + struct.pack('<II', len(bins), 0x004E4942) + bins)


if __name__ == '__main__':
    ccf, od = sys.argv[1], sys.argv[2]
    os.makedirs(od, exist_ok=True)
    for organ, S in ORG.items():
        for sex in S['files']:
            build(ccf, organ, sex, os.path.join(od, f'in-{organ}{"-f" if sex == "f" else ""}.raw.glb'))
