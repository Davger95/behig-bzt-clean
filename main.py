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
        PREFIX ex: <http://example.org/propdict#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

        SELECT DISTINCT ?prop ?label
        WHERE {{
            GRAPH ?g {{
                <{class_uri}> ex:hasProperty ?prop .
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
