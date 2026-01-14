from fastapi import FastAPI, Form, Request, Query, HTTPException, Body
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from rdflib import Graph, Namespace, RDF, RDFS, URIRef, Literal
from rdflib.namespace import OWL
from urllib.parse import unquote
from SPARQLWrapper import SPARQLWrapper, JSON
import os, re
from datetime import datetime
from typing import Any, Dict, Optional

app = FastAPI()

# Static + Templates
if os.path.isdir("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")
templates_dir = "templates" if os.path.isdir("templates") else "."
templates = Jinja2Templates(directory=templates_dir)

# Namespaces
EX   = Namespace("http://example.org/propdict#")
IFC  = Namespace("https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/class/")
BSDD = Namespace("https://identifier.buildingsmart.org/def/bsdd/")

# GraphDB SPARQL endpoint (READ)
GRAPHDB_ENDPOINT = os.getenv("GRAPHDB_ENDPOINT", "http://127.0.0.1:7200/repositories/propdict2")
CLASSPROP_GRAPH  = os.getenv("GRAPH_PROPS", "urn:propdict:user:properties")

def _slug(s: str) -> str:
    s = (s or "file").strip().lower()
    s = re.sub(r"[^a-z0-9._-]+", "-", s)
    return re.sub(r"-{2,}", "-", s).strip("-") or "file"

def _is_valid_iri(value: Optional[str]) -> bool:
    if not value: return False
    v = value.strip()
    if v.startswith("—"):  # em dash aus UI („— alle —“)
        return False
    return v.startswith("http://") or v.startswith("https://")

def _sparql(query: str):
    s = SPARQLWrapper(GRAPHDB_ENDPOINT)
    s.setReturnFormat(JSON)
    s.setQuery(query)
    try:
        return s.query().convert()
    except Exception as e:
        print("\n=== SPARQL DEBUG START ===")
        print(query)
        print("=== SPARQL DEBUG END ===\n")
        raise HTTPException(status_code=502, detail=f"SPARQL error: {e}")


# --- Write endpoints (Property/ClassProperty registrieren)
from app.api.graphdb_write import router as graphdb_write_router
app.include_router(graphdb_write_router)

# --- Hub: Browser (Drehscheibe)
@app.get("/browser", response_class=HTMLResponse)
async def browser_page(request: Request):
    return templates.TemplateResponse("browser.html", {"request": request})

# Root -> Browser
@app.get("/", response_class=HTMLResponse)
async def root_to_browser(request: Request):
    return templates.TemplateResponse("browser.html", {"request": request})

# --- IDS UI
@app.get("/ids", response_class=HTMLResponse)
async def ids_page(request: Request):
    return templates.TemplateResponse("ids.html", {"request": request})

# --- bSDD UI
@app.get("/bsdd", response_class=HTMLResponse)
async def bsdd_page(request: Request):
    return templates.TemplateResponse("bsdd.html", {"request": request})

# --- Health
@app.get("/health")
async def health(): return {"status": "ok"}

# ---------------------------
# IFC: Entities / Psets / Properties (READ)
# ---------------------------

