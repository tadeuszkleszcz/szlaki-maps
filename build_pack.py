"""Stage 2: merge extracts, add elevation, write per-cell trail files into the watch app's assets.
Usage: python build_pack.py out_assets_dir dem_cache_dir a.pickle b.pickle ...
Format is mirrored by wear/.../data/CellCodec.kt."""
import sys, os, io, gzip, math, pickle, collections, urllib.request
from array import array
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PIL import Image

NEAR = 200          # raster step (1e-5 deg) used for "path lies next to a marked trail"
CELL = 10000        # 0.1 deg
COLOURS = ['red', 'blue', 'green', 'yellow', 'black', 'white', 'orange', 'purple', 'brown', 'gray']


def colour(c):
    c = {'violet': 'purple', 'grey': 'gray', '#ff0000': 'red', '#0000ff': 'blue', '#ffff00': 'yellow',
         '#008000': 'green', '#00ff00': 'green', '#000000': 'black'}.get(c, c)
    return COLOURS.index(c) if c in COLOURS else 9


class Out(bytearray):
    def u(self, v):
        while v > 127:
            self.append(v & 127 | 128); v >>= 7
        self.append(v)

    def z(self, v): self.u(v * 2 if v >= 0 else -v * 2 - 1)

    def s(self, t):
        b = t.encode(); self.u(len(b)); self.extend(b)


