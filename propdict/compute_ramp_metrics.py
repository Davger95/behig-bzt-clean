import math
import statistics
import sys
from typing import List, Tuple

import ifcopenshell
import ifcopenshell.geom
import requests

GRAPHDB_QUERY = "http://localhost:7200/repositories/ifc4x3_ADD2"
GRAPHDB_UPDATE = "http://localhost:7200/repositories/ifc4x3_ADD2/statements"

GRAPH_IFC = "urn:behig:ifc:model"
GRAPH_METRICS = "urn:behig:metrics"

PREFIXES = """
PREFIX ifc: <http://standards.buildingsmart.org/IFC/DEV/IFC4/ADD2_TC1/OWL#>
PREFIX express: <https://w3id.org/express#>
PREFIX behig: <http://example.org/BehiG_metrics/>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
"""


def sparql_select(query: str) -> dict:
    print("=== SPARQL QUERY ===")
    print(PREFIXES + query)
    r = requests.post(
        GRAPHDB_QUERY,
        data={"query": PREFIXES + query},
        headers={"Accept": "application/sparql-results+json"},
        timeout=60,
    )
    if not r.ok:
        print("HTTP status:", r.status_code)
        print("Server Response:", r.text)
    r.raise_for_status()
    return r.json()


def sparql_update(update: str):
    sparql = PREFIXES + update
    print("=== SPARQL UPDATE ===")
    print(sparql)
    r = requests.post(
        GRAPHDB_UPDATE,
        data=sparql,
        headers={"Content-Type": "application/sparql-update"},
        timeout=60,
    )
    if not r.ok:
        print("SPARQL UPDATE ERROR:", r.status_code)
        print("Server Response:", r.text)
    r.raise_for_status()


def validate_bzt001_slope() -> list[dict]:
    """
    Logic:
    - Find IfcRamp in GRAPH <urn:behig:ifc:model>
    - Read behig:slope_max and behig:isCovered_effective in GRAPH <urn:behig:metrics>
    - Limit = 0.12 if covered else 0.10
    - Violation if slope > limit
    """
    query = """
SELECT ?ramp ?slope ?covered ?limit WHERE {
  GRAPH <urn:behig:ifc:model> {
    ?ramp a ifc:IfcRamp .
  }
  GRAPH <urn:behig:metrics> {
    ?ramp behig:slope_max ?slope ;
          behig:isCovered_effective ?covered .
  }
  BIND( IF(?covered = "true"^^xsd:boolean, xsd:decimal("0.12"), xsd:decimal("0.10")) AS ?limit )
  FILTER( xsd:decimal(?slope) > ?limit )
}
"""
    res = sparql_select(query)

    rows = []
    for b in res.get("results", {}).get("bindings", []):
        rows.append(
            {
                "ramp_uri": b["ramp"]["value"],
                "slope_max": b["slope"]["value"],
                "isCovered_effective": b["covered"]["value"],
                "limit": b["limit"]["value"],
                "status": "FAIL",
                "rule": "BZT_001_RampenPruefung",
                "reason": "Slope exceeds limit (covered<=0.12, uncovered<=0.10).",
            }
        )
    return rows


def resolve_ramp_uri_by_globalid(global_id: str) -> str:
    query = f"""
    SELECT ?ramp WHERE {{
      GRAPH <{GRAPH_IFC}> {{
        ?ramp a ifc:IfcRamp ;
              ifc:globalId_IfcRoot ?gidNode .
        ?gidNode express:hasString "{global_id}" .
      }}
    }}
    """
    res = sparql_select(query)
    bindings = res["results"]["bindings"]
    if len(bindings) == 0:
        raise RuntimeError(f"No RDF IfcRamp found for GlobalId {global_id}")
    if len(bindings) > 1:
        raise RuntimeError(f"Multiple RDF IfcRamp found for GlobalId {global_id}")
    return bindings[0]["ramp"]["value"]


