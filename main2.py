from fastapi import FastAPI, Form, Request, Query, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from rdflib import Graph, Namespace, RDF, RDFS, URIRef, Literal
from rdflib.namespace import OWL
from urllib.parse import unquote
from SPARQLWrapper import SPARQLWrapper, JSON
import os, re
from datetime import datetime

app = FastAPI()
if os.path.isdir("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")
templates_dir = "templates" if os.path.isdir("templates") else "."
templates = Jinja2Templates(directory=templates_dir)

EX = Namespace("http://example.org/propdict#")
IFC = Namespace("https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/class/")
BSDD = Namespace("https://identifier.buildingsmart.org/def/bsdd/")
GRAPHDB_ENDPOINT = os.getenv("GRAPHDB_ENDPOINT", "http://localhost:7200/repositories/propdict2")

def _slug(s: str) -> str:
    s = (s or "file").strip().lower()
    s = re.sub(r"[^a-z0-9._-]+", "-", s)
    return re.sub(r"-{2,}", "-", s).strip("-") or "file"

@app.get("/", response_class=HTMLResponse)
async def get_form(request: Request):
    return templates.TemplateResponse("form2.html", {"request": request})

@app.post("/submit", response_class=HTMLResponse)
async def submit_class(
    request: Request,
    class_name: str = Form(...),
    class_label: str = Form(...),
    layer: str = Form(...),
    superclass: str = Form(...),
    reference: str = Form(""),
    required_properties: str = Form(""),
    optional_properties: str = Form("")
):
    g = Graph()
    g.bind("ex", EX); g.bind("ifc", IFC); g.bind("bsdd", BSDD); g.bind("owl", OWL); g.bind("rdfs", RDFS)
    class_uri = EX[class_name]
    g.add((class_uri, RDF.type, OWL.Class))
    g.add((class_uri, RDFS.label, Literal(class_label)))
    g.add((class_uri, RDFS.subClassOf, URIRef(superclass)))
    g.add((class_uri, EX.catalogueLayer, EX[layer]))
    if layer == "Harmonised" and reference.strip():
        g.add((class_uri, EX.referenceDocument, Literal(reference)))
    for prop in required_properties.split(","):
        p = prop.strip()
        if p: g.add((class_uri, EX.requiresProperty, BSDD[p]))
    for prop in optional_properties.split(","):
        p = prop.strip()
        if p: g.add((class_uri, EX.optionalProperty, BSDD[p]))
    os.makedirs("submissions", exist_ok=True)
    g.serialize(destination=f"submissions/{class_name}.ttl", format="turtle")
    return templates.TemplateResponse("form2.html", {"request": request, "message": f"✅ Saved {class_name}.ttl"})

@app.get("/health")
async def health(): return {"status": "ok"}

@app.get("/ifc-entities")
async def get_ifc_entities():
    s = SPARQLWrapper(GRAPHDB_ENDPOINT); s.setReturnFormat(JSON)
    s.setQuery("""
      PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
      SELECT DISTINCT ?g ?class (REPLACE(STR(?class), ".*/", "") AS ?label)
      WHERE { GRAPH ?g { ?class a bsdd:Class . FILTER(CONTAINS(STR(?class), "/Ifc")) } }
      ORDER BY ?label
    """)
    res = s.query().convert()
    return JSONResponse(content=[
        {"label": b["label"]["value"], "uri": b["class"]["value"], "graph": b["g"]["value"]}
        for b in res["results"]["bindings"]
    ])

@app.get("/ifc-psets")
async def get_ifc_psets(class_uri: str = Query(..., alias="class_uri"),
                        graph_uri: str = Query(..., alias="graph_uri")):
    class_uri = unquote(class_uri); graph_uri = unquote(graph_uri)
    q = f"""
      PREFIX bsdd:  <https://identifier.buildingsmart.org/def/bsdd/>
      PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
      SELECT ?pSet (COALESCE(?pSetLabel, REPLACE(STR(?pSet), ".*/", "")) AS ?label)
             (COUNT(DISTINCT ?prop) AS ?count)
      FROM <{graph_uri}>
      WHERE {{ ?prop bsdd:domainClass <{class_uri}> ; bsdd:propertySet ?pSet .
              OPTIONAL {{ ?pSet rdfs:label ?pSetLabel }} }}
      GROUP BY ?pSet ?pSetLabel ORDER BY LCASE(?label)
    """
    s = SPARQLWrapper(GRAPHDB_ENDPOINT); s.setReturnFormat(JSON); s.setQuery(q)
    res = s.query().convert()
    items = [{"uri": b["pSet"]["value"], "label": b["label"]["value"], "count": int(b["count"]["value"])}
             for b in res["results"]["bindings"]]
    return {"status": "ok", "psets": items}

