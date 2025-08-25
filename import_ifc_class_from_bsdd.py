# Script is triggered by batch_import_all_ifc_classes.py and extracts all the properties of the respective class + PSets

import requests
import argparse
import os
from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, RDFS

# === Namespaces ===
BSDD = Namespace("https://identifier.buildingsmart.org/def/bsdd/")
EX = Namespace("http://example.org/property/")
CLASS = Namespace("http://example.org/class/")
PSET = Namespace("http://example.org/pset/")

def fetch_classification(class_uri):
    api_url = "https://api.bsdd.buildingsmart.org/api/Class/v1"
    params = {
        "Uri": class_uri,
        "IncludeClassProperties": True,
        "IncludeChildClassReferences": False,
        "IncludeClassRelations": False,
        "IncludeReverseRelations": False
    }
    response = requests.get(api_url, params=params)
    response.raise_for_status()
    return response.json()

def bsdd_to_rdf(class_uri, auto_upload=False):
    class_data = fetch_classification(class_uri)

    g = Graph()
    g.bind("bsdd", BSDD)
    g.bind("ex", EX)
    g.bind("class", CLASS)
    g.bind("pset", PSET)
    g.bind("rdfs", RDFS)

    class_uri_ref = URIRef(class_data["uri"])
    g.add((class_uri_ref, RDF.type, BSDD.Class))
    g.add((class_uri_ref, RDFS.label, Literal(class_data["name"], lang="en")))

    if "definition" in class_data:
        g.add((class_uri_ref, BSDD["definition"], Literal(class_data["definition"], lang="en")))

    for prop in class_data.get("classProperties", []):
        prop_uri = EX[prop["propertyCode"]]
        g.add((prop_uri, RDF.type, BSDD.Property))
        g.add((prop_uri, RDFS.label, Literal(prop["name"], lang="en")))
        g.add((prop_uri, BSDD["domainClass"], class_uri_ref))

        if prop.get("definition"):
            g.add((prop_uri, BSDD["definition"], Literal(prop["definition"], lang="en")))
        if prop.get("dataType"):
            g.add((prop_uri, BSDD["hasDataType"], Literal(prop["dataType"])))
        if prop.get("propertySet"):
            pset_name = prop["propertySet"]
            pset_uri = PSET[pset_name]
            g.add((prop_uri, BSDD["propertySet"], pset_uri))
            g.add((pset_uri, RDF.type, BSDD["PropertySet"]))
            g.add((pset_uri, RDFS.label, Literal(pset_name, lang="en")))

    # === Output ===
    output_dir = "ifc_ttl_pSets"
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, f"{class_data['code']}.ttl")
    g.serialize(destination=output_path, format="turtle")
    print(f"✅ Exported RDF to: {output_path}")

    if auto_upload:
        print("⬆️  Auto-upload not implemented yet.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch IFC4.3 class + properties from bsDD")
    parser.add_argument("--uri", required=True, help="bsDD class URI")
    parser.add_argument("--upload", action="store_true", help="Optional auto-upload to GraphDB")
    args = parser.parse_args()

    bsdd_to_rdf(args.uri, auto_upload=args.upload)