def delete_existing_metrics(ramp_uri: str):
    behig_ns = "http://example.org/BehiG_metrics/"
    update = f"""
    DELETE {{
      GRAPH <{GRAPH_METRICS}> {{
        <{ramp_uri}> ?p ?o .
      }}
    }}
    WHERE {{
      GRAPH <{GRAPH_METRICS}> {{
        <{ramp_uri}> ?p ?o .
        FILTER(STRSTARTS(STR(?p), "{behig_ns}"))
      }}
    }}
    """
    sparql_update(update)


# -------------------------
# Geometry helpers
# -------------------------

def _triangle_normal(a, b, c) -> Tuple[float, float, float]:
    ax, ay, az = a
    bx, by, bz = b
    cx, cy, cz = c
    ux, uy, uz = (bx - ax, by - ay, bz - az)
    vx, vy, vz = (cx - ax, cy - ay, cz - az)
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    n = math.sqrt(nx * nx + ny * ny + nz * nz)
    if n == 0.0:
        return (0.0, 0.0, 0.0)
    return (nx / n, ny / n, nz / n)


def _triangle_area(a, b, c) -> float:
    ax, ay, az = a
    bx, by, bz = b
    cx, cy, cz = c
    ux, uy, uz = (bx - ax, by - ay, bz - az)
    vx, vy, vz = (cx - ax, cy - ay, cz - az)
    cxp = uy * vz - uz * vy
    cyp = uz * vx - ux * vz
    czp = ux * vy - uy * vx
    return 0.5 * math.sqrt(cxp * cxp + cyp * cyp + czp * czp)


def _mesh_vertices_and_faces_world(element) -> Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int]]]:
    """
    Returns (world vertices, triangle faces) for the element body.
    """
    settings = ifcopenshell.geom.settings()
    settings.set(settings.USE_WORLD_COORDS, True)

    shape = ifcopenshell.geom.create_shape(settings, element)
    verts = shape.geometry.verts
    faces = shape.geometry.faces

    if not verts or len(verts) < 9:
        raise RuntimeError("No vertices generated for element geometry.")
    if not faces or len(faces) < 3:
        raise RuntimeError("No faces generated for element geometry.")

    v = []
    for i in range(0, len(verts), 3):
        v.append((float(verts[i]), float(verts[i + 1]), float(verts[i + 2])))

    f = []
    for i in range(0, len(faces), 3):
        f.append((int(faces[i]), int(faces[i + 1]), int(faces[i + 2])))

    return v, f


# -------------------------
# Slope computation (authority-grade)
# - slope from triangle normals (exact)
# - ignore tiny triangles (mesh artifacts)
# -------------------------

def compute_slope_top_surface_from_normals(
    verts_xyz: List[Tuple[float, float, float]],
    faces_tri: List[Tuple[int, int, int]],
    normal_z_threshold: float = 0.7,
    area_min_m2: float = 0.02,   # ignore tiny triangles (tune if needed)
) -> Tuple[float, str, float]:
    """
    Returns:
      slope_max_filtered, source, slope_max_raw

    For each upward-facing triangle:
      slope_ratio = sqrt(nx^2 + ny^2) / |nz|  (tan(theta))
    Then:
      slope_max_raw = max over all top triangles
      slope_max_filtered = max over top triangles with area >= area_min_m2
    """
    slope_max_raw = 0.0
    slope_max_filtered = 0.0
    used_any = False

    for i0, i1, i2 in faces_tri:
        a = verts_xyz[i0]
        b = verts_xyz[i1]
        c = verts_xyz[i2]

        nx, ny, nz = _triangle_normal(a, b, c)
        if nz < normal_z_threshold:
            continue

        if abs(nz) < 1e-12:
            continue

        used_any = True
        slope = math.sqrt(nx * nx + ny * ny) / abs(nz)

        if slope > slope_max_raw:
            slope_max_raw = slope

        area = _triangle_area(a, b, c)
        if area >= area_min_m2:
            if slope > slope_max_filtered:
                slope_max_filtered = slope

    if not used_any:
        raise RuntimeError("No usable top-surface triangles found for slope computation (check normal_z_threshold).")

    # If everything got filtered out (rare), fall back to raw rather than crashing.
    if slope_max_filtered == 0.0 and slope_max_raw > 0.0:
        slope_max_filtered = slope_max_raw

    return float(slope_max_filtered), "top_surface_normals_area_filtered", float(slope_max_raw)


