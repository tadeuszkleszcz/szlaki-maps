"""Stage 3: put base map, terrain, fonts, trails and places into the one file the apps ship and update: maps.pack.
Usage: python build_map.py out/maps.pack trails_dir cache_dir osm_date country.mbtiles [country.mbtiles ...]

trails_dir is what build_pack.py wrote; the .mbtiles come from planetiler (see README).
File format (mirrored by shared/.../core/Pack.kt), little endian:
  "SZPK1\\0\\0\\0", u32 count, u32 zero, count * u64 path hash (sorted), count * u64 offset, count * u32 length, data.
A path hash is FNV-1a 64 of e.g. "omt/12/2275/1401". Offsets count from the start of the file."""
import sys, os, io, gzip, json, math, sqlite3, struct, urllib.request, urllib.parse
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from PIL import Image

# What shared/.../style.json draws; everything else is dropped. layer: (attribute, allowed values), attributes kept
KEEP = {
    'landcover': (('class', {'wood', 'grass', 'rock', 'sand', 'ice'}), {'class'}),
    'landuse': (('class', {'residential'}), {'class'}),
    'water': (None, set()),
    'waterway': (('class', {'river', 'stream', 'canal'}), set()),
    'water_name': (None, {'name', 'name:pl'}),
    'transportation': (('class', {'motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'minor', 'service', 'rail', 'track', 'path'}), {'class'}),
    'place': (('class', {'city', 'town', 'village', 'hamlet'}), {'class', 'name', 'name:pl'}),
    'boundary': (('admin_level', {1, 2}), {'admin_level'}),
}


# Poland and Slovakia with a small margin: west, south, east, north. The extracts reach far into the Baltic.
BOX = 13.95, 47.65, 24.30, 55.00


def varint(b, i):
    v = s = 0
    while True:
        c = b[i]; i += 1; v |= (c & 127) << s; s += 7
        if c < 128: return v, i


def fields(b):
    i, n = 0, len(b)
    while i < n:
        k, i = varint(b, i)
        if k & 7 == 2:
            l, i = varint(b, i); yield k >> 3, b[i:i + l]; i += l
        elif k & 7 == 0:
            v, i = varint(b, i); yield k >> 3, v
        elif k & 7 == 5: yield k >> 3, b[i:i + 4]; i += 4
        elif k & 7 == 1: yield k >> 3, b[i:i + 8]; i += 8
        else: raise ValueError(k)


def enc(v):
    o = bytearray()
    while v > 127: o.append(v & 127 | 128); v >>= 7
    o.append(v); return bytes(o)


def ld(tag, b): return enc(tag << 3 | 2) + enc(len(b)) + b


def value(b):
    for k, v in fields(b):
        return v.decode() if k == 1 else v if k in (4, 5) else (v >> 1) ^ -(v & 1) if k == 6 else bytes(v) if isinstance(v, bytes) else v


def extent_of(geom):
    """Longer side of the feature's bounding box in tile units."""
    i = x = y = 0; lo = [1 << 30] * 2; hi = [-1 << 30] * 2
    while i < len(geom):
        c, i = varint(geom, i)
        if c & 7 == 7: continue
        for _ in range(c >> 3):
            a, i = varint(geom, i); b, i = varint(geom, i)
            x += (a >> 1) ^ -(a & 1); y += (b >> 1) ^ -(b & 1)
            lo = [min(lo[0], x), min(lo[1], y)]; hi = [max(hi[0], x), max(hi[1], y)]
    return max(hi[0] - lo[0], hi[1] - lo[1])


# Patches smaller than this many of the 4096 units across a tile are specks on screen. (Tiles are drawn 512 px wide.)
SPECK = {'landcover': 64, 'landuse': 64, 'water': 32}


def tile(blobs):
    """Merges the same tile from several countries and strips it to KEEP."""
    layers = {}
    for blob in blobs:
        for tag, l in fields(gzip.decompress(blob)):
            if tag != 3: continue
            name, keys, vals, feats, extent = None, [], [], [], 4096
            for k, v in fields(l):
                if k == 1: name = v.decode()
                elif k == 2: feats.append(v)
                elif k == 3: keys.append(v.decode())
                elif k == 4: vals.append(v)
                elif k == 5: extent = v
            if name not in KEEP: continue
            want, attrs = KEEP[name]
            L = layers.setdefault(name, dict(extent=extent, keys={}, vals={}, feats={}))
            for f in feats:
                tags, typ, geom = [], 0, b''
                for k, v in fields(f):
                    if k == 2:
                        i = 0
                        while i < len(v): t, i = varint(v, i); tags.append(t)
                    elif k == 3: typ = v
                    elif k == 4: geom = v
                at = {keys[tags[i]]: vals[tags[i + 1]] for i in range(0, len(tags), 2)}
                if want and (want[0] not in at or value(at[want[0]]) not in want[1]): continue
                if name in SPECK and extent_of(geom) < SPECK[name]: continue
                out = b''.join(enc(L['keys'].setdefault(a, len(L['keys']))) + enc(L['vals'].setdefault(at[a], len(L['vals']))) for a in sorted(attrs) if a in at)
                # A dict drops features both countries have, such as a river along the border.
                L['feats'][(ld(2, out) if out else b'') + enc(3 << 3) + enc(typ) + ld(4, geom)] = 1
    r = b''
    for name, L in layers.items():
        if L['feats']:
            r += ld(3, enc(15 << 3) + enc(2) + ld(1, name.encode()) + b''.join(ld(2, f) for f in L['feats']) + b''.join(ld(3, k.encode()) for k in L['keys'])
                    + b''.join(ld(4, v) for v in L['vals']) + enc(5 << 3) + enc(L['extent']))
    return gzip.compress(r, 9, mtime=0) if r else b''


def work(job): return job[0], tile(job[1])


def get(url, path):
    if not os.path.exists(path):
        for attempt in range(5):
            try:
                data = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'SzlakiMaps/1.0'}), timeout=40).read(); break
            except OSError:
                if attempt == 4: raise
        with open(path + '.tmp', 'wb') as f: f.write(data)
        os.replace(path + '.tmp', path)
    with open(path, 'rb') as f: return f.read()


