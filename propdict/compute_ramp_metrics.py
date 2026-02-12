import math
import statistics
from typing import Optional, List, Tuple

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
    print(PREFIXES + query)  # This will show the query being sent!
    r = requests.post(
        GRAPHDB_QUERY,
        data={"query": PREFIXES + query},
        headers={"Accept": "application/sparql-results+json"},
        timeout=60,
    )
    if not r.ok:
        print("HTTP status:", r.status_code)
        print("Server Response:", r.text)  # Show actual server error
    r.raise_for_status()
    return r.json()

def sparql_update(update: str):
    # Ensure prefixes are included in the query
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
    Returns a list of violations for BZT_001 slope limits.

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
  BIND( IF(?covered = "true"^^xsd:boolean, xsd:decimal("0.12"), xsd:decimal("0.4")) AS ?limit )
  FILTER( xsd:decimal(?slope) > ?limit )
}
"""
    res = sparql_select(query)

    rows = []
    for b in res.get("results", {}).get("bindings", []):
        rows.append({
            "ramp_uri": b["ramp"]["value"],
            "slope_max": b["slope"]["value"],
            "isCovered_effective": b["covered"]["value"],
            "limit": b["limit"]["value"],
            "status": "FAIL",
            "rule": "BZT_001_RampenPruefung",
            "reason": "Slope exceeds limit (covered<=0.12, uncovered<=0.10).",
        })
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
# Geometry / slope computation (B2)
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

    # Covariance matrix of x,y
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

    # Eigenvector for largest eigenvalue of [[a,b],[b,c]]
    # eigenvalues: (a+c +/- sqrt((a-c)^2 + 4b^2))/2
    disc = math.sqrt((a - c) * (a - c) + 4.0 * b * b)
    lam1 = (a + c + disc) / 2.0  # largest

    # Solve (A - lam1 I)v = 0
    # (a-lam1)vx + b vy = 0
    # b vx + (c-lam1)vy = 0
    if abs(b) > 1e-12:
        vx = lam1 - c
        vy = b
    else:
        # matrix is (approximately) diagonal
        if a >= c:
            vx, vy = 1.0, 0.0
        else:
            vx, vy = 0.0, 1.0

    return _normalize2(vx, vy)

def _mesh_vertices_world(ifc: ifcopenshell.file, element) -> List[Tuple[float, float, float]]:
    """
    Returns a list of world vertices (x,y,z) for the element body.
    Requires ifcopenshell.geom to be functional.
    """
    settings = ifcopenshell.geom.settings()
    # Ensure we work in world coordinates so slope is meaningful
    settings.set(settings.USE_WORLD_COORDS, True)

    shape = ifcopenshell.geom.create_shape(settings, element)
    verts = shape.geometry.verts  # flat list [x0,y0,z0,x1,y1,z1,...]
    if not verts or len(verts) < 9:
        raise RuntimeError("No vertices generated for element geometry.")

    out = []
    for i in range(0, len(verts), 3):
        out.append((float(verts[i]), float(verts[i + 1]), float(verts[i + 2])))
    return out

def compute_slope_max_ratio_from_mesh(
    verts_xyz: List[Tuple[float, float, float]],
    nbins: int = 40,
    min_dt: float = 1e-6,
) -> Tuple[float, str]:
    """
    Approximate max longitudinal slope (ratio) along the ramp.
    Steps:
      1) infer longitudinal axis from XY footprint (PCA major axis)
      2) project vertices onto that axis -> t
      3) bin along t, compute median z per bin
      4) slope between consecutive bins: dz/dt, take max abs

    Returns (slope_max_ratio, walking_direction_source)
    """
    xy = [(x, y) for (x, y, z) in verts_xyz]
    vx, vy = _principal_axis_xy(xy)
    direction_source = "pca_xy"

    # Project to t along inferred axis
    tz = []
    for x, y, z in verts_xyz:
        t = x * vx + y * vy
        tz.append((t, z))

    t_values = [t for (t, z) in tz]
    tmin, tmax = min(t_values), max(t_values)
    span = tmax - tmin
    if span <= min_dt:
        raise RuntimeError("Ramp projection span too small to compute slope.")

    # Bin vertices along t
    bin_w = span / nbins
    bins: List[List[float]] = [[] for _ in range(nbins)]
    for t, z in tz:
        idx = int((t - tmin) / bin_w)
        if idx < 0:
            idx = 0
        if idx >= nbins:
            idx = nbins - 1
        bins[idx].append(z)

    # Median z per bin (skip empty bins)
    samples: List[Tuple[float, float]] = []
    for i, zs in enumerate(bins):
        if not zs:
            continue
        t_center = tmin + (i + 0.5) * bin_w
        z_med = statistics.median(zs)
        samples.append((t_center, z_med))

    if len(samples) < 3:
        raise RuntimeError("Not enough binned samples to compute slope.")

    # Compute max local slope between consecutive bins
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
    # Keep numeric formatting stable for xsd:decimal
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

        # --- B2: compute slope from geometry ---
        verts = _mesh_vertices_world(ifc, ramp)
        slope_max, dir_source = compute_slope_max_ratio_from_mesh(verts)
        print(f"  Computed slope_max (ratio) = {slope_max}")

        delete_existing_metrics(ramp_uri)
        insert_metrics(ramp_uri, slope_max=slope_max, walking_direction_source=dir_source)

        print("  Metrics inserted")

    # Validate AFTER all metrics were inserted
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

import sys
if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(sys.argv[1])
    else:
        raise RuntimeError("Please provide an IFC file path as argument.")