# -------------------------
# Legacy slope fallback (kept to avoid workflow crashes)
# -------------------------

def _normalize2(vx: float, vy: float) -> Tuple[float, float]:
    n = math.sqrt(vx * vx + vy * vy)
    if n == 0.0:
        return 1.0, 0.0
    return vx / n, vy / n


def _principal_axis_xy(points: List[Tuple[float, float]]) -> Tuple[float, float]:
    if len(points) < 3:
        return 1.0, 0.0

    mx = sum(p[0] for p in points) / len(points)
    my = sum(p[1] for p in points) / len(points)

    a = 0.0
    b = 0.0
    c = 0.0
    for x, y in points:
        dx = x - mx
        dy = y - my
        a += dx * dx
        b += dx * dy
        c += dy * dy
    a /= len(points)
    b /= len(points)
    c /= len(points)

    disc = math.sqrt((a - c) * (a - c) + 4.0 * b * b)
    lam1 = (a + c + disc) / 2.0

    if abs(b) > 1e-12:
        vx = lam1 - c
        vy = b
    else:
        if a >= c:
            vx, vy = 1.0, 0.0
        else:
            vx, vy = 0.0, 1.0

    return _normalize2(vx, vy)


def compute_slope_max_ratio_from_mesh_legacy(
    verts_xyz: List[Tuple[float, float, float]],
    nbins: int = 40,
    min_dt: float = 1e-6,
) -> Tuple[float, str]:
    xy = [(x, y) for (x, y, z) in verts_xyz]
    vx, vy = _principal_axis_xy(xy)
    direction_source = "pca_xy_legacy"

    tz = []
    for x, y, z in verts_xyz:
        t = x * vx + y * vy
        tz.append((t, z))

    t_values = [t for (t, z) in tz]
    tmin, tmax = min(t_values), max(t_values)
    span = tmax - tmin
    if span <= min_dt:
        raise RuntimeError("Ramp projection span too small to compute slope.")

    bin_w = span / nbins
    bins: List[List[float]] = [[] for _ in range(nbins)]
    for t, z in tz:
        idx = int((t - tmin) / bin_w)
        if idx < 0:
            idx = 0
        if idx >= nbins:
            idx = nbins - 1
        bins[idx].append(z)

    samples: List[Tuple[float, float]] = []
    for i, zs in enumerate(bins):
        if not zs:
            continue
        t_center = tmin + (i + 0.5) * bin_w
        z_med = statistics.median(zs)
        samples.append((t_center, z_med))

    if len(samples) < 3:
        raise RuntimeError("Not enough binned samples to compute slope.")

    slope_max = 0.0
    for (t1, z1), (t2, z2) in zip(samples[:-1], samples[1:]):
        dt = t2 - t1
        if abs(dt) <= min_dt:
            continue
        slope = abs((z2 - z1) / dt)
        if slope > slope_max:
            slope_max = slope

    return float(slope_max), direction_source


# -------------------------
# Coverage computation (IfcSlab above ramp)
# -------------------------

def bbox_xyz(verts):
    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    zs = [v[2] for v in verts]
    return (min(xs), max(xs)), (min(ys), max(ys)), (min(zs), max(zs))


def boxes_overlap_1d(a_min, a_max, b_min, b_max, tol=0.0):
    return (a_min - tol) <= b_max and (b_min - tol) <= a_max


def is_ramp_covered_by_slabs(ifc, ramp_verts, gap_min=0.05, gap_max=2.0, xy_tol=0.02):
    (rx0, rx1), (ry0, ry1), (_rz0, rz1) = bbox_xyz(ramp_verts)
    ramp_top_z = rz1

    for slab in ifc.by_type("IfcSlab"):
        try:
            slab_verts, _ = _mesh_vertices_and_faces_world(slab)
        except Exception:
            continue

        (sx0, sx1), (sy0, sy1), (sz0, _sz1) = bbox_xyz(slab_verts)

        if not boxes_overlap_1d(rx0, rx1, sx0, sx1, tol=xy_tol):
            continue
        if not boxes_overlap_1d(ry0, ry1, sy0, sy1, tol=xy_tol):
            continue

        # slab bottom above ramp top within gap window
        if (ramp_top_z + gap_min) < sz0 < (ramp_top_z + gap_max):
            return True

    return False


