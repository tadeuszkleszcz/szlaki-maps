"""Writes latest.json, which tells the apps about the newest pack. Usage: python make_latest.py maps.pack yyyy-MM-dd url"""
import sys, json, hashlib, os
f, version, url = sys.argv[1:]
h = hashlib.sha256()
with open(f, 'rb') as i:
    while b := i.read(1 << 20): h.update(b)
with open('latest.json', 'w') as o: json.dump(dict(version=version, url=url, size=os.path.getsize(f), sha256=h.hexdigest()), o)
