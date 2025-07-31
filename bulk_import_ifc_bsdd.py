import requests
import os
from rdflib import Graph, Namespace, Literal, URIRef
from rdflib.namespace import RDF, RDFS

BSDD = Namespace("https://identifier.buildingsmart.org/def/bsdd/")
EX = Namespace("http://example.org/property/")
CLASS = Namespace("http://example.org/class/")

BASE_URI = "https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/class/"
GRAPHDB_ENDPOINT = "http://localhost:7200/repositories/propdict/statements"

def fetch_all_ifc_classes():
    url = "https://api.bsdd.buildingsmart.org/api/Class/v1"
    params = {
        "DictionaryUri": "https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3",
        "IncludeClassProperties": "false"
    }
    response = requests.get(url, params=params)
    response.raise_for_status()
    return response.json()["classes"]

def fetch_class_properties(uri):
    url = f"https://api.bsdd.buildingsmart.org/api/Class/v1"
    params = {
        "Uri": uri,
        "IncludeClassProperties": "true"
    }
    response = requests.get(url, params=params)
    response.raise_for_status()
    return response.json()

def write_rdf(class_data):
    class_uri = class_data["uri"]
    class_code = class_data["code"]
    g = Graph()
    g.bind("bsdd", BSDD)
    g.bind("ex", EX)
    g.bind("class", CLASS)
    g.bind("rdfs", RDFS)

    class_node = URIRef(class_uri)
    g.add((class_node, RDF.type, BSDD.Class))
    g.add((class_node, RDFS.label, Literal(class_data["name"], lang="en")))

    for prop in class_data.get("classProperties", []):
        p = prop["property"]
        prop_uri_str = p.get("uri", "")
        
        #  Filter: Only include standardized IFC 4.3 properties
        if not prop_uri_str.startswith("https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/prop/#Property"):
            continue

        prop_uri = URIRef(prop_uri_str)
        g.add((prop_uri, RDF.type, BSDD.Property))
        g.add((prop_uri, RDFS.label, Literal(p["name"], lang="en")))
        g.add((prop_uri, BSDD["domainClass"], class_node))

        if p.get("dataType"):
            g.add((prop_uri, BSDD["hasDataType"], Literal(p["dataType"])))
        if p.get("definition"):
            g.add((prop_uri, BSDD["definition"], Literal(p["definition"], lang="en")))

    os.makedirs("ifc_ttl", exist_ok=True)
    out_path = f"ifc_ttl/{class_code}.ttl"
    g.serialize(out_path, format="turtle")
    print(f" Saved {out_path}")
    return out_path


def upload_to_graphdb(file_path, class_code):
    graph_uri = f"http://example.org/graph/ifc/{class_code}"
    with open(file_path, 'rb') as f:
        response = requests.post(
            GRAPHDB_ENDPOINT,
            params={"context-uri": graph_uri},
            headers={"Content-Type": "text/turtle"},
            data=f.read()
        )
    if response.status_code == 204:
        print(f"⬆️  Uploaded to {graph_uri}")
    else:
        print(f"❌ Upload failed: {response.status_code} {response.text}")

def main():
    classes = fetch_all_ifc_classes()
    for c in classes:
        uri = c["uri"]
        try:
            full_data = fetch_class_properties(uri)
            ttl_path = write_rdf(full_data)
            upload_to_graphdb(ttl_path, c["code"])
        except Exception as e:
            print(f"⚠️ Skipped {c['cod]()
