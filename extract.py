"""Stage 1: pull hiking trails, paths and POIs out of one OSM extract.
Usage: python extract.py country.osm.pbf out.pickle   (run one process per country)"""
import sys, pickle
from array import array
import osmium

FOOT = {'path', 'footway', 'steps', 'track', 'bridleway', 'pedestrian', 'via_ferrata'}
# Roads are kept only next to trails (see build_pack.py); they link trail stretches and trailheads.
ROAD = {'secondary', 'tertiary', 'unclassified', 'residential', 'living_street', 'service', 'cycleway', 'secondary_link', 'tertiary_link'}
KIND = {'path': 0, 'bridleway': 0, 'footway': 1, 'pedestrian': 1, 'steps': 2, 'track': 3, 'via_ferrata': 5}
NATURAL = {'peak': 0, 'saddle': 1, 'spring': 5, 'cave_entrance': 6}
TOURISM = {'alpine_hut': 2, 'wilderness_hut': 3, 'viewpoint': 4}
PLACE = {'city': 7, 'town': 7, 'village': 8}


def ele(tags):
    try:
        return round(float(tags.get('ele', '').replace(',', '.').split()[0]))
    except (ValueError, IndexError):
        return None


def main(src, dst):
    trails, members = {}, {}
    for r in osmium.FileProcessor(src, osmium.osm.RELATION).with_filter(osmium.filter.KeyFilter('route')):
        t = r.tags
        if t.get('route') not in ('hiking', 'foot') or t.get('state') == 'proposed':
            continue
        colour = (t.get('osmc:symbol') or '').split(':')[0] or t.get('colour') or ''
        trails[r.id] = (colour.lower(), t.get('name') or t.get('ref') or '')
        for m in r.members:
            if m.type == 'w':
                members.setdefault(m.ref, []).append(r.id)

    ways, pois = {}, {}
    fp = osmium.FileProcessor(src, osmium.osm.NODE | osmium.osm.WAY).with_locations() \
        .with_filter(osmium.filter.KeyFilter('highway', 'natural', 'tourism', 'place', 'route'))
    for o in fp:
        t = o.tags
        if o.is_way():
            hw = t.get('highway')
            foot = t.get('foot')
            open_ = foot in ('yes', 'designated', 'permissive') or (foot not in ('no', 'private') and t.get('access') not in ('private', 'no'))
            useful = hw in FOOT and t.get('footway') not in ('sidewalk', 'crossing') or hw in ROAD and t.get('service') not in ('driveway', 'parking_aisle', 'drive-through')
            if o.id in members or (useful and open_):
                pts = array('i')
                for n in o.nodes:
                    if n.location.valid():
                        pts.append(round(n.location.lat * 1e5)); pts.append(round(n.location.lon * 1e5))
                if len(pts) >= 4:
                    ways[o.id] = (KIND.get(hw, 4), pts)
            if t.get('tourism') in ('alpine_hut', 'wilderness_hut') and t.get('name'):
                ls = [n.location for n in o.nodes if n.location.valid()]
                if ls:
                    pois[('w', o.id)] = (TOURISM[t['tourism']], t['name'], round(sum(l.lat for l in ls) / len(ls) * 1e5),
                                         round(sum(l.lon for l in ls) / len(ls) * 1e5), ele(t))
        else:
            k = NATURAL.get(t.get('natural'), TOURISM.get(t.get('tourism'), PLACE.get(t.get('place'))))
            if k is None or (k not in (4, 5) and not t.get('name')):
                continue
            pois[('n', o.id)] = (k, t.get('name') or '', round(o.location.lat * 1e5), round(o.location.lon * 1e5), ele(t))
    with open(dst, 'wb') as f:
        pickle.dump((trails, members, ways, pois), f, protocol=5)
    print(src, 'trails', len(trails), 'member ways', sum(w in ways for w in members), 'ways', len(ways), 'pois', len(pois))


main(*sys.argv[1:3])
