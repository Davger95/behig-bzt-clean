from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from typing import Optional, List
from urllib.parse import unquote
from SPARQLWrapper import SPARQLWrapper, JSON
import os

router = APIRouter()

GRAPHDB_ENDPOINT = os.getenv("GRAPHDB_ENDPOINT", "http://127.0.0.1:7200/repositories/propdict2")

def _is_valid_iri(v: Optional[str]) -> bool:
    if not v: return False
    v = v.strip()
    if v.startswith("—"):  # em dash placeholder
        return False
    return v.startswith("http://") or v.startswith("https://")

@router.get("/ifc-class-properties/ping")
def ping():
    return {"ok": True, "endpoint": GRAPHDB_ENDPOINT}

@router.get("/ifc-class-properties")
def ifc_class_properties(
    class_uri: str = Query(..., alias="class_uri"),
    pset_uri: Optional[str] = Query(None, alias="pset_uri"),
    layer: Optional[str] = Query(None, alias="layer"),
    overrides: Optional[bool] = Query(False, alias="overrides"),
    usecase: Optional[List[str]] = Query(None, alias="usecase"),
    norm: Optional[List[str]] = Query(None, alias="norm"),
):
    """Liest USER ClassProperties (urn:propdict:user:classprops)."""
    class_uri = unquote(class_uri)
    pset_uri = unquote(pset_uri) if pset_uri else None
    layer = (layer or "").strip() or None
    has_pset = _is_valid_iri(pset_uri)

    # Filterbausteine
    flt_pset = f" ?cp <http://example.org/propdict#propertySet> <{pset_uri}> . " if has_pset else ""
    flt_layer = ""
    if layer in ("Harmonised", "Domain", "Organisational"):
        flt_layer = f" ?cp <http://example.org/propdict#catalogueLayer> <http://example.org/propdict#{layer}> . "

    flt_over = ""
    if overrides:
        flt_over = """
        FILTER EXISTS {
          ?cp ?ovp ?ovv .
          FILTER (?ovp IN (
            <http://example.org/propdict#allowedValueOverride>,
            <http://example.org/propdict#minInclusiveOverride>,
            <http://example.org/propdict#maxInclusiveOverride>,
            <http://example.org/propdict#patternOverride>
          ))
        }
        """

    flt_use = ""
    if usecase:
        vals = " ".join(f'"{u}"' for u in usecase if u.strip())
        if vals:
            flt_use = f"""
              FILTER EXISTS {{
                ?cp <http://example.org/propdict#useCase> ?uc .
                FILTER (STR(?uc) IN ({vals}))
              }}
            """

    flt_norm = ""
    if norm:
        vals = " ".join(f'"{n}"' for n in norm if n.strip())
        if vals:
            flt_norm = f"""
              FILTER EXISTS {{
                ?cp <http://example.org/propdict#norm> ?nm .
                FILTER (STR(?nm) IN ({vals}))
              }}
            """

    q = f"""
      PREFIX ex:   <http://example.org/propdict#>
      PREFIX dct:  <http://purl.org/dc/terms/>
      SELECT ?cp ?prop ?ps ?req ?layer
             ?av ?minI ?maxI ?pat
             (GROUP_CONCAT(DISTINCT ?uc;separator="|") AS ?useCases)
             (GROUP_CONCAT(DISTINCT ?nm;separator="|") AS ?norms)
      WHERE {{
        GRAPH <urn:propdict:user:classprops> {{
          ?cp a ex:ClassProperty ;
              ex:ofClass <{class_uri}> ;
              ex:appliesProperty ?prop .
          OPTIONAL {{ ?cp ex:propertySet ?ps }}
          OPTIONAL {{ ?cp ex:isRequired ?req }}
          OPTIONAL {{ ?cp ex:catalogueLayer ?layer }}
          OPTIONAL {{ ?cp ex:useCase ?uc }}
          OPTIONAL {{ ?cp ex:norm ?nm }}
          OPTIONAL {{ ?cp ex:allowedValueOverride ?av }}
          OPTIONAL {{ ?cp ex:minInclusiveOverride ?minI }}
          OPTIONAL {{ ?cp ex:maxInclusiveOverride ?maxI }}
          OPTIONAL {{ ?cp ex:patternOverride ?pat }}
          {flt_pset}
          {flt_layer}
          {flt_over}
          {flt_use}
          {flt_norm}
        }}
      }}
      GROUP BY ?cp ?prop ?ps ?req ?layer ?av ?minI ?maxI ?pat
      ORDER BY STR(?ps) STR(?prop)
    """
    s = SPARQLWrapper(GRAPHDB_ENDPOINT); s.setReturnFormat(JSON); s.setQuery(q)
    try:
        res = s.query().convert()
    except Exception as e:
        # Einheitlich JSON antworten – Browser bricht sonst ab
        return JSONResponse(status_code=502, content={"error": "SPARQL error", "detail": str(e)})

    items = []
    for b in res.get("results", {}).get("bindings", []):
        def g(key): return b.get(key, {}).get("value")
        items.append({
            "graph": "urn:propdict:user:classprops",
            "classPropertyUri": g("cp"),
            "propertyUri": g("prop"),
            "psetUri": g("ps"),
            "isRequired": True if g("req") in ("true", "1") else (False if g("req") in ("false","0") else None),
            "layer": g("layer").split("#")[-1] if g("layer") else None,
            "source": "user",
            "useCases": g("useCases").split("|") if g("useCases") else [],
            "norms": g("norms").split("|") if g("norms") else [],
            "overrides": {
                "allowedValues": [x for x in (g("av") or "").split("|") if x] if g("av") else None,
                "minInclusive": g("minI"),
                "maxInclusive": g("maxI"),
                "minExclusive": None,
                "maxExclusive": None,
                "pattern": g("pat"),
            }
        })
    return {"count": len(items), "items": items}
