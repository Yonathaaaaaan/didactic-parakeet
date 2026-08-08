#!/usr/bin/env python3
"""Generate one AlpineQuest custom online-map file per GeoServer WMTS layer.

Reads a GeoServer/GeoWebCache WMTS GetCapabilities document (fetched live or
from a saved file) and writes maps/<layer>.xml, one AlpineQuest online-map per
layer, each pointing at the GWC GetTile (KVP) endpoint.

Stdlib only. Python 3.8+.

Examples:
    python3 generate_maps.py \\
        --base-url http://satokausi-geo.tacitspace.com:8080/geoserver \\
        --outdir maps

    python3 generate_maps.py --base-url ... --list
    python3 generate_maps.py --capabilities caps.xml --base-url ...
"""

import argparse
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

# --- AlpineQuest online-map template -----------------------------------------
# One {placeholders} block, filled per layer. AlpineQuest tile placeholders are
# {$x} {$y} {$z}. If your AlpineQuest version rejects a tag, edit HERE and
# re-run; every generated file follows this template.
TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<maps version="2">
    <online id="{id}">
        <name>{name}</name>
        <uri><![CDATA[{url}]]></uri>
        <tile-size>256</tile-size>
        <projection>3857</projection>
        <zoom min="{min_zoom}" max="{max_zoom}"/>
        <cache days="30"/>
        <referer></referer>
        <user-agent>AlpineQuest</user-agent>
    </online>