@app.get("/ifc-entities")
async def get_ifc_entities():
    """
    Liefert IFC-Klassen aus beliebigen Quellen:
    - überall, wo bsdd:domainClass vorkommt (IFC/bSDD Graphs)
    - überall, wo ?class a bsdd:Class ist
    - im User-Graph via ex:ClassProperty/ex:ofClass
    Wählt als 'graph' nach Möglichkeit einen Domain-Graph, sonst den ClassProps-Graph.
    """
    q = """
      PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
      PREFIX ex:   <http://example.org/propdict#>

      SELECT ?class (SAMPLE(?g) AS ?gDomain)
      WHERE {{
        {{
          GRAPH ?g {{
            ?prop bsdd:domainClass ?class .
            FILTER(CONTAINS(STR(?class), "/Ifc"))
          }}
        }}
        UNION
        {{
          GRAPH ?g {{
            ?class a bsdd:Class .
            FILTER(CONTAINS(STR(?class), "/Ifc"))
          }}
        }}
        UNION
        {{
          GRAPH <{CLASSPROP_GRAPH}> {{
            ?cp a ex:ClassProperty ; ex:ofClass ?class .
            FILTER(CONTAINS(STR(?class), "/Ifc"))
          }}
          # hier gibt es kein ?g → SAMPLE(?g) bleibt ungebunden
        }}
        UNION
        {{
          # Fallback: IFC-Klassen nur über das IRI-Muster erkennen (ohne bSDD-Typisierung)
          GRAPH ?g {{
            ?class ?p ?o .
            # SPARQL/XSD-Regex: \\d ist ungültig → [0-9] verwenden!
            FILTER(REGEX(LCASE(STR(?class)), "/ifc/[0-9]+(\\\\.[0-9]+)?/class/ifc"))
          }}
        }}
      }}
      GROUP BY ?class
      ORDER BY STR(?class)
    """.format(CLASSPROP_GRAPH=CLASSPROP_GRAPH)

    js = _sparql(q)
    rows = js.get("results", {}).get("bindings", [])
    out, seen = [], set()
    for b in rows:
        cls = b.get("class", {}).get("value")
        if not cls or cls in seen:
            continue
        seen.add(cls)
        g_domain = b.get("gDomain", {}).get("value")
        graph_choice = g_domain or CLASSPROP_GRAPH
        label = cls.rsplit("/", 1)[-1]
        out.append({"label": label, "uri": cls, "graph": graph_choice})
    return JSONResponse(content=out)

@app.get("/ifc-psets")
async def get_ifc_psets(
    class_uri: str = Query(..., alias="class_uri"),
    graph_uri: str = Query(..., alias="graph_uri")
):
    """
    Vereinigt Psets aus allen Graphen (IFC/bSDD) + User-ClassProperties.
    """
    class_uri = unquote(class_uri)
    _ = unquote(graph_uri)  # wird hier nicht mehr eingeschränkt benutzt

    q = f"""
      PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
      PREFIX bsdd:  <https://identifier.buildingsmart.org/def/bsdd/>
      PREFIX ex:    <http://example.org/propdict#>

      SELECT DISTINCT ?pSet (COALESCE(?lbl, REPLACE(STR(?pSet), ".*/", "")) AS ?label)
      WHERE {{
        # IFC/bSDD (über ALLE Graphen)
        {{
          GRAPH ?g {{
            ?prop bsdd:domainClass <{class_uri}> ;
                  bsdd:propertySet ?pSet .
            OPTIONAL {{ ?pSet rdfs:label ?lbl }}
          }}
        }}
        UNION
        # User-ClassProperties mit ex:propertySet
        {{
          GRAPH <{CLASSPROP_GRAPH}> {{
            ?cp a ex:ClassProperty ;
                ex:ofClass <{class_uri}> ;
                ex:propertySet ?pSet .
          }}
          OPTIONAL {{ ?pSet rdfs:label ?lbl }}
        }}
      }}
      ORDER BY LCASE(?label)
    """
    js = _sparql(q)
    res = js.get("results", {}).get("bindings", [])
    items = [{"uri": b["pSet"]["value"], "label": b["label"]["value"]} for b in res if "pSet" in b]
    return {"status": "ok", "psets": items}

@app.get("/ifc-pset-properties")
async def get_ifc_pset_properties(
    class_uri: str = Query(..., alias="class_uri"),
    graph_uri: str = Query(..., alias="graph_uri"),
    pset_uri: Optional[str] = Query(None, alias="pset_uri"),
):
    """
    Beibehaltener Endpunkt für bSDD-Builder (arbeitet weiterhin mit FROM <graph_uri>).
    Achtung: ignoriert ungültige/placeholder pset_uri.
    """
    class_uri = unquote(class_uri); graph_uri = unquote(graph_uri)
    pset_uri = unquote(pset_uri) if pset_uri else None
    has_valid_pset = _is_valid_iri(pset_uri)

    if has_valid_pset:
        where = f"""
          ?prop <https://identifier.buildingsmart.org/def/bsdd/domainClass> <{class_uri}> ;
                <https://identifier.buildingsmart.org/def/bsdd/propertySet> <{pset_uri}> .
        """
    else:
        where = f"""
          ?prop <https://identifier.buildingsmart.org/def/bsdd/domainClass> <{class_uri}> .
          FILTER ( !EXISTS {{ ?prop <https://identifier.buildingsmart.org/def/bsdd/propertySet> ?_ps }} )
        """

    q = f"""
      PREFIX bsdd:  <https://identifier.buildingsmart.org/def/bsdd/>
      PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
      PREFIX ex:    <http://example.org/propdict#>
      SELECT ?prop (COALESCE(?lbl, REPLACE(STR(?prop), ".*/", "")) AS ?label) ?layer
      FROM <{graph_uri}>
      WHERE {{
        {where}
        OPTIONAL {{ ?prop rdfs:label ?lbl }}
        OPTIONAL {{ ?prop ex:catalogueLayer ?layer }}
      }}
      ORDER BY LCASE(COALESCE(?lbl, REPLACE(STR(?prop), ".*/", "")))
    """
    js = _sparql(q)
    rows = js.get("results", {}).get("bindings", [])
    return {"status": "ok", "properties": [
        {"uri": r["prop"]["value"], "label": r["label"]["value"], "layer": r.get("layer",{}).get("value")}
        for r in rows if "prop" in r and "label" in r
    ]}
