import math
import statistics
import random
import os
from dataclasses import dataclass
from typing import Optional, List, Tuple, Dict

import ifcopenshell
import ifcopenshell.geom
import requests

GRAPHDB_QUERY = os.getenv("GRAPHDB_QUERY", "http://localhost:7200/repositories/ifc4x3_ADD2")
GRAPHDB_UPDATE = os.getenv("GRAPHDB_UPDATE", "http://localhost:7200/repositories/ifc4x3_ADD2/statements")
GRAPH_IFC = os.getenv("GRAPH_IFC", "urn:behig:model")
GRAPH_METRICS = os.getenv("GRAPH_METRICS", "urn:behig:metrics")

PREFIXES = """
PREFIX ifc: <http://standards.buildingsmart.org/IFC/DEV/IFC4/ADD2_TC1/OWL#>
PREFIX express: <https://w3id.org/express#>
PREFIX behig: <http://example.org/BehiG_metrics/>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
"""

# ------------------------------------------------------------
# SPARQL helpers
# ------------------------------------------------------------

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
    Returns a list of violations for BZT_001 slope limits.

    Logic:
    - Find IfcRamp in GRAPH <urn:behig:model>
    - Read behig:slope_max and behig:isCovered_effective in GRAPH <urn:behig:metrics>
    - Limit = 0.12 if covered else 0.10
    - Violation if slope > limit
    """
    query = """
SELECT ?ramp ?slope ?covered ?limit WHERE {
  GRAPH <urn:behig:model> {
    ?ramp a ifc:IfcRamp .
  }
  GRAPH <urn:behig:metrics> {
    ?ramp behig:slope_max ?slope ;
          behig:isCovered_effective ?covered .
  }
  BIND(
    IF(?covered = "true"^^xsd:boolean,
       xsd:decimal("0.12"),
       xsd:decimal("0.10")
    ) AS ?limit
  )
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


# ------------------------------------------------------------
# Geometry helpers
# ------------------------------------------------------------

@dataclass
class Triangle:
    p1: Tuple[float, float, float]
    p2: Tuple[float, float, float]
    p3: Tuple[float, float, float]
    centroid: Tuple[float, float, float]
    normal: Tuple[float, float, float]
    area_3d: float
    area_xy: float
    bbox_xy: Tuple[float, float, float, float]
    zmin: float
    zmax: float


@dataclass
class SlopeResult:
    slope_global_ratio: float
    slope_p95_local_ratio: float
    slope_written_ratio: float
    walking_direction_source: str
    slope_method: str
    slope_is_constant: bool


@dataclass
class CoverageResult:
    coverage_ratio: float
    is_covered_geometry: bool
    is_covered_effective: bool
    clear_height_min_m: Optional[float]
    clear_height_median_m: Optional[float]
    candidate_object_count: int
    sample_count: int


def v_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def v_dot(a, b):
    return a[0]*b[0] + a[1]*b[1] + a[2]*b[2]


def v_cross(a, b):
    return (
        a[1]*b[2] - a[2]*b[1],
        a[2]*b[0] - a[0]*b[2],
        a[0]*b[1] - a[1]*b[0],
    )


def v_len(v):
    return math.sqrt(v_dot(v, v))


def v_norm(v):
    n = v_len(v)
    if n == 0:
        return (0.0, 0.0, 0.0)
    return (v[0]/n, v[1]/n, v[2]/n)


def triangle_area_3d(p1, p2, p3):
    return 0.5 * v_len(v_cross(v_sub(p2, p1), v_sub(p3, p1)))


def triangle_area_xy(p1, p2, p3):
    x1, y1 = p1[0], p1[1]
    x2, y2 = p2[0], p2[1]
    x3, y3 = p3[0], p3[1]
    return abs((x2 - x1)*(y3 - y1) - (x3 - x1)*(y2 - y1)) * 0.5


def triangle_centroid(p1, p2, p3):
    return (
        (p1[0] + p2[0] + p3[0]) / 3.0,
        (p1[1] + p2[1] + p3[1]) / 3.0,
        (p1[2] + p2[2] + p3[2]) / 3.0,
    )


def triangle_bbox_xy(p1, p2, p3):
    xs = [p1[0], p2[0], p3[0]]
    ys = [p1[1], p2[1], p3[1]]
    return (min(xs), min(ys), max(xs), max(ys))


def point_in_bbox_xy(x, y, bbox):
    return bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]


