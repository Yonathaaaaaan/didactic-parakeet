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

# Preferred Web-Mercator tile-matrix sets, in order (XYZ-compatible).
MERCATOR_SETS = ["EPSG:900913", "EPSG:3857"]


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


def parse_layers(xml_bytes):
    """Return a list of dicts: {id, title, formats, matrix_sets, matrix_levels}."""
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

    # Map tile-matrix-set id -> number of matrices (zoom levels).
    set_levels = {}
    for tms in find_all(contents, "TileMatrixSet"):
        ident = child(tms, "Identifier")
        if ident is None or not ident.text:
            continue
        n = len(find_all(tms, "TileMatrix"))
        set_levels[ident.text.strip()] = n

    layers = []
    for layer in list(contents):
        if local(layer.tag) != "Layer":
            continue
        ident = child(layer, "Identifier")
        if ident is None or not ident.text:
            continue
        title = child(layer, "Title")
        formats = [f.text.strip() for f in find_all(layer, "Format") if f.text]
        matrix_sets = []
        for link in find_all(layer, "TileMatrixSetLink"):
            ms = child(link, "TileMatrixSet")
            if ms is not None and ms.text:
                matrix_sets.append(ms.text.strip())
        layers.append(
            {
                "id": ident.text.strip(),
                "title": (title.text.strip() if title is not None and title.text
                          else ident.text.strip()),
                "formats": formats,
                "matrix_sets": matrix_sets,
            }
        )
    return layers, set_levels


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


def build_tile_url(base_url, layer_id, matrix_set, fmt):
    return (
        base_url.rstrip("/")
        + "/gwc/service/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0"
        + f"&LAYER={layer_id}&STYLE="
        + f"&TILEMATRIXSET={matrix_set}"
        + f"&TILEMATRIX={matrix_set}:{{$z}}&TILEROW={{$y}}&TILECOL={{$x}}"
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

    layers, set_levels = parse_layers(xml_bytes)
    if not layers:
        raise SystemExit("No layers found in capabilities.")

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
        levels = set_levels.get(matrix_set, args.max_zoom + 1)
        max_zoom = min(max(levels - 1, 0), args.max_zoom)
        url = build_tile_url(args.base_url, l["id"], matrix_set, fmt)
        xml = TEMPLATE.format(
            id=safe_filename(l["id"]),
            name=l["title"],
            url=url,
            min_zoom=0,
            max_zoom=max_zoom,
        )
        path = os.path.join(args.outdir, safe_filename(l["id"]) + ".xml")
        with open(path, "w", encoding="utf-8") as f:
            f.write(xml)
        written += 1
        log(f"  wrote {path}  [{matrix_set}, {fmt}, z0-{max_zoom}]")

    log(f"\nDone: {written} map file(s) in {args.outdir}/")
    if wanted:
        missing = wanted - {l["id"] for l in layers}
        if missing:
            log("Not found in capabilities: " + ", ".join(sorted(missing)))


if __name__ == "__main__":
    main()
