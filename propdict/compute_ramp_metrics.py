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

    lo_slice = z_sorted_by_t[max(0]()