def bboxes_intersect_xy(a, b):
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def mesh_triangles_world(element) -> List[Triangle]:
    settings = ifcopenshell.geom.settings()
    settings.set(settings.USE_WORLD_COORDS, True)

    shape = ifcopenshell.geom.create_shape(settings, element)
    verts = shape.geometry.verts
    faces = shape.geometry.faces

    if not verts or len(verts) < 9:
        raise RuntimeError(f"No vertices generated for {element.is_a()} {getattr(element, 'GlobalId', '?')}")

    xyz = []
    for i in range(0, len(verts), 3):
        xyz.append((float(verts[i]), float(verts[i+1]), float(verts[i+2])))

    triangles = []
    for i in range(0, len(faces), 3):
        i1, i2, i3 = faces[i], faces[i+1], faces[i+2]
        p1, p2, p3 = xyz[i1], xyz[i2], xyz[i3]

        n = v_cross(v_sub(p2, p1), v_sub(p3, p1))
        n = v_norm(n)
        area3 = triangle_area_3d(p1, p2, p3)
        areaxy = triangle_area_xy(p1, p2, p3)
        cent = triangle_centroid(p1, p2, p3)
        bbox = triangle_bbox_xy(p1, p2, p3)
        zmin = min(p1[2], p2[2], p3[2])
        zmax = max(p1[2], p2[2], p3[2])

        if area3 <= 1e-10:
            continue

        triangles.append(Triangle(
            p1=p1,
            p2=p2,
            p3=p3,
            centroid=cent,
            normal=n,
            area_3d=area3,
            area_xy=areaxy,
            bbox_xy=bbox,
            zmin=zmin,
            zmax=zmax
        ))

    if not triangles:
        raise RuntimeError(f"No valid triangles produced for {element.is_a()} {getattr(element, 'GlobalId', '?')}")
    return triangles


def weighted_percentile(values: List[float], weights: List[float], q: float) -> float:
    pairs = sorted(zip(values, weights), key=lambda x: x[0])
    total = sum(w for _, w in pairs)
    if total <= 0:
        raise RuntimeError("Invalid total weight for weighted percentile.")

    threshold = total * q
    running = 0.0
    for v, w in pairs:
        running += w
        if running >= threshold:
            return v
    return pairs[-1][0]


def weighted_linear_regression(xs: List[float], ys: List[float], ws: List[float]) -> Tuple[float, float]:
    """
    Weighted regression y = a + b*x
    Returns (a, b)
    """
    sw = sum(ws)
    if sw <= 0:
        raise RuntimeError("Invalid weights in regression.")

    mx = sum(w*x for x, w in zip(xs, ws)) / sw
    my = sum(w*y for y, w in zip(ys, ws)) / sw

    sxx = sum(w * (x - mx) * (x - mx) for x, w in zip(xs, ws))
    sxy = sum(w * (x - mx) * (y - my) for x, y, w in zip(xs, ys, ws))

    if abs(sxx) < 1e-12:
        raise RuntimeError("Degenerate regression: insufficient x spread.")
    b = sxy / sxx
    a = my - b * mx
    return a, b


def infer_longitudinal_direction_from_triangles(tris: List[Triangle]) -> Tuple[float, float]:
    """
    PCA on top-face centroids in XY.
    """
    points = [(t.centroid[0], t.centroid[1], t.area_xy if t.area_xy > 0 else t.area_3d) for t in tris]
    if len(points) < 2:
        return (1.0, 0.0)

    sw = sum(w for _, _, w in points)
    mx = sum(x*w for x, _, w in points) / sw
    my = sum(y*w for _, y, w in points) / sw

    a = 0.0
    b = 0.0
    c = 0.0
    for x, y, w in points:
        dx = x - mx
        dy = y - my
        a += w * dx * dx
        b += w * dx * dy
        c += w * dy * dy
    a /= sw
    b /= sw
    c /= sw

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

    n = math.sqrt(vx*vx + vy*vy)
    if n == 0:
        return (1.0, 0.0)
    return (vx/n, vy/n)


