# main.py (fixed)
from fastapi import FastAPI, Form, Request, Query
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from rdflib import Graph, Namespace, RDF, RDFS, URIRef, Literal
from rdflib.namespace import OWL
from urllib.parse import unquote
from SPARQLWrapper import SPARQLWrapper, JSON
from fastapi import Query
import os

app = FastAPI()

# If you don't have a /static or /templates folder, create them or change the paths here.
if os.path.isdir("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")

# Prefer a local "templates" dir, but gracefully fall back to current dir
templates_dir = "templates" if os.path.isdir("templates") else "."
templates = Jinja2Templates(directory=templates_dir)

EX = Namespace("http://example.org/propdict#")
IFC = Namespace("https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/class/")
BSDD = Namespace("https://identifier.buildingsmart.org/def/bsdd/")


GRAPHDB_ENDPOINT = os.getenv("GRAPHDB_ENDPOINT", "http://localhost:7200/repositories/propdict2")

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
    """Create a TTL with the new class and its (optional/required) properties."""
    g = Graph()
    g.bind("ex", EX)
    g.bind("ifc", IFC)
    g.bind("bsdd", BSDD)
    g.bind("owl", OWL)
    g.bind("rdfs", RDFS)

    class_uri = EX[class_name]
    g.add((class_uri, RDF.type, OWL.Class))
    g.add((class_uri, RDFS.label, Literal(class_label)))
    g.add((class_uri, RDFS.subClassOf, URIRef(superclass)))
    g.add((class_uri, EX.catalogueLayer, EX[layer]))

    if layer == "Harmonised" and reference.strip():
        g.add((class_uri, EX.referenceDocument, Literal(reference)))

    for prop in required_properties.split(","):
        p = prop.strip()
        if p:
            g.add((class_uri, EX.requiresProperty, BSDD[p]))

    for prop in optional_properties.split(","):
        p = prop.strip()
        if p:
            g.add((class_uri, EX.optionalProperty, BSDD[p]))

    os.makedirs("submissions", exist_ok=True)
    out_path = f"submissions/{class_name}.ttl"
    g.serialize(destination=out_path, format="turtle")

    return templates.TemplateResponse(
        "form2.html",
        {"request": request, "message": f"✅ Successfully saved {class_name}.ttl"},
    )

@app.get("/health")
async def health():
    return {"status": "ok"}

@app.get("/ifc-entities")
async def get_ifc_entities():
    # If your graphs are named http://example.org/graph/IfcXYZ:
    # we can derive graph from the class tail
    sparql = SPARQLWrapper(GRAPHDB_ENDPOINT)
    sparql.setReturnFormat(JSON)
    sparql.setQuery("""
      PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
      SELECT DISTINCT ?class (REPLACE(STR(?class), ".*/", "") AS ?label)
      WHERE {
        ?prop bsdd:domainClass ?class .
        FILTER(CONTAINS(STR(?class), "/Ifc"))
      } ORDER BY ?label
    """)
    results = sparql.query().convert()
    entities = []
    for b in results["results"]["bindings"]:
        cls = b["class"]["value"]
        tail = b["label"]["value"]
        graph = f"http://example.org/graph/{tail}"
        entities.append({"label": tail, "uri": cls, "graph": graph})
    return JSONResponse(content=entities)


@app.get("/ifc-properties")
async def get_ifc_properties(class_uri: str = Query(..., alias="class_uri")):
    class_uri = unquote(class_uri)
    sparql = SPARQLWrapper(GRAPHDB_ENDPOINT)
    sparql.setReturnFormat(JSON)

    sparql.setQuery(
        f"""
        PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT DISTINCT ?prop ?label
        WHERE {{
          ?prop bsdd:domainClass <{class_uri}> .
          OPTIONAL {{ ?prop rdfs:label ?label }}
        }}
        ORDER BY ?label
        """
    )

    try:
        results = sparql.query().convert()
        rows = results.get("results", {}).get("bindings", [])
        if rows:
            properties = [
                {"uri": r["prop"]["value"], "label": r.get("label", {}).get("value", "")}
                for r in rows
            ]
            return {"status": "ok", "source": "graphdb", "properties": properties}
        else:
            return {"status": "no-linked-properties", "source": "local-fallback", "properties": []}
    except Exception as e:
        return {"status": "error", "source": "graphdb", "message": str(e), "properties": []}

