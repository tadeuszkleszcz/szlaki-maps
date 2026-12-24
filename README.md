# Offline hiking maps for Szlaki Watch

Map, terrain, hiking trails and places for Poland and Slovakia (trails also for Czechia) in one file, `maps.pack`.
GitHub Actions rebuilds it monthly from current data; every build is a [release](../../releases). The app downloads the
newest one when asked to look for newer maps. `build_map.py` describes the file format.

## Licence and credits

`maps.pack` is a database derived from OpenStreetMap and is made available under the
[Open Database License 1.0](LICENSE). If you use it, keep these credits:

- Map, trails and places © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL.
  Extracts from download.openstreetmap.fr. Changed here: filtered, simplified, cut to tiles and cells, heights added.
- Tile schema © [OpenMapTiles](https://openmaptiles.org/), [CC-BY 4.0](https://creativecommons.org/licenses/by/4.0/),
  built with [planetiler](https://github.com/onthegomap/planetiler). Low zooms include Natural Earth (public domain).
- Terrain from [Terrain Tiles on AWS](https://registry.opendata.aws/terrain-tiles/), reduced in precision here:
  - Produced using Copernicus data and information funded by the European Union – EU-DEM layers
  - © offene Daten Österreichs – Digitales Geländemodell (DGM) Österreich,
    [CC-BY 3.0 AT](https://creativecommons.org/licenses/by/3.0/at/deed.de)
  - SRTM and GMTED2010 data courtesy of the U.S. Geological Survey
  - ETOPO1: DOC/NOAA/NESDIS/NCEI (not subject to copyright protection within the United States; not for navigation)
- Fonts: Noto Sans, © The Noto Project Authors, [SIL Open Font License 1.1](OFL.txt), as glyphs from OpenFreeMap

The data comes without any warranty. Trails can be closed or changed; always follow the signs in the field.