# -------------------------
# Graph insertion
# -------------------------

def insert_metrics(
    ramp_uri: str,
    slope_max: float,
    walking_direction_source: str,
    covered_geometry: bool,
    covered_effective: bool,
):
    slope_str = f"{slope_max:.6f}".rstrip("0").rstrip(".") if slope_max is not None else "0"
    cov_geom_str = "true" if covered_geometry else "false"
    cov_eff_str = "true" if covered_effective else "false"

    update = f"""
    INSERT DATA {{
      GRAPH <{GRAPH_METRICS}> {{
        <{ramp_uri}>
          behig:slope_max "{slope_str}"^^xsd:decimal ;
          behig:slope_is_constant "true"^^xsd:boolean ;
          behig:crossfall_exists "false"^^xsd:boolean ;
          behig:clear_width_min_m "2.50"^^xsd:decimal ;
          behig:clear_height_min_m "2.50"^^xsd:decimal ;
          behig:isCovered_geometry "{cov_geom_str}"^^xsd:boolean ;
          behig:isCovered_effective "{cov_eff_str}"^^xsd:boolean ;
          behig:walking_direction_known "true"^^xsd:boolean ;
          behig:walking_direction_source "{walking_direction_source}"^^xsd:string .
      }}
    }}
    """
    sparql_update(update)


def main(ifc_path: str):
    ifc = ifcopenshell.open(ifc_path)

    ramps = ifc.by_type("IfcRamp")
    print(f"Found {len(ramps)} IfcRamp elements")

    for ramp in ramps:
        global_id = ramp.GlobalId
        print(f"Processing IfcRamp GlobalId={global_id}")

        ramp_uri = resolve_ramp_uri_by_globalid(global_id)
        print(f"  RDF URI = {ramp_uri}")

        verts, faces = _mesh_vertices_and_faces_world(ramp)

        # --- Slope ---
        try:
            slope_max, slope_source, slope_raw = compute_slope_top_surface_from_normals(
                verts,
                faces,
                normal_z_threshold=0.7,
                area_min_m2=0.02,
            )
            print(f"  slope_max_filtered = {slope_max:.6f} ({slope_max*100:.2f}%)")
            print(f"  slope_max_raw      = {slope_raw:.6f} ({slope_raw*100:.2f}%)")
            dir_source = slope_source
        except Exception as e:
            print(f"  WARNING: normal-based slope failed, falling back to legacy. Reason: {e}")
            slope_max, dir_source = compute_slope_max_ratio_from_mesh_legacy(verts)
            print(f"  slope_max_legacy   = {slope_max:.6f} ({slope_max*100:.2f}%)")

        # --- Coverage ---
        covered_geom = is_ramp_covered_by_slabs(ifc, verts, gap_min=0.05, gap_max=2.0, xy_tol=0.02)
        covered_effective = covered_geom
        print(f"  Covered (geometry) = {covered_geom}")

        delete_existing_metrics(ramp_uri)
        insert_metrics(
            ramp_uri,
            slope_max=slope_max,
            walking_direction_source=dir_source,
            covered_geometry=covered_geom,
            covered_effective=covered_effective,
        )
        print("  Metrics inserted")

    violations = validate_bzt001_slope()

    import json
    out_path = "bzt001_report.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"violations": violations}, f, indent=2)

    if violations:
        print(f"BZT_001: FAIL ({len(violations)} ramp(s) violated). Report: {out_path}")
        for v in violations:
            print(
                f"  - {v['ramp_uri']} slope={v['slope_max']} "
                f"covered={v['isCovered_effective']} limit={v['limit']}"
            )
    else:
        print(f"BZT_001: PASS. Report: {out_path}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1].strip():
        main(sys.argv[1])
    else:
        raise RuntimeError("Please provide an IFC file path as argument.")