# AlpineQuest ↔ GeoServer (satokausi-geo)

Connect the GeoServer at
`http://satokausi-geo.tacitspace.com:8080/geoserver` to
[AlpineQuest](https://www.alpinequest.net/) by generating one **custom online
map file per layer**.

## WMS vs WMTS (the "WMT?" question)

There is no OGC standard called *WMT*. GeoServer serves two relevant ones:

| Service  | What it does | Good for AlpineQuest? |
|----------|--------------|-----------------------|
| **WMS**  | Renders a full map image on demand for any bbox/size. Flexible, uncached, slower. | Only if AlpineQuest is set to a WMS/bbox source — not the tiled path. |
| **WMTS** | Pre-cut, pre-cached **tiles** on a fixed grid (powered by GeoWebCache / GWC). Fast. | **Yes** — AlpineQuest is a tiled client; use this. |

**Use WMTS.** The tile URL each generated map file uses is the GWC `GetTile`
(KVP) endpoint, which lines up with AlpineQuest's `{$x}/{$y}/{$z}` tile scheme
when the tile-matrix set is Web Mercator (`EPSG:900913` / `EPSG:3857`):

```
http://satokausi-geo.tacitspace.com:8080/geoserver/gwc/service/wmts
    ?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0
    &LAYER=<workspace:layer>&STYLE=
    &TILEMATRIXSET=EPSG:900913
    &TILEMATRIX=EPSG:900913:{$z}&TILEROW={$y}&TILECOL={$x}
    &FORMAT=image/png
```

## What's in `maps/`

`maps/` already contains **one AlpineQuest map file per layer — 303 in total**,
generated from the GeoServer's WMTS `GetCapabilities`. They are the
`marjakartta:*` layers (Finnish berry/mushroom map: *mustikka*=blueberry,
*puolukka*=lingonberry, *vadelma*=raspberry, *lakka*=cloudberry,
*kantarelli*=chanterelle, *suppilo*/*manherkku*/*kuuherkku*=mushrooms,
*tausta\_\**=MML background maps, *maasto\**=terrain composites). Each file:

- uses the GWC WMTS `GetTile` endpoint with the `EPSG:900913` grid (or
  `WebMercatorQuad` for the 11 `tausta_*` backgrounds — both Web Mercator),
- carries the layer's advertised default style and zoom range.

Most `marjakartta:<name>_<code>` files (e.g. `_n3`, `_p5`) are per-map-sheet
tiles of a larger dataset; the short names (`vadelma`, `kantarelli`,
`taustakartta`, `maastojamarja`, …) are the full composite layers you probably
want first. Copy only the ones you need — 303 entries is a lot for one device.

## Regenerating the map files

If the layers change, regenerate. The GeoServer isn't reachable from every
environment (some networks block port 8080), so this is a local step:

```bash
python3 generate_maps.py \
    --base-url http://satokausi-geo.tacitspace.com:8080/geoserver \
    --outdir maps
```

This fetches the WMTS `GetCapabilities`, reads every layer, and writes
`maps/<layer>.xml` — one AlpineQuest online-map file each.

Useful flags:

- `--matrixset EPSG:900913` — tile grid to use (default: auto-pick a Web
  Mercator grid; falls back to the first advertised).
- `--format image/png` — tile image format (default: prefer PNG).
- `--layers a,b,c` — only these layers instead of all.
- `--list` — just print the discovered layers and exit.

If your machine can't reach the server either, run the `GetCapabilities` URL in
a browser, save the XML, and pass it with `--capabilities caps.xml`.

## Install the files in AlpineQuest

1. Copy the generated `*.xml` files into AlpineQuest's maps folder — usually
   `Android/data/psyberia.alpinequest.<full|rando>/files/maps/` (the exact
   "Landmarks & files" location is shown in AlpineQuest → *Settings → Files*).
2. In AlpineQuest: **Maps → + → Online maps → (your files)**.

## Heads-up

- The endpoint is plain **HTTP on :8080** — fine for testing; credentials/data
  travel unencrypted. Prefer an HTTPS front-end for real use.
- The AlpineQuest map-file schema in `maps/EXAMPLE-layer.xml` is based on
  AlpineQuest's custom-online-map format. If your AlpineQuest version rejects a
  tag, fix the one `TEMPLATE` block in `generate_maps.py` and re-run — every
  file regenerates from it.