def select_walkable_top_triangles(triangles: List[Triangle]) -> List[Triangle]:
    """
    Keep only upward-facing triangles near the upper surface of the ramp.
    This is much safer than using all vertices.
    """
    upward = [t for t in triangles if t.normal[2] > 0.70 and t.area_xy > 1e-8]
    if not upward:
        raise RuntimeError("No upward-facing triangles found for ramp.")

    zc = [t.centroid[2] for t in upward]
    ws = [t.area_xy if t.area_xy > 0 else t.area_3d for t in upward]
    z_thresh = weighted_percentile(zc, ws, 0.60)

    top = [t for t in upward if t.centroid[2] >= z_thresh]

    if len(top) < 2:
        top = upward

    return top


def compute_slope_from_top_triangles(top_tris: List[Triangle]) -> SlopeResult:
    """
    More robust slope logic:
    - infer walking direction only from top triangles
    - compute global slope by weighted linear regression on top-face centroids
    - compute local slopes between ordered bins
    - choose a safe written value
    """
    dx, dy = infer_longitudinal_direction_from_triangles(top_tris)

    ts = []
    zs = []
    ws = []

    for t in top_tris:
        cx, cy, cz = t.centroid
        proj = cx * dx + cy * dy
        ts.append(proj)
        zs.append(cz)
        ws.append(t.area_xy if t.area_xy > 0 else t.area_3d)

    _, b = weighted_linear_regression(ts, zs, ws)
    slope_global = abs(b)

    # Build binned local profile from top-face centroids
    tmin = min(ts)
    tmax = max(ts)
    span = tmax - tmin
    if span <= 1e-6:
        raise RuntimeError("Ramp top triangles have insufficient longitudinal extent.")

    nbins = min(24, max(8, len(top_tris) // 2))
    bin_w = span / nbins
    bins: List[List[Tuple[float, float, float]]] = [[] for _ in range(nbins)]

    for t, z, w in zip(ts, zs, ws):
        idx = int((t - tmin) / bin_w)
        if idx < 0:
            idx = 0
        if idx >= nbins:
            idx = nbins - 1
        bins[idx].append((t, z, w))

    samples = []
    for i, bucket in enumerate(bins):
        if not bucket:
            continue
        sw = sum(w for _, _, w in bucket)
        t_avg = sum(t*w for t, _, w in bucket) / sw
        z_avg = sum(z*w for _, z, w in bucket) / sw
        samples.append((t_avg, z_avg))

    if len(samples) < 3:
        slope_p95 = slope_global
    else:
        localslopes = []
        localweights = []
        for (t1, z1), (t2, z2) in zip(samples[:-1], samples[1:]):
            dt = t2 - t1
            if abs(dt) <= 1e-6:
                continue
            s = abs((z2 - z1) / dt)
            localslopes.append(s)
            localweights.append(abs(dt))
        if localslopes:
            slope_p95 = weighted_percentile(localslopes, localweights, 0.95)
        else:
            slope_p95 = slope_global

    # Constantity check
    # If local p95 is close to global slope, treat it as constant enough
    slope_is_constant = abs(slope_p95 - slope_global) <= 0.02

    # Safe written value:
    # - if ramp is reasonably constant -> use global slope
    # - otherwise use the more conservative of global and p95 local
    if slope_is_constant:
        slope_written = slope_global
        method = "top_surface_weighted_regression"
    else:
        slope_written = max(slope_global, slope_p95)
        method = "top_surface_regression_plus_local_p95"

    return SlopeResult(
        slope_global_ratio=float(slope_global),
        slope_p95_local_ratio=float(slope_p95),
        slope_written_ratio=float(slope_written),
        walking_direction_source="top_surface_pca_xy",
        slope_method=method,
        slope_is_constant=slope_is_constant,
    )


def random_point_in_triangle_xy_with_z(tri: Triangle) -> Tuple[float, float, float]:
    """
    Uniform random point in the triangle in 3D using barycentric coordinates.
    """
    r1 = random.random()
    r2 = random.random()
    if r1 + r2 > 1.0:
        r1 = 1.0 - r1
        r2 = 1.0 - r2
    a = 1.0 - r1 - r2
    b = r1
    c = r2

    x = a*tri.p1[0] + b*tri.p2[0] + c*tri.p3[0]
    y = a*tri.p1[1] + b*tri.p2[1] + c*tri.p3[1]
    z = a*tri.p1[2] + b*tri.p2[2] + c*tri.p3[2]
    return (x, y, z)


def sample_points_on_top_surface(top_tris: List[Triangle], target_samples: int = 250) -> List[Tuple[float, float, float]]:
    areas = [t.area_3d for t in top_tris]
    total_area = sum(areas)
    if total_area <= 0:
        raise RuntimeError("Invalid top surface area.")

    samples = []
    for tri, area in zip(top_tris, areas):
        n = max(1, int(round(target_samples * area / total_area)))
        for _ in range(n):
            samples.append(random_point_in_triangle_xy_with_z(tri))

    return samples


def xy_barycentric_coords(tri: Triangle, x: float, y: float) -> Optional[Tuple[float, float, float]]:
    x1, y1 = tri.p1[0], tri.p1[1]
    x2, y2 = tri.p2[0], tri.p2[1]
    x3, y3 = tri.p3[0], tri.p3[1]

    denom = ((y2 - y3)*(x1 - x3) + (x3 - x2)*(y1 - y3))
    if abs(denom) < 1e-12:
        return None

    l1 = ((y2 - y3)*(x - x3) + (x3 - x2)*(y - y3)) / denom
    l2 = ((y3 - y1)*(x - x3) + (x1 - x3)*(y - y3)) / denom
    l3 = 1.0 - l1 - l2

    eps = 1e-9
    if l1 >= -eps and l2 >= -eps and l3 >= -eps:
        return (l1, l2, l3)
    return None


def z_at_xy_on_triangle(tri: Triangle, x: float, y: float) -> Optional[float]:
    bary = xy_barycentric_coords(tri, x, y)
    if bary is None:
        return None

    l1, l2, l3 = bary
    z = l1*tri.p1[2] + l2*tri.p2[2] + l3*tri.p3[2]
    return z


def mesh_bbox_xy_and_z(tris: List[Triangle]) -> Tuple[Tuple[float, float, float, float], float, float]:
    xs = []
    ys = []
    zmins = []
    zmaxs = []
    for t in tris:
        xs.extend([t.p1[0], t.p2[0], t.p3[0]])
        ys.extend([t.p1[1], t.p2[1], t.p3[1]])
        zmins.append(t.zmin)
        zmaxs.append(t.zmax)
    return (min(xs), min(ys), max(xs), max(ys)), min(zmins), max(zmaxs)


def is_candidate_covering_element(element) -> bool:
    """
    Exclude obvious non-cover objects and the ramp itself.
    Keep this broad because the user wants coverage by any other object.
    """
    bad = {
        "IfcOpeningElement",
        "IfcSpace",
        "IfcAnnotation",
        "IfcGrid",
        "IfcVirtualElement",
        "IfcProject",
        "IfcSite",
    }
    return element.is_a() not in bad


def build_cover_candidate_triangles(ifc, ramp, ramp_bbox_xy, ramp_zmax) -> List[Triangle]:
    candidates = []

    for el in ifc.by_type("IfcProduct"):
        if el.id() == ramp.id():
            continue
        if not is_candidate_covering_element(el):
            continue

        try:
            tris = mesh_triangles_world(el)
        except Exception:
            continue

        bbox_xy, zmin, zmax = mesh_bbox_xy_and_z(tris)

        # Must overlap in plan and be at least somewhat above the ramp
        if not bboxes_intersect_xy(bbox_xy, ramp_bbox_xy):
            continue
        if zmax <= ramp_zmax + 0.20:
            continue

        # Keep only triangles that could possibly intersect a vertical ray above ramp points
        for tri in tris:
            if tri.area_xy <= 1e-9:
                continue
            if tri.zmax <= ramp_zmax + 0.20:
                continue
            if not bboxes_intersect_xy(tri.bbox_xy, ramp_bbox_xy):
                continue
            candidates.append(tri)

    return candidates


def compute_coverage_for_ramp(
    ifc,
    ramp,
    top_tris: List[Triangle],
    min_cover_ratio: float = 0.80,
    min_clearance_m: float = 2.0,
    max_clearance_m: float = 10.0,
    target_samples: int = 300,
) -> CoverageResult:
    """
    Coverage logic:
    - sample points on the ramp top surface
    - look for any other object triangle above each sample point
    - point is considered covered if there is a valid z-above within clearance range
    - ramp is effectively covered if >= 80% of points are covered
    """
    ramp_bbox_xy, _, ramp_zmax = mesh_bbox_xy_and_z(top_tris)
    cover_tris = build_cover_candidate_triangles(ifc, ramp, ramp_bbox_xy, ramp_zmax)

    samples = sample_points_on_top_surface(top_tris, target_samples=target_samples)

    covered_count = 0
    clearances = []

    for x, y, z_ramp in samples:
        best_above = None

        for tri in cover_tris:
            if not point_in_bbox_xy(x, y, tri.bbox_xy):
                continue
            if tri.zmax <= z_ramp + min_clearance_m:
                continue

            z_cover = z_at_xy_on_triangle(tri, x, y)
            if z_cover is None:
                continue

            clearance = z_cover - z_ramp
            if clearance < min_clearance_m:
                continue
            if clearance > max_clearance_m:
                continue

            if best_above is None or z_cover < best_above:
                best_above = z_cover

        if best_above is not None:
            covered_count += 1
            clearances.append(best_above - z_ramp)

    sample_count = len(samples)
    coverage_ratio = covered_count / sample_count if sample_count else 0.0
    is_covered = coverage_ratio >= min_cover_ratio

    clear_height_min = min(clearances) if clearances else None
    clear_height_median = statistics.median(clearances) if clearances else None

    return CoverageResult(
        coverage_ratio=float(coverage_ratio),
        is_covered_geometry=is_covered,
        is_covered_effective=is_covered,
        clear_height_min_m=float(clear_height_min) if clear_height_min is not None else None,
        clear_height_median_m=float(clear_height_median) if clear_height_median is not None else None,
        candidate_object_count=len(cover_tris),
        sample_count=sample_count,
    )


# ------------------------------------------------------------
# Metrics insertion
# ------------------------------------------------------------

def fmt_decimal(val: Optional[float], ndigits: int = 6) -> str:
    if val is None:
        return "0"
    return f"{val:.{ndigits}f}".rstrip("0").rstrip(".")


def insert_metrics(
    ramp_uri: str,
    slope: SlopeResult,
    coverage: CoverageResult,
):
    clear_height_min_str = fmt_decimal(coverage.clear_height_min_m if coverage.clear_height_min_m is not None else 0.0)
    clear_height_med_str = fmt_decimal(coverage.clear_height_median_m if coverage.clear_height_median_m is not None else 0.0)

    update = f"""
    INSERT DATA {{
      GRAPH <{GRAPH_METRICS}> {{
        <{ramp_uri}>
          behig:slope_max "{fmt_decimal(slope.slope_written_ratio)}"^^xsd:decimal ;
          behig:slope_global "{fmt_decimal(slope.slope_global_ratio)}"^^xsd:decimal ;
          behig:slope_local_p95 "{fmt_decimal(slope.slope_p95_local_ratio)}"^^xsd:decimal ;
          behig:slope_is_constant "{str(slope.slope_is_constant).lower()}"^^xsd:boolean ;
          behig:slope_method "{slope.slope_method}"^^xsd:string ;
          behig:crossfall_exists "false"^^xsd:boolean ;
          behig:clear_width_min_m "2.50"^^xsd:decimal ;
          behig:clear_height_min_m "{clear_height_min_str}"^^xsd:decimal ;
          behig:clear_height_median_m "{clear_height_med_str}"^^xsd:decimal ;
          behig:isCovered_geometry "{str(coverage.is_covered_geometry).lower()}"^^xsd:boolean ;
          behig:isCovered_effective "{str(coverage.is_covered_effective).lower()}"^^xsd:boolean ;
          behig:coverage_ratio "{fmt_decimal(coverage.coverage_ratio)}"^^xsd:decimal ;
          behig:coverage_candidate_triangles "{coverage.candidate_object_count}"^^xsd:integer ;
          behig:coverage_sample_count "{coverage.sample_count}"^^xsd:integer ;
          behig:walking_direction_known "true"^^xsd:boolean ;
          behig:walking_direction_source "{slope.walking_direction_source}"^^xsd:string .
      }}
    }}
    """
    sparql_update(update)


# ------------------------------------------------------------
# Main
# ------------------------------------------------------------

def main(ifc_path: str):
    random.seed(42)  # reproducible sampling
    ifc = ifcopenshell.open(ifc_path)

    ramps = ifc.by_type("IfcRamp")
    print(f"Found {len(ramps)} IfcRamp elements")

    ramp_metrics_rows = []

    for ramp in ramps:
        global_id = ramp.GlobalId
        print(f"Processing IfcRamp GlobalId={global_id}")

        ramp_uri = resolve_ramp_uri_by_globalid(global_id)
        print(f"  RDF URI = {ramp_uri}")

        # Geometry
        all_tris = mesh_triangles_world(ramp)
        top_tris = select_walkable_top_triangles(all_tris)

        # Robust slope
        slope = compute_slope_from_top_triangles(top_tris)
        print(f"  slope_global_ratio   = {slope.slope_global_ratio:.6f}")
        print(f"  slope_local_p95      = {slope.slope_p95_local_ratio:.6f}")
        print(f"  slope_written_ratio  = {slope.slope_written_ratio:.6f}")
        print(f"  slope_is_constant    = {slope.slope_is_constant}")
        print(f"  slope_method         = {slope.slope_method}")

        # Robust coverage
        coverage = compute_coverage_for_ramp(
            ifc=ifc,
            ramp=ramp,
            top_tris=top_tris,
            min_cover_ratio=0.80,
            min_clearance_m=2.0,
            max_clearance_m=10.0,
            target_samples=300,
        )
        print(f"  coverage_ratio       = {coverage.coverage_ratio:.6f}")
        print(f"  isCovered_geometry   = {coverage.is_covered_geometry}")
        print(f"  isCovered_effective  = {coverage.is_covered_effective}")
        print(f"  clear_height_min_m   = {coverage.clear_height_min_m}")
        print(f"  candidate_triangles  = {coverage.candidate_object_count}")
        print(f"  sample_count         = {coverage.sample_count}")

        delete_existing_metrics(ramp_uri)
        insert_metrics(ramp_uri, slope=slope, coverage=coverage)
        print("  Metrics inserted")

        limit = 0.12 if coverage.is_covered_effective else 0.10
        status = "FAIL" if slope.slope_written_ratio > limit else "PASS"

        ramp_metrics_rows.append({
            "global_id": global_id,
            "ramp_uri": ramp_uri,
            "slope_global_ratio": slope.slope_global_ratio,
            "slope_local_p95_ratio": slope.slope_p95_local_ratio,
            "slope_written_ratio": slope.slope_written_ratio,
            "slope_is_constant": slope.slope_is_constant,
            "slope_method": slope.slope_method,
            "walking_direction_source": slope.walking_direction_source,
            "coverage_ratio": coverage.coverage_ratio,
            "isCovered_geometry": coverage.is_covered_geometry,
            "isCovered_effective": coverage.is_covered_effective,
            "clear_height_min_m": coverage.clear_height_min_m,
            "clear_height_median_m": coverage.clear_height_median_m,
            "coverage_candidate_triangles": coverage.candidate_object_count,
            "coverage_sample_count": coverage.sample_count,
            "bzt001_limit": limit,
            "bzt001_status": status
        })

    # Validate AFTER all metrics were inserted
    violations = validate_bzt001_slope()

    import json
    out_path = "bzt001_report.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"violations": violations}, f, indent=2)

    metrics_out_path = "ramp_metrics_report.json"
    with open(metrics_out_path, "w", encoding="utf-8") as f:
        json.dump({"ramps": ramp_metrics_rows}, f, indent=2)

    print(f"Wrote metrics report: {metrics_out_path}")
    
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