</maps>
"""

# Preferred Web-Mercator tile-matrix sets, in order (all XYZ-compatible:
# top-left origin, 256px, standard slippy zoom). AlpineQuest {$z} == matrix level.
MERCATOR_SETS = ["EPSG:900913", "EPSG:3857", "WebMercatorQuad"]


def log(*a):
    print(*a, file=sys.stderr)


def local(tag):
    """Strip the XML namespace from a tag name."""
    return tag.rsplit("}", 1)[-1]


def find_all(elem, name):
    """Namespace-agnostic descendant search."""
    return [e for e in elem.iter() if local(e.tag) == name]


def child(elem, name):
    for e in list(elem):
        if local(e.tag) == name:
            return e
    return None


def fetch_capabilities(base_url):
    url = (
        base_url.rstrip("/")
        + "/gwc/service/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetCapabilities"
    )
    log(f"Fetching {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "generate_maps.py"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def matrix_prefix(level_id):
    """'EPSG:900913:0' -> 'EPSG:900913:' ; '0' -> '' (WebMercatorQuad style)."""
    return re.sub(r"\d+$", "", level_id)


def parse_layers(xml_bytes):
    """Return (layers, sets).

    layers: list of {id, title, formats, style, matrix_sets, limits}
        limits: {set_id: (min_level, max_level)} from TileMatrixSetLimits (may be {})
    sets:   {set_id: {"prefix": str, "levels": [int, ...]}}
    """
    root = ET.fromstring(xml_bytes)
    contents = None
    for e in root.iter():
        if local(e.tag) == "Contents":
            contents = e
            break
    if contents is None:
        raise SystemExit(
            "No <Contents> found — is this a WMTS GetCapabilities document?"
        )

    # Tile-matrix sets: derive the level-id prefix and the numeric level list.
    sets = {}
    for tms in find_all(contents, "TileMatrixSet"):
        ident = child(tms, "Identifier")
        if ident is None or not ident.text:
            continue
        levels, prefix = [], ""
        for tm in find_all(tms, "TileMatrix"):
            tm_id = child(tm, "Identifier")
            if tm_id is None or not tm_id.text:
                continue
            tid = tm_id.text.strip()
            prefix = matrix_prefix(tid)
            m = re.search(r"\d+$", tid)
            if m:
                levels.append(int(m.group()))
        sets[ident.text.strip()] = {"prefix": prefix, "levels": sorted(levels)}

    layers = []
    for layer in list(contents):
        if local(layer.tag) != "Layer":
            continue
        ident = child(layer, "Identifier")
        if ident is None or not ident.text:
            continue
        title = child(layer, "Title")
        formats = [f.text.strip() for f in find_all(layer, "Format") if f.text]

        # Default style identifier (fall back to first, then empty).
        style = ""
        style_els = find_all(layer, "Style")
        for s in style_els:
            sid = child(s, "Identifier")
            if s.get("isDefault") in ("true", "1") and sid is not None and sid.text:
                style = sid.text.strip()
                break
        if not style and style_els:
            sid = child(style_els[0], "Identifier")
            if sid is not None and sid.text:
                style = sid.text.strip()

        matrix_sets, limits = [], {}
        for link in find_all(layer, "TileMatrixSetLink"):
            ms = child(link, "TileMatrixSet")
            if ms is None or not ms.text:
                continue
            set_id = ms.text.strip()
            matrix_sets.append(set_id)
            lvls = []
            for lim in find_all(link, "TileMatrixLimits"):
                tm = child(lim, "TileMatrix")
                if tm is not None and tm.text:
                    m = re.search(r"\d+$", tm.text.strip())
                    if m:
                        lvls.append(int(m.group()))
            if lvls:
                limits[set_id] = (min(lvls), max(lvls))

        layers.append(
            {
                "id": ident.text.strip(),
                "title": (title.text.strip() if title is not None and title.text
                          else ident.text.strip()),
                "formats": formats,
                "style": style,
                "matrix_sets": matrix_sets,
                "limits": limits,
            }
        )
    return layers, sets


def pick_matrix_set(available, preferred):
    if preferred:
        if preferred in available:
            return preferred
        log(f"  ! requested matrix set {preferred} not offered; auto-picking")
    for m in MERCATOR_SETS:
        if m in available:
            return m
    return available[0] if available else None


def pick_format(available, preferred):
    if preferred and preferred in available:
        return preferred
    for f in available:
        if f.lower() == "image/png":
            return f
    for f in available:
        if f.lower().startswith("image/"):
            return f
    return preferred or "image/png"


def safe_filename(layer_id):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", layer_id).strip("_") or "layer"


# Spatial map-sheet suffix (e.g. _k3, _kl2, _vw3, _n6) and per-scale suffix
# (e.g. _5k .. _8m). Both are pieces/levels of one logical layer.
SHEET_RE = re.compile(r"_[k-x]{1,2}\d$")
SCALE_RE = re.compile(r"_(?:5k|10k|20k|40k|80k|160k|320k|800k|2m|4m|8m)$")


def select_logical(layers):
    """Keep one entry per logical layer, dropping spatial-sheet and per-scale
    fragments. A `_geotiff` layer is kept only when no bare composite of the
    same base exists (it's then the sole whole-coverage version)."""
    present = {l["id"] for l in layers}
    kept = []
    for l in layers:
        name = l["id"].split(":", 1)[1] if ":" in l["id"] else l["id"]
        if SHEET_RE.search(name) or SCALE_RE.search(name):
            continue
        if name.endswith("_geotiff"):
            base = l["id"][: -len("_geotiff")]
            if base in present:      # bare composite exists -> prefer it
                continue
        kept.append(l)
    return kept


def build_tile_url(base_url, layer_id, matrix_set, prefix, style, fmt):
    return (
        base_url.rstrip("/")
        + "/gwc/service/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0"
        + f"&LAYER={layer_id}&STYLE={style}"
        + f"&TILEMATRIXSET={matrix_set}"
        + f"&TILEMATRIX={prefix}{{$z}}&TILEROW={{$y}}&TILECOL={{$x}}"
        + f"&FORMAT={fmt}"
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", required=True,
                    help="GeoServer base, e.g. http://host:8080/geoserver")
    ap.add_argument("--outdir", default="maps", help="output directory (default: maps)")
    ap.add_argument("--capabilities",
                    help="read GetCapabilities from this file instead of fetching")
    ap.add_argument("--matrixset", help="force this tile-matrix set")
    ap.add_argument("--format", dest="fmt", help="force this tile format")
    ap.add_argument("--layers", help="comma-separated subset of layer ids")
    ap.add_argument("--logical", action="store_true",
                    help="keep one file per logical layer: drop spatial-sheet "
                         "(_k3, _kl2, ...) and per-scale (_5k .. _8m) fragments")
    ap.add_argument("--list", action="store_true",
                    help="list discovered layers and exit")
    ap.add_argument("--max-zoom", type=int, default=20,
                    help="cap on max zoom when the grid is huge (default: 20)")
    args = ap.parse_args()

    if args.capabilities:
        with open(args.capabilities, "rb") as f:
            xml_bytes = f.read()
    else:
        try:
            xml_bytes = fetch_capabilities(args.base_url)
        except Exception as e:
            raise SystemExit(
                f"Could not fetch capabilities: {e}\n"
                "If this host can't reach the server, open the GetCapabilities "
                "URL in a browser, save the XML, and pass --capabilities file.xml"
            )

    layers, sets = parse_layers(xml_bytes)
    if not layers:
        raise SystemExit("No layers found in capabilities.")

    if args.logical:
        before = len(layers)
        layers = select_logical(layers)
        log(f"--logical: {before} -> {len(layers)} logical layers")

    wanted = None
    if args.layers:
        wanted = {s.strip() for s in args.layers.split(",") if s.strip()}

    if args.list:
        for l in layers:
            print(f"{l['id']}\t(sets: {','.join(l['matrix_sets']) or '-'})")
        return

    os.makedirs(args.outdir, exist_ok=True)
    written = 0
    for l in layers:
        if wanted is not None and l["id"] not in wanted:
            continue
        matrix_set = pick_matrix_set(l["matrix_sets"], args.matrixset)
        if not matrix_set:
            log(f"  skip {l['id']}: no tile-matrix set")
            continue
        fmt = pick_format(l["formats"], args.fmt)
        setinfo = sets.get(matrix_set, {"prefix": matrix_set + ":", "levels": []})
        # Zoom range: prefer this layer's advertised limits, else the set's full
        # range, else 0..max_zoom. Cap the top at --max-zoom.
        if matrix_set in l["limits"]:
            lo, hi = l["limits"][matrix_set]
        elif setinfo["levels"]:
            lo, hi = setinfo["levels"][0], setinfo["levels"][-1]
        else:
            lo, hi = 0, args.max_zoom
        min_zoom = max(lo, 0)
        max_zoom = min(hi, args.max_zoom)
        if max_zoom < min_zoom:
            max_zoom = min_zoom
        url = build_tile_url(
            args.base_url, l["id"], matrix_set, setinfo["prefix"], l["style"], fmt
        )
        # Display name: prefer a human Title; otherwise clean up the identifier
        # (drop workspace prefix and the _geotiff export suffix).
        display = l["title"]
        if not display or display == l["id"] or ":" in display:
            display = l["id"].split(":", 1)[-1]
            if display.endswith("_geotiff"):
                display = display[: -len("_geotiff")]
        xml = TEMPLATE.format(
            id=safe_filename(l["id"]),
            name=display,
            url=url,
            min_zoom=min_zoom,
            max_zoom=max_zoom,
        )
        path = os.path.join(args.outdir, safe_filename(l["id"]) + ".xml")
        with open(path, "w", encoding="utf-8") as f:
            f.write(xml)
        written += 1
        log(f"  wrote {path}  [{matrix_set}, {fmt}, z{min_zoom}-{max_zoom}]")

    log(f"\nDone: {written} map file(s) in {args.outdir}/")
    if wanted:
        missing = wanted - {l["id"] for l in layers}
        if missing:
            log("Not found in capabilities: " + ", ".join(sorted(missing)))


if __name__ == "__main__":
    main()
