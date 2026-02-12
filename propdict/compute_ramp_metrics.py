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


def _percentile(sorted_vals: List[float], p: float) -> float:
    if not sorted_vals:
        raise RuntimeError("Empty list in percentile()")
    if p <= 0.0:
        return sorted_vals[0]
    if p >= 1.0:
        return sorted_vals[-1]
    n = len(sorted_vals)
    x = (n - 1) * p
    i = int(math.floor(x))
    j = int(math.ceil(x))
    if i == j:
        return sorted_vals[i]
    t = x - i
    return sorted_vals[i] * (1.0 - t) + sorted_vals[j] * t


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
# Geometry / slope computation
# -------------------------

def _normalize2(vx: float, vy: float) -> Tuple[float, float]:
    n = math.sqrt(vx * vx + vy * vy)
    if n == 0.0:
        return 1.0, 0.0
    return vx / n, vy / n


def _principal_axis_xy(points: List[Tuple[float, float]]) -> Tuple[float, float]:
    """
    2D PCA major axis from XY points without numpy.
    Returns normalized (vx, vy).
    """
    if len(points) < 3:
        return 1.0, 0.0

    mx = sum(p[0] for p in points) / len(points)
    my = sum(p[1] for p in points) / len(points)

    a = 0.0  # var(x)
    b = 0.0  # cov(x,y)
    c = 0.0  # var(y)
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
    lam1 = (a + c + disc) / 2.0  # largest

    if abs(b) > 1e-12:
        vx = lam1 - c
        vy = b
    else:
        if a >= c:
            vx, vy = 1.0, 0.0
        else:
            vx, vy = 0.0, 1.0

    return _normalize2(vx, vy)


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


def compute_slope_ratio_top_surface(
    verts_xyz: List[Tuple[float, float, float]],
    faces_tri: List[Tuple[int, int, int]],
    normal_z_threshold: float = 0.7,
    p_lo: float = 0.05,
    p_hi: float = 0.95,
) -> Tuple[float, str]:
    """
    Robust slope estimate from upward-facing triangles only.
    Helps avoid vertical end caps / side faces inflating the slope.
    """
    top_idx = set()

    for i0, i1, i2 in faces_tri:
        a = verts_xyz[i0]
        b = verts_xyz[i1]
        c = verts_xyz[i2]
        nx, ny, nz = _triangle_normal(a, b, c)
        if nz >= normal_z_threshold:
            top_idx.add(i0)
            top_idx.add(i1)
            top_idx.add(i2)

    if len(top_idx) < 10:
        raise RuntimeError("Too few top-surface vertices after normal filtering.")

    top_verts = [verts_xyz[i] for i in top_idx]

    xy = [(x, y) for (x, y, z) in top_verts]
    vx, vy = _principal_axis_xy(xy)
    direction_source = "top_surface_pca_xy"

    tz = []
    for x, y, z in top_verts:
        t = x * vx + y * vy
        tz.append((t, z))
    tz.sort(key=lambda x: x[0])

    t_sorted = [t for (t, z) in tz]
    z_sorted_by_t = [z for (t, z) in tz]

    t_lo = _percentile(t_sorted, p_lo)
    t_hi = _percentile(t_sorted, p_hi)
    dt = t_hi - t_lo
    if dt <= 1e-6:
        raise RuntimeError("Projection span too small on top surface.")

    n = len(tz)
    i_lo = max(0, int((n - 1) * p_lo))
    i_hi = min(n - 1, int((n - 1) * p_hi))

    w = max(3, int(0.02 * n))

    lo_slice = z_sorted_by_t[max(0, i_lo - w): min(n, i_lo + w)]
    hi_slice = z_sorted_by_t[max(0, i_hi - w): min(n, i_hi + w)]
    if not lo_slice or not hi_slice:
        raise RuntimeError("Empty slice when computing robust z endpoints.")

    z_lo = statistics.median(lo_slice)
    z_hi = statistics.median(hi_slice)

    slope = abs((z_hi - z_lo) / dt)
    return float(slope), direction_source


def compute_slope_max_ratio_from_mesh_legacy(
    verts_xyz: List[Tuple[float, float, float]],
    nbins: int = 40,
    min_dt: float = 1e-6,
) -> Tuple[float, str]:
    """
    Your original approach (kept as fallback):
      1) PCA axis from ALL vertices XY
      2) project -> t
      3) bin -> median z
      4) take max abs(dz/dt) between bins
    This can be inflated by vertical faces/end caps, hence fallback only.
    """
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
# Graph insertion
# -------------------------

def insert_metrics(ramp_uri: str, slope_max: float, walking_direction_source: str):
    slope_str = f"{slope_max:.6f}".rstrip("0").rstrip(".") if slope_max is not None else "0"

    update = f"""
    INSERT DATA {{
      GRAPH <{GRAPH_METRICS}> {{
        <{ramp_uri}>
          behig:slope_max "{slope_str}"^^xsd:decimal ;
          behig:slope_is_constant "true"^^xsd:boolean ;
          behig:crossfall_exists "false"^^xsd:boolean ;
          behig:clear_width_min_m "2.50"^^xsd:decimal ;
          behig:clear_height_min_m "2.50"^^xsd:decimal ;
          behig:isCovered_geometry "false"^^xsd:boolean ;
          behig:isCovered_effective "false"^^xsd:boolean ;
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

        try:
            slope_max, dir_source = compute_slope_ratio_top_surface(verts, faces)
            print(f"  Computed slope_max (ratio) [TOP SURFACE] = {slope_max}")
        except Exception as e:
            # Do not crash workflow: fallback to legacy
            print(f"  WARNING: top-surface slope failed, falling back to legacy method. Reason: {e}")
            slope_max, dir_source = compute_slope_max_ratio_from_mesh_legacy(verts)
            print(f"  Computed slope_max (ratio) [LEGACY] = {slope_max}")

        delete_existing_metrics(ramp_uri)
        insert_metrics(ramp_uri, slope_max=slope_max, walking_direction_source=dir_source)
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