def terrain(job):
    """Half-metre steps are plenty for shading and compress far better. Returns the tile and its height range per 8x8 block."""
    key, png = job
    im = Image.open(io.BytesIO(png)).convert('RGB'); r, g, b = im.split()
    im = Image.merge('RGB', (r, g, b.point(lambda v: v & 128)))
    o = io.BytesIO(); im.save(o, 'WEBP', lossless=True, quality=60, method=4)
    R, G = r.load(), g.load()
    span = [[max(h) - min(h) for bx in range(8) for h in [[R[x, y] * 256 + G[x, y] for y in range(by * 32, by * 32 + 32, 4) for x in range(bx * 32, bx * 32 + 32, 4)]]] for by in range(8)]
    return key, o.getvalue(), span


def fnv(s):
    h = 0xcbf29ce484222325
    for c in s.encode(): h = (h ^ c) * 0x100000001b3 & 0xffffffffffffffff
    return h


def main(out, trails, cache, date, *dbs):
    os.makedirs(cache, exist_ok=True)
    data = {}
    con = [sqlite3.connect(d) for d in dbs]
    w, s, e, n = BOX

    # Terrain first: it also tells where the hills are.
    def ty(lat, z): r = math.radians(lat); return int((1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2 * (1 << z))
    def tx(lon, z): return int((lon + 180) / 360 * (1 << z))
    keys = [(z, x, y) for z in range(12) for x in range(tx(w, z), tx(e, z) + 1) for y in range(ty(n, z), ty(s, z) + 1)]
    with ThreadPoolExecutor(24) as ex:
        raw = list(ex.map(lambda k: (k, get('https://s3.amazonaws.com/elevation-tiles-prod/terrarium/%d/%d/%d.png' % k, os.path.join(cache, 'dem_%d_%d_%d.png' % k))), keys))
    hilly = set()
    with ProcessPoolExecutor() as ex:
        for (z, x, y), webp, span in ex.map(terrain, raw, chunksize=16):
            if z == 11:
                for by in range(8):
                    for bx in range(8):
                        if span[by][bx] >= 130: hilly.add((x * 8 + bx, y * 8 + by))
                if max(map(max, span)) < 130: continue
            data['dem/%d/%d/%d' % (z, x, y)] = webp
    print('terrain', len(data), f'{sum(map(len, data.values())) / 1e6:.0f} MB, hilly z14 tiles {len(hilly)}', flush=True)

    # Full detail in the hills, one level less elsewhere. Neighbours are included so the edge isn't cut at a summit.
    fine = {(x + dx, y + dy) for x, y in hilly for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    top = int(os.environ.get('LOWLAND_ZOOM', '12'))
    def wanted(z, x, y): return z <= top or (z == 14 and (x, y) in fine) or (z == 13 and any((x * 2 + a, y * 2 + b) in fine for a in (0, 1) for b in (0, 1)))
    jobs = {}
    for c in con:
        for z, x, y, blob in c.execute('select zoom_level, tile_column, tile_row, tile_data from tiles'):
            y = (1 << z) - 1 - y
            if not (tx(w, z) <= x <= tx(e, z) and ty(n, z) <= y <= ty(s, z)): continue
            if wanted(z, x, y): jobs.setdefault((z, x, y), []).append(blob)
    size = {}
    with ProcessPoolExecutor() as ex:
        for (z, x, y), b in ex.map(work, jobs.items(), chunksize=64):
            data['omt/%d/%d/%d' % (z, x, y)] = b; size[z] = size.get(z, 0) + len(b)
    print('map MB by zoom', {z: round(v / 1e6, 1) for z, v in sorted(size.items())}, 'tiles', len(jobs), flush=True)

    for font in ('Noto Sans Regular', 'Noto Sans Bold'):
        for r in ('0-255', '256-511', '512-767', '8192-8447'):
            data[f'fonts/{font}/{r}'] = get(f'https://tiles.openfreemap.org/fonts/{urllib.parse.quote(font)}/{r}.pbf', os.path.join(cache, f'{font}_{r}.pbf'))
    for f in os.listdir(os.path.join(trails, 'cells')):
        with open(os.path.join(trails, 'cells', f), 'rb') as h: data['cells/' + f[:-4]] = h.read()
    for f in ('places.bin', 'covered.txt'):
        with open(os.path.join(trails, f), 'rb') as h: data[f] = h.read()
    data['meta.json'] = json.dumps(dict(version=date, bounds=[w, s, e, n])).encode()

    items = sorted((fnv(k), v) for k, v in data.items())
    assert len({h for h, _ in items}) == len(items), 'hash collision'
    pos, offs, seen, blobs = 16 + 20 * len(items), [], {}, []
    for _, v in items:
        if v not in seen: seen[v] = pos; blobs.append(v); pos += len(v)
        offs.append(seen[v])
    with open(out + '.tmp', 'wb') as f:
        f.write(b'SZPK1\0\0\0' + struct.pack('<II', len(items), 0))
        f.write(struct.pack(f'<{len(items)}Q', *(h for h, _ in items))); f.write(struct.pack(f'<{len(items)}Q', *offs)); f.write(struct.pack(f'<{len(items)}I', *(len(v) for _, v in items)))
        for b in blobs: f.write(b)
    os.replace(out + '.tmp', out)
    print(f'{out}: {len(items)} entries, {pos / 1e6:.0f} MB')


if __name__ == '__main__': main(*sys.argv[1:])
