#main.py
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from rdflib import Graph, Namespace, RDF, RDFS, URIRef, Literal
from rdflib.namespace import OWL
from datetime import datetime
from fastapi.responses import JSONResponse
from SPARQLWrapper import SPARQLWrapper, JSON
from fastapi import Query
from urllib.parse import unquote
import os



app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

EX = Namespace("http://example.org/propdict#")
IFC = Namespace("https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/class/")
BSDD = Namespace("https://bsdd.buildingsmart.org/def#")

@app.get("/", response_class=HTMLResponse)
async def get_form(request: Request):
    return templates.TemplateResponse("form.html", {"request": request})

@app.post("/submit", response_class=HTMLResponse)
async def submit_class(request: Request,
                       class_name: str = Form(...),
                       class_label: str = Form(...),
                       layer: str = Form(...),
                       superclass: str = Form(...),
                       reference: str = Form(""),
                       required_properties: str = Form(""),
                       optional_properties: str = Form("")):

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
        prop = prop.strip()
        if prop:
            g.add((class_uri, EX.requiresProperty, BSDD[prop]))

    for prop in optional_properties.split(","):
        prop = prop.strip()
        if prop:
            g.add((class_uri, EX.optionalProperty, BSDD[prop]))

    # Save TTL
    os.makedirs("submissions", exist_ok=True)
    out_path = f"submissions/{class_name}.ttl"
    g.serialize(destination=out_path, format="turtle")

    return templates.TemplateResponse("form.html", {
        "request": request,
        "message": f"✅ Successfully saved {class_name}.ttl",
    })


@app.get("/ifc-entities")
async def get_ifc_entities():
    sparql = SPARQLWrapper("http://localhost:7200/repositories/propdict2")
    sparql.setReturnFormat(JSON)

    sparql.setQuery("""
        SELECT DISTINCT ?class (REPLACE(STRAFTER(STR(?class), "ifc/4.3/class/Ifc"), "^", "") AS ?label)
        WHERE {
          GRAPH ?g {
            ?class <http://www.w3.org/2000/01/rdf-schema#label> ?dummyLabel .
          }
          FILTER(CONTAINS(STR(?g), "Ifc"))
          FILTER(CONTAINS(STR(?class), "ifc/4.3/class/Ifc"))
        }
        ORDER BY ?label
    """)

    results = sparql.query().convert()

    entities = [
        {
            "label": binding["label"]["value"],
            "uri": binding["class"]["value"]
        }
        for binding in results["results"]["bindings"]
    ]

    return JSONResponse(content=entities)

@app.get("/ifc-properties")
async def get_ifc_properties(class_uri: str = Query(..., alias="class_uri")):
    from SPARQLWrapper import SPARQLWrapper, JSON
    from urllib.parse import unquote

    class_uri = unquote(class_uri)
    sparql = SPARQLWrapper("http://localhost:7200/repositories/propdict2")
    sparql.setReturnFormat(JSON)

    sparql.setQuery(f"""
        PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

        SELECT DISTINCT ?prop ?label
        WHERE {{
            GRAPH ?g {{
                ?prop bsdd:domainClass <{class_uri}> .
                OPTIONAL {{ ?prop rdfs:label ?label }}
            }}
        }}
        ORDER BY ?label
    """)

    try:
        results = sparql.query().convert()
        props = results["results"]["bindings"]

        if props:
            properties = [
                {
                    "uri": p["prop"]["value"],
                    "label": p.get("label", {}).get("value", "")
                }
                for p in props
            ]
            return {
                "status": "ok",
                "source": "graphdb",
                "properties": properties
            }
        else:
            return {
                "status": "no-linked-properties",
                "source": "local-fallback",
                "properties": []
            }

    except Exception as e:
        return {
            "status": "error",
            "source": "graphdb",
            "message": str(e),
            "properties": []
        }