def elevations(lat, lon, cache):
    """Bilinear sample of the AWS terrarium DEM; z12 in the southern mountains, z10 in the lowlands."""
    res = np.zeros(len(lat), np.float32)
    for z, mask in ((12, lat < 51.2), (10, lat >= 51.2)):
        idx = np.nonzero(mask)[0]
        if not len(idx): continue
        n = 256 << z
        x = (lon[idx] + 180) / 360 * n - .5
        r = np.radians(lat[idx])
        y = (1 - np.log(np.tan(r) + 1 / np.cos(r)) / math.pi) / 2 * n - .5
        key = (y // 256).astype(np.int64) * (1 << z) + (x // 256).astype(np.int64)
        order = np.argsort(key, kind='stable')
        uniq, start = np.unique(key[order], return_index=True)
        ends = np.append(start[1:], len(order))
        print('dem tiles', z, len(uniq), flush=True)

        def one(i):
            ty, tx = divmod(int(uniq[i]), 1 << z)
            p = os.path.join(cache, f'{z}_{tx}_{ty}.npy')
            if os.path.exists(p):
                a = np.load(p)
            else:
                for attempt in range(5):
                    try:
                        raw = urllib.request.urlopen(f'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{tx}/{ty}.png', timeout=30).read()
                        break
                    except OSError:
                        if attempt == 4: raise
                im = np.asarray(Image.open(io.BytesIO(raw)).convert('RGB')).astype(np.float32)
                a = (im[..., 0] * 256 + im[..., 1] + im[..., 2] / 256 - 32768).astype(np.float32)
                np.save(p, a)
            s = order[start[i]:ends[i]]
            fx, fy = x[s] - tx * 256, y[s] - ty * 256
            x0, y0 = np.minimum(fx.astype(int), 254), np.minimum(fy.astype(int), 254)
            wx, wy = np.minimum(fx - x0, 1), np.minimum(fy - y0, 1)
            v = (a[y0, x0] * (1 - wx) + a[y0, x0 + 1] * wx) * (1 - wy) + (a[y0 + 1, x0] * (1 - wx) + a[y0 + 1, x0 + 1] * wx) * wy
            res[idx[s]] = v
        with ThreadPoolExecutor(24) as ex:
            for _ in ex.map(one, range(len(uniq))): pass
    return res


def main(out, cache, *srcs):
    os.makedirs(cache, exist_ok=True)
    trails, members, ways, pois = {}, collections.defaultdict(set), {}, {}
    for s in srcs:
        with open(s, 'rb') as f: t, m, w, p = pickle.load(f)
        trails.update(t); pois.update(p)
        for k, v in m.items(): members[k].update(v)
        for k, v in w.items():
            if k not in ways or len(v[1]) > len(ways[k][1]): ways[k] = v
    near = set()
    for wid in members:
        if wid in ways:
            p = ways[wid][1]
            for i in range(0, len(p), 2):
                a, b = p[i] // NEAR, p[i + 1] // NEAR
                near.update((a + da, b + db) for da in (-1, 0, 1) for db in (-1, 0, 1))
    keep = [w for w, (k, p) in ways.items() if w in members or any((p[i] // NEAR, p[i + 1] // NEAR) in near for i in range(0, len(p), 2))]
    print('ways kept', len(keep), 'on trails', sum(w in members for w in keep), flush=True)

    flat = np.concatenate([np.frombuffer(ways[w][1], np.int32) for w in keep]).reshape(-1, 2)
    print('vertices', len(flat), flush=True)
    el = np.rint(elevations(flat[:, 0] / 1e5, flat[:, 1] / 1e5, cache)).astype(int)
    cells, off = collections.defaultdict(lambda: ([], [])), 0
    elev = {}
    for w in keep:
        p = ways[w][1]; n = len(p) // 2
        elev[w] = el[off:off + n].tolist(); off += n
        for c in {(p[i] // CELL, p[i + 1] // CELL) for i in range(0, len(p), 2)}: cells[c][0].append(w)
    named = []
    for k, name, la, lo, e in pois.values():
        if k < 7 and ((la // CELL, lo // CELL) in cells): cells[la // CELL, lo // CELL][1].append((k, name, la, lo, e))
        if name and k not in (4, 5): named.append((k, name, la, lo, e))

    d = os.path.join(out, 'cells'); os.makedirs(d, exist_ok=True)
    for f in os.listdir(d): os.remove(os.path.join(d, f))
    total = 0
    for (cy, cx), (ws, ps) in cells.items():
        b = Out(); ids = sorted({t for w in ws for t in members.get(w, ())}); ix = {t: i for i, t in enumerate(ids)}
        b.u(len(ids))
        for t in ids: b.append(colour(trails[t][0])); b.s(trails[t][1]); b.u(t)
        b.u(len(ws)); a = o = h = 0
        for w in sorted(ws):
            k, p = ways[w]; b.u(w); b.append(k)
            ts = sorted(members.get(w, ())); b.u(len(ts))
            for t in ts: b.u(ix[t])
            b.u(len(p) // 2)
            for i, e in enumerate(elev[w]):
                b.z(p[2 * i] - a); b.z(p[2 * i + 1] - o); b.z(e - h); a, o, h = p[2 * i], p[2 * i + 1], e
        b.u(len(ps))
        for k, name, la, lo, e in ps: b.append(k); b.s(name); b.z(la); b.z(lo); b.u(0 if e is None or e < 0 else e + 1)
        z = gzip.compress(bytes(b), 9, mtime=0); total += len(z)
        with open(os.path.join(d, f'{cy}_{cx}.bin'), 'wb') as f: f.write(z)
    # Every cell the extracts reach, so the app can tell "no trails here" from "country not included".
    cov = set(cells)
    for k, p in ways.values(): cov.update((p[i] // CELL, p[i + 1] // CELL) for i in range(0, len(p), 2))
    with open(os.path.join(out, 'covered.txt'), 'w', newline='\n') as f: f.write('\n'.join(f'{y}_{x}' for y, x in sorted(cov)))
    b = Out(); b.u(len(named))
    for k, name, la, lo, e in sorted(named, key=lambda q: q[0]): b.append(k); b.s(name); b.z(la); b.z(lo); b.u(0 if e is None or e < 0 else e + 1)
    z = gzip.compress(bytes(b), 9, mtime=0)
    with open(os.path.join(out, 'places.bin'), 'wb') as f: f.write(z)
    print(f'{len(cells)} cells {total / 1e6:.1f} MB, {len(named)} places {len(z) / 1e6:.1f} MB')


main(*sys.argv[1:])