@app.get("/ifc-pset-properties")
async def get_ifc_pset_properties(
    class_uri: str = Query(..., alias="class_uri"),
    graph_uri: str = Query(..., alias="graph_uri"),
    pset_uri: str | None = Query(None, alias="pset_uri"),
):
    class_uri = unquote(class_uri); graph_uri = unquote(graph_uri)
    pset_uri = unquote(pset_uri) if pset_uri else None
    if pset_uri:
        where = f"?prop <https://identifier.buildingsmart.org/def/bsdd/domainClass> <{class_uri}> ; <https://identifier.buildingsmart.org/def/bsdd/propertySet> <{pset_uri}> ."
    else:
        where = f"?prop <https://identifier.buildingsmart.org/def/bsdd/domainClass> <{class_uri}> . FILTER NOT EXISTS {{ ?prop <https://identifier.buildingsmart.org/def/bsdd/propertySet> ?_ps }}"
    q = f"""
      PREFIX bsdd:  <https://identifier.buildingsmart.org/def/bsdd/>
      PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
      SELECT ?prop (COALESCE(?lbl, REPLACE(STR(?prop), ".*/", "")) AS ?label)
      FROM <{graph_uri}>
      WHERE {{ {where} OPTIONAL {{ ?prop rdfs:label ?lbl }} }}
      ORDER BY LCASE(COALESCE(?lbl, REPLACE(STR(?prop), ".*/", "")))
    """
    s = SPARQLWrapper(GRAPHDB_ENDPOINT); s.setReturnFormat(JSON); s.setQuery(q)
    res = s.query().convert()
    rows = res.get("results", {}).get("bindings", [])
    return {"status": "ok", "properties": [{"uri": r["prop"]["value"], "label": r["label"]["value"]} for r in rows if "prop" in r and "label" in r]}

# IDS Exporte (bereits vorhanden)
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
    return Response(xml, media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="{_slug(getattr(ids.metadata, "title", "ids"))}.ids"'})

# GraphDB write helper
from app.graphdb.adapter import GraphDBAdapter
gdb = GraphDBAdapter()
@app.post("/graphdb/put-class")
async def put_class_ttl(class_code: str = Query(...), ttl: str = Form(...)):
    graph_uri = f"http://example.org/graph/ifc/{class_code}"
    try:
        gdb.put_turtle(ttl, graph_uri)
        return {"ok": True, "graph": graph_uri}
    except Exception as e:
        raise HTTPException(502, f"GraphDB write failed: {e}")

# IDS UI + Daten
@app.get("/ids", response_class=HTMLResponse)
async def ids_page(request: Request):
    return templates.TemplateResponse("ids.html", {"request": request})

@app.get("/ids/data")
async def ids_data(class_uri: str = Query(..., alias="class_uri"),
                   graph_uri: str = Query(..., alias="graph_uri")):
    class_uri = unquote(class_uri); graph_uri = unquote(graph_uri)
    q_ps = f"""
      PREFIX bsdd:  <https://identifier.buildingsmart.org/def/bsdd/>
      PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
      SELECT ?pSet (COALESCE(?pSetLabel, REPLACE(STR(?pSet), ".*/", "")) AS ?label)
      FROM <{graph_uri}>
      WHERE {{ ?prop bsdd:domainClass <{class_uri}> ; bsdd:propertySet ?pSet .
              OPTIONAL {{ ?pSet rdfs:label ?pSetLabel }} }}
      GROUP BY ?pSet ?pSetLabel ORDER BY LCASE(?label)
    """
    s = SPARQLWrapper(GRAPHDB_ENDPOINT); s.setReturnFormat(JSON); s.setQuery(q_ps)
    psets = [{"uri": b["pSet"]["value"], "label": b["label"]["value"]}
             for b in s.query().convert().get("results", {}).get("bindings", [])]
    out = []
    for ps in psets:
        q_props = f"""
          PREFIX bsdd:  <https://identifier.buildingsmart.org/def/bsdd/>
          PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
          SELECT ?prop (COALESCE(?lbl, REPLACE(STR(?prop), ".*/", "")) AS ?label)
          FROM <{graph_uri}>
          WHERE {{ ?prop bsdd:domainClass <{class_uri}> ; bsdd:propertySet <{ps['uri']}> .
                  OPTIONAL {{ ?prop rdfs:label ?lbl }} }}
          ORDER BY LCASE(COALESCE(?lbl, REPLACE(STR(?prop), ".*/", "")))
        """
        s2 = SPARQLWrapper(GRAPHDB_ENDPOINT); s2.setReturnFormat(JSON); s2.setQuery(q_props)
        rows = s2.query().convert().get("results", {}).get("bindings", [])
        out.append({"uri": ps["uri"], "label": ps["label"],
                    "props": [{"uri": r["prop"]["value"], "label": r["label"]["value"]} for r in rows]})
    return {"psets": out}

# --- bSDD Export: VALIDATE / EXPORT / DOWNLOAD ---
# --- bSDD Export: VALIDATE / EXPORT / DOWNLOAD ---
from typing import Any, Dict
from fastapi import Body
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
    if errors:
        raise HTTPException(422, detail={"errors": errors})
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
    if errors:
        raise HTTPException(422, detail={"errors": errors})
    data = to_bsdd_json(dic)
    import json
    body = json.dumps(data, ensure_ascii=False, indent=2)
    fn = f'{_slug(data.get("OrganizationCode","ORG"))}-{_slug(data.get("DictionaryCode","DICT"))}-{_slug(data.get("DictionaryVersion","v"))}.json'
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{fn}"'})

@app.get("/bsdd", response_class=HTMLResponse)
async def bsdd_page(request: Request):
    return templates.TemplateResponse("bsdd.html", {"request": request})

# --- bSDD helpers (IFC list for the UI) ---
@app.get("/bsdd/ifc-entities")
async def bsdd_ifc_entities():
    # Reuse the same data we already expose
    from fastapi.responses import JSONResponse
    return await get_ifc_entities()