# --- NEW: list PSets (with counts) for a chosen IFC class ---
@app.get("/ifc-psets")
async def get_ifc_psets(class_uri: str = Query(..., alias="class_uri")):
    from urllib.parse import unquote
    class_uri = unquote(class_uri)
    sparql = SPARQLWrapper("http://localhost:7200/repositories/propdict2")
    sparql.setReturnFormat(JSON)

    # Count tails that have a PSet (any namespace), grouped by that PSet
    sparql.setQuery(f"""
        PREFIX bsdd:  <https://identifier.buildingsmart.org/def/bsdd/>
        PREFIX bsddX: <http://example.org/bsdd#>
        PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>

        SELECT ?pSet (COALESCE(?pSetLabel, REPLACE(STR(?pSet), ".*/", "")) AS ?label)
               (COUNT(DISTINCT ?tail) AS ?count)
        WHERE {{
          ?prop bsdd:domainClass <{class_uri}> .
          BIND(REPLACE(STR(?prop), ".*/", "") AS ?tail)
          {{
            ?prop bsdd:propertySet  ?pSet .
          }} UNION {{
            ?prop bsddX:propertySet ?pSet .
          }}
          OPTIONAL {{ ?pSet rdfs:label ?pSetLabel }}
        }}
        GROUP BY ?pSet ?pSetLabel
        ORDER BY ?label
    """)
    res = sparql.query().convert()

    # Count tails that have NO PSet anywhere (anti-join by tail)
    sparql2 = SPARQLWrapper("http://localhost:7200/repositories/propdict2")
    sparql2.setReturnFormat(JSON)
    sparql2.setQuery(f"""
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
            {{ ?p2 bsdd:propertySet  ?_ps }} UNION {{ ?p2 bsddX:propertySet ?_ps }}
          }}
        }}
    """)
    res2 = sparql2.query().convert()
    no_pset_count = int(res2["results"]["bindings"][0]["count"]["value"])

    items = [
        {"uri": b["pSet"]["value"], "label": b["label"]["value"], "count": int(b["count"]["value"])}
        for b in res["results"]["bindings"]
    ]
    items.sort(key=lambda x: x["label"].lower())
    if no_pset_count:
        items.append({"uri": None, "label": "No Property Set", "count": no_pset_count})
    return {"status": "ok", "psets": items}





# --- NEW: list properties for a given PSet (or the "no PSet" bucket) ---
@app.get("/ifc-pset-properties")
async def get_ifc_pset_properties(
    class_uri: str = Query(..., alias="class_uri"),
    pset_uri: str | None = Query(None, alias="pset_uri"),
):
    from urllib.parse import unquote
    class_uri = unquote(class_uri)
    pset_uri = unquote(pset_uri) if pset_uri else None

    sparql = SPARQLWrapper("http://localhost:7200/repositories/propdict2")
    sparql.setReturnFormat(JSON)

    # Build the WHERE pattern: either specific PSet, or "tails with no PSet anywhere"
    if pset_uri:
        # Tails that (via any URI) belong to this PSet
        where = f"""
          ?prop bsdd:domainClass <{class_uri}> .
          BIND(REPLACE(STR(?prop), ".*/", "") AS ?tail)
          {{
            ?prop <https://identifier.buildingsmart.org/def/bsdd/propertySet> <{pset_uri}> .
          }} UNION {{
            ?prop <http://example.org/bsdd#propertySet> <{pset_uri}> .
          }}
        """
    else:
        # Tails that have NO PSet anywhere (anti-join by tail)
        where = f"""
          ?p1 bsdd:domainClass <{class_uri}> .
          BIND(REPLACE(STR(?p1), ".*/", "") AS ?tail)
          FILTER NOT EXISTS {{
            ?p2 bsdd:domainClass <{class_uri}> .
            BIND(REPLACE(STR(?p2), ".*/", "") AS ?tail2)
            FILTER(?tail2 = ?tail)
            {{ ?p2 <https://identifier.buildingsmart.org/def/bsdd/propertySet> ?_a }}
            UNION
            {{ ?p2 <http://example.org/bsdd#propertySet> ?_b }}
          }}
        """

    # For each tail, choose a canonical URI:
    #  - prefer http://example.org/property/...
    #  - else fall back to whatever is available
    sparql.setQuery(f"""
        PREFIX bsdd:  <https://identifier.buildingsmart.org/def/bsdd/>
        PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>

        SELECT ?tail
               (COALESCE(?exProp, ?anyProp) AS ?prop)
               (COALESCE(?exLabel, ?anyLabel, ?pretty) AS ?label)
        WHERE {{
          {where}

          # find one ex: URI for this tail, if any
          OPTIONAL {{
            ?exProp bsdd:domainClass <{class_uri}> .
            FILTER(STRSTARTS(STR(?exProp), "http://example.org/property/"))
            BIND(REPLACE(STR(?exProp), ".*/", "") AS ?exTail)
            FILTER(?exTail = ?tail)
            OPTIONAL {{ ?exProp rdfs:label ?exLabel }}
          }}

          # fallback: any URI for this tail
          OPTIONAL {{
            ?anyProp bsdd:domainClass <{class_uri}> .
            BIND(REPLACE(STR(?anyProp), ".*/", "") AS ?anyTail)
            FILTER(?anyTail = ?tail)
            OPTIONAL {{ ?anyProp rdfs:label ?anyLabel }}
          }}

          # pretty label from tail (CamelCase → words) if no rdfs:label
          BIND(REPLACE(?tail, "([a-z])([A-Z])", "$1 $2") AS ?pretty)
        }}
        GROUP BY ?tail ?exProp ?exLabel ?anyProp ?anyLabel ?pretty
        ORDER BY LCASE(COALESCE(?exLabel, ?anyLabel, ?pretty)) ?tail
    """)

    rows = sparql.query().convert()["results"]["bindings"]
    properties = [{"uri": r["prop"]["value"], "label": r["label"]["value"]} for r in rows if "prop" in r and "label" in r]
    return {"status": "ok", "properties": properties}


