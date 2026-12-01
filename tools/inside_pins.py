"""Step 2 of the inside views: for every part, find the point the viewer sees first in the opening (front) view and
store it as extras.pin, so each label's dot sits on its own part (a colour-ID render: each part drawn in its own flat
colour; the pin is the pixel deepest inside the part's largest visible patch, then a ray from the camera finds the
3D point). Then compress with gltfpack (meshopt) into web/a/in-<organ>.<hash>.glb.

    python3 tools/inside_pins.py raw_dir web/a      (needs tools/inside_render.html served as http://127.0.0.1:8765/dental/render.html, with the HuBMAP raw files under /insd/)
"""
import asyncio, re, glob, hashlib, json, os, struct, subprocess, sys
import numpy as np
from PIL import Image
from scipy import ndimage
from playwright.async_api import async_playwright
W = H = 900


def read_glb(p):
    b = open(p, 'rb').read(); n = struct.unpack('<I', b[12:16])[0]
    j = json.loads(b[20:20 + n]); bl = struct.unpack('<I', b[20 + n:24 + n])[0]
    return j, b[28 + n:28 + n + bl]


def write_glb(gl, bins, out):
    js = json.dumps(gl, separators=(',', ':')).encode(); js += b' ' * ((-len(js)) % 4)
    open(out, 'wb').write(struct.pack('<III', 0x46546C67, 2, 28 + len(js) + len(bins)) + struct.pack('<II', len(js), 0x4E4F534A) + js + struct.pack('<II', len(bins), 0x004E4942) + bins)


async def pins(page, url):
    await page.goto(f'http://127.0.0.1:8765/dental/render.html?src={url}&el=0&d=2.2&idpass=1&w={W}&h={H}')
    await page.wait_for_function('window.uhReady', timeout=90000)
    idm = await page.evaluate('window.uhIdMap')
    await (await page.query_selector('canvas')).screenshot(path='/tmp/pin_id.png', omit_background=True)
    a = np.array(Image.open('/tmp/pin_id.png').convert('RGBA')).astype(int)
    out = {}
    for name, c in idm.items():
        mask = (abs(a[..., 0] - c[0]) <= 1) & (abs(a[..., 1] - c[1]) <= 1) & (abs(a[..., 2] - c[2]) <= 1) & (a[..., 3] > 250)
        mask[0, :] = mask[-1, :] = mask[:, 0] = mask[:, -1] = False
        if mask.sum() < 30: continue
        lab, nl = ndimage.label(mask); sizes = ndimage.sum(mask, lab, range(1, nl + 1)); big = lab == (1 + int(np.argmax(sizes)))
        dt = ndimage.distance_transform_edt(big); y, x = np.unravel_index(np.argmax(dt), dt.shape)
        h = await page.evaluate(f'window.uhHit({x}+.5,{y}+.5)')
        if h and h[3] == name: out[re.sub(r'_\d+$', '', name)] = [round(v, 5) for v in h[:3]]   # three.js names: spaces to _, a _1 suffix
    return out


async def main(raw_dir, out_dir):
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': W, 'height': H})
        for raw in sorted(glob.glob(os.path.join(raw_dir, 'in-*.raw.glb'))):
            stem = os.path.basename(raw)[:-8]
            P = await pins(pg, '/insd/' + os.path.basename(raw))
            gl, bins = read_glb(raw)
            for n in gl['nodes']:
                ex = n.get('extras')
                if ex and ex.get('display_name', '').replace(' ', '_') in P: ex['pin'] = P[ex['display_name'].replace(' ', '_')]
            pinned = os.path.join(raw_dir, stem + '.pin.glb'); write_glb(gl, bins, pinned)
            tmp = os.path.join(raw_dir, stem + '.tmp.glb')
            subprocess.run(['gltfpack', '-i', pinned, '-o', tmp, '-cc', '-kn', '-km', '-ke', '-vc', '12', '-vp', '16'], check=True, capture_output=True)
            hsh = hashlib.sha256(open(tmp, 'rb').read()).hexdigest()[:8]
            for old in glob.glob(os.path.join(out_dir, stem + '.*.glb')): os.remove(old)
            final = os.path.join(out_dir, f'{stem}.{hsh}.glb'); os.replace(tmp, final)
            print(os.path.basename(final), round(os.path.getsize(final) / 1e6, 2), 'MB', 'pins:', sorted(P))
        await b.close()

asyncio.run(main(*sys.argv[1:3]))