@app.get("/ifc-class-all-properties")
async def ifc_class_all_properties(
    class_uri: str = Query(..., alias="class_uri"),
    graph_uri: str = Query(..., alias="graph_uri"),
    pset_uri: str | None = Query(None, alias="pset_uri"),
    source: str | None = Query(None, alias="source"),
):
    class_uri = unquote(class_uri)
    _ = unquote(graph_uri)

    pset_uri = unquote(pset_uri) if pset_uri else None
    valid_pset = _is_valid_iri(pset_uri)

    BSDD_SRC_OFF = "https://identifier.buildingsmart.org/def/bsdd/source"
    BSDD_SRC_EX  = "http://example.org/bsdd#source"

    pset_ifc = f"FILTER(?pset = <{pset_uri}>)" if valid_pset else ""
    pset_cp  = f"FILTER(?pset = <{pset_uri}>)" if valid_pset else ""
    src_filter = f'FILTER(?source = "{source}")' if source else ""

    q = f"""
      PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
      PREFIX bsdd:  <https://identifier.buildingsmart.org/def/bsdd/>
      PREFIX ex:    <http://example.org/propdict#>

      SELECT ?prop ?label ?pset ?origin ?source ?layer (GROUP_CONCAT(STR(?uc);separator='|') AS ?ucs)
      WHERE {{
        {{
          GRAPH ?g {{
            ?prop bsdd:domainClass <{class_uri}> .
            OPTIONAL {{ ?prop bsdd:propertySet ?pset . }}
            OPTIONAL {{ ?prop rdfs:label ?lbl . }}
            OPTIONAL {{ ?prop ex:catalogueLayer ?layer0 . }}
            OPTIONAL {{ ?prop ?srcP ?src0 . VALUES ?srcP {{ <{BSDD_SRC_OFF}> <{BSDD_SRC_EX}> }} }}
            OPTIONAL {{ ?prop ex:useCase ?uc . }}
            BIND("global" AS ?origin)
            BIND(COALESCE(?lbl, REPLACE(STR(?prop), ".*/", "")) AS ?label)
            BIND(COALESCE(?src0, "IFC") AS ?source)
            BIND(COALESCE(?layer0, "Harmonised") AS ?layer)
            {pset_ifc}
          }}
        }}
        UNION
        {{
          GRAPH <urn:propdict:user:classprops> {{
            ?cp a ex:ClassProperty ;
                ex:ofClass <{class_uri}> ;
                ex:appliesProperty ?prop .
            OPTIONAL {{ ?cp ex:propertySet ?pset }}
            OPTIONAL {{ ?cp ex:source ?src1 }}
            OPTIONAL {{ ?cp ex:catalogueLayer ?layer1 }}
            OPTIONAL {{ ?cp ex:useCase ?uc }}
          }}
          OPTIONAL {{
            GRAPH ?g2 {{
              OPTIONAL {{ ?prop rdfs:label ?lbl }}
              OPTIONAL {{ ?prop ex:catalogueLayer ?layer2 }}
              OPTIONAL {{ ?prop ex:source ?src2 }}
            }}
          }}
          BIND("classproperty" AS ?origin)
          BIND(COALESCE(?lbl, REPLACE(STR(?prop), ".*/", "")) AS ?label)
          BIND(COALESCE(?src1, ?src2, "user") AS ?source)
          BIND(COALESCE(?layer1, ?layer2) AS ?layer)
          {pset_cp}
        }}
        {src_filter}
      }}
      GROUP BY ?prop ?label ?pset ?origin ?source ?layer
      ORDER BY LCASE(?label)
    """

    js = _sparql(q)
    rows = js.get("results", {}).get("bindings", [])

    def split_ucs(x: Optional[str]):
        return [] if not x else [u for u in x.split("|") if u]

    out = []
    for b in rows:
        out.append({
            "uri": b.get("prop", {}).get("value"),
            "label": b.get("label", {}).get("value"),
            "pset": b.get("pset", {}).get("value"),
            "psetLabel": b.get("pset", {}).get("value", "").rsplit("/", 1)[-1] if b.get("pset") else None,
            "origin": b.get("origin", {}).get("value"),
            "source": b.get("source", {}).get("value"),
            "layer": b.get("layer", {}).get("value"),
            "useCases": split_ucs(b.get("ucs", {}).get("value")),
        })

    return {"count": len(out), "properties": out}


