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

`maps/` contains **one AlpineQuest map file per _logical_ layer — 23 in total**.

The GeoServer advertises 303 WMTS layers, but most are not separate maps — they
are pieces of a logical layer, split two different ways:

- **Per-scale levels** — `tausta_5k, tausta_10k … tausta_8m` (11 layers) are
  scale bands (1:5 000 … 1:8 000 000) of one background map. The server also
  publishes the merged **`taustakartta`**, which serves the right level at each
  zoom automatically — so you use that one, not the 11 pieces.
- **Spatial map-sheets** — `mustikka_k3, _k4, _kl2 …` are geographic tiles
  (different bounding boxes) of one berry layer. The whole layer is published
  as a single composite (`mustikka`, `vadelma`, …) that GeoServer tiles for
  you server-side.

So the generator's `--logical` mode keeps only the whole layers and drops the
285 fragments. The 23 kept are the `marjakartta:*` maps (Finnish berry/mushroom
map): berry/fungus overlays (*mustikka*=blueberry, *puolukka*=lingonberry,
*vadelma*=raspberry, *lakka*=cloudberry, *kantarelli*=chanterelle, *suppilo*,
*manherkku*, *kuuherkku*, *mantytatti*, *kuusitatti*), the MML **`taustakartta`**
background and **`Maastokartta`** terrain, plus pre-combined
`tausta ja <berry>` (background+berry) and `maasto ja <berry>` (terrain+berry)
maps. Five berries (mustikka, puolukka, suppilo, manherkku, kuuherkku) have no
bare composite, so their full-coverage `_geotiff` export is used instead.

Each file uses the GWC WMTS `GetTile` endpoint on the `EPSG:900913` grid
(`WebMercatorQuad` where that's all a layer offers — both are Web Mercator) and
carries the layer's default style.

To get one file for **every** raw layer instead (all 303), drop `--logical`
when regenerating.

## Regenerating the map files

If the layers change, regenerate. The GeoServer isn't reachable from every
environment (some networks block port 8080), so this is a local step:

```bash
python3 generate_maps.py \
    --base-url http://satokausi-geo.tacitspace.com:8080/geoserver \
    --outdir maps --logical
```

(Drop `--logical` to emit one file per raw layer — all 303.)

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