# --- List PSets (with counts) for a chosen IFC class ---
@app.get("/ifc-psets")
async def get_ifc_psets(
    class_uri: str = Query(..., alias="class_uri"),
    graph_uri: str = Query(..., alias="graph_uri")
):
    class_uri = unquote(class_uri)
    graph_uri = unquote(graph_uri)

    q1 = f"""
        PREFIX bsdd:  <https://identifier.buildingsmart.org/def/bsdd/>
        PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?pSet (COALESCE(?pSetLabel, REPLACE(STR(?pSet), ".*/", "")) AS ?label)
               (COUNT(DISTINCT ?prop) AS ?count)
        FROM <{graph_uri}>
        WHERE {{
          ?prop bsdd:domainClass <{class_uri}> ;
                bsdd:propertySet ?pSet .
          OPTIONAL {{ ?pSet rdfs:label ?pSetLabel }}
        }}
        GROUP BY ?pSet ?pSetLabel
        ORDER BY LCASE(?label)
    """
    q2 = f"""
        PREFIX bsdd:  <https://identifier.buildingsmart.org/def/bsdd/>
        PREFIX bsddX: <http://example.org/bsdd#>
        SELECT (COUNT(DISTINCT ?tail) AS ?count)
        WHERE {{
          ?p1 bsdd:domainClass <{class_uri}> .
          BIND(REPLACE(STR(?p1), ".*/", "") AS ?tail)
          FILTER NOT EXISTS {{
            ?p2 bsdd:domainClass <{class_uri}> .
            BIND(REPLACE(STR(?p2), ".*/", "") AS ?tail2)
            FILTER(?tail2 = ?tail)
            {{ ?p2 bsdd:propertySet ?_ps }} UNION {{ ?p2 bsddX:propertySet ?_ps }}
          }}
        }}
    """

    s = SPARQLWrapper(GRAPHDB_ENDPOINT); s.setReturnFormat(JSON); s.setQuery(q1)
    res = s.query().convert()
    items = [
        {
            "uri": b["pSet"]["value"],
            "label": b["label"]["value"],
            "count": int(b["count"]["value"])
        }
        for b in res["results"]["bindings"]
    ]
    return {"status": "ok", "psets": items}

# --- List properties for a given PSet (or the "no PSet" bucket) ---
@app.get("/ifc-pset-properties")
async def get_ifc_pset_properties(
    class_uri: str = Query(..., alias="class_uri"),
    graph_uri: str = Query(..., alias="graph_uri"),
    pset_uri: str | None = Query(None, alias="pset_uri"),
):
    class_uri = unquote(class_uri)
    graph_uri = unquote(graph_uri)
    pset_uri = unquote(pset_uri) if pset_uri else None

    if pset_uri:
        where = f"""
          ?prop <https://identifier.buildingsmart.org/def/bsdd/domainClass> <{class_uri}> ;
                <https://identifier.buildingsmart.org/def/bsdd/propertySet> <{pset_uri}> .
        """
    else:
        where = f"""
          ?prop <https://identifier.buildingsmart.org/def/bsdd/domainClass> <{class_uri}> .
          FILTER NOT EXISTS {{ ?prop <https://identifier.buildingsmart.org/def/bsdd/propertySet> ?_ps }}
        """

    q = f"""
        PREFIX bsdd:  <https://identifier.buildingsmart.org/def/bsdd/>
        PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?prop (COALESCE(?lbl, REPLACE(STR(?prop), ".*/", "")) AS ?label)
        FROM <{graph_uri}>
        WHERE {{
          {where}
          OPTIONAL {{ ?prop rdfs:label ?lbl }}
        }}
        ORDER BY LCASE(COALESCE(?lbl, REPLACE(STR(?prop), ".*/", "")))
    """

    s = SPARQLWrapper(GRAPHDB_ENDPOINT); s.setReturnFormat(JSON); s.setQuery(q)
    res = s.query().convert()
    rows = res.get("results", {}).get("bindings", [])
    props = [{"uri": r["prop"]["value"], "label": r["label"]["value"]} for r in rows if "prop" in r and "label" in r]
    return {"status": "ok", "properties": props}