# ---------------------------
# IDS Export
# ---------------------------

from app.models.ids import IdsFile
from app.exporters.ids_xml import to_ids_xml
from app.validation.ids_rules import validate_ids

@app.post("/export/ids/validate")
async def export_ids_validate(ids: IdsFile):
    errors = validate_ids(ids)
    return {"ok": len(errors) == 0, "errors": errors}

@app.post("/export/ids")
async def export_ids(ids: IdsFile):
    errors = validate_ids(ids)
    if errors: raise HTTPException(422, detail={"errors": errors})
    xml = to_ids_xml(ids)
    title = getattr(ids.metadata, "title", None) or "ids"
    os.makedirs("submissions/ids", exist_ok=True)
    path = f"submissions/ids/{_slug(title)}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.ids"
    with open(path, "w", encoding="utf-8") as f: f.write(xml)
    return HTMLResponse(f"<p>Saved: {path}</p><pre>{xml}</pre>")

@app.post("/export/ids/download")
async def export_ids_download(ids: IdsFile):
    errors = validate_ids(ids)
    if errors: raise HTTPException(422, detail={"errors": errors})
    xml = to_ids_xml(ids)
    fn = f'{_slug(getattr(ids.metadata, "title", "ids"))}.ids'
    return Response(xml, media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="{fn}"'})

# ---------------------------
# bSDD Export
# ---------------------------

from app.validation.bsdd_rules import validate_bsdd
from app.exporters.bsdd_json import to_bsdd_json

@app.post("/export/bsdd/validate")
async def export_bsdd_validate(dic: Dict[str, Any] = Body(...)):
    dic = dict(dic) or {}
    dic.setdefault("ModelVersion", "2.0")
    errors = validate_bsdd(dic)
    return {"ok": len(errors) == 0, "errors": errors}

@app.post("/export/bsdd")
async def export_bsdd(dic: Dict[str, Any] = Body(...)):
    dic = dict(dic) or {}
    dic.setdefault("ModelVersion", "2.0")
    errors = validate_bsdd(dic)
    if errors: raise HTTPException(422, detail={"errors": errors})
    data = to_bsdd_json(dic)
    title = f'{data.get("OrganizationCode","ORG")}_{data.get("DictionaryCode","DICT")}_{data.get("DictionaryVersion","v")}'
    os.makedirs("submissions/bsdd", exist_ok=True)
    path = f"submissions/bsdd/{_slug(title)}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    import json
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return JSONResponse({"saved": path, "json": data})

@app.post("/export/bsdd/download")
async def export_bsdd_download(dic: Dict[str, Any] = Body(...)):
    dic = dict(dic) or {}
    dic.setdefault("ModelVersion", "2.0")
    errors = validate_bsdd(dic)
    if errors: raise HTTPException(422, detail={"errors": errors})
    data = to_bsdd_json(dic)
    import json
    body = json.dumps(data, ensure_ascii=False, indent=2)
    fn = f'{_slug(data.get("OrganizationCode","ORG"))}-{_slug(data.get("DictionaryCode","DICT"))}-{_slug(data.get("DictionaryVersion","v"))}.json'
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{fn}"'})

# Helper für bSDD-UI
@app.get("/bsdd/ifc-entities")
async def bsdd_ifc_entities():
    # nutzt die robustere Version von oben
    return await get_ifc_entities()
