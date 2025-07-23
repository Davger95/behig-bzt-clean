import requests
import argparse
from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, RDFS

# Namespaces
BSDD = Namespace("https://identifier.buildingsmart.org/def/bsdd/")
EX = Namespace("http://example.org/property/")
CLASS = Namespace("http://example.org/class/")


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




def fetch_properties(class_id):
    url = f"https://api.bsdd.buildingsmart.org/api/ClassificationProperty?classificationId={class_id}"
    response = requests.get(url)
    response.raise_for_status()
    return response.json()


def bsdd_to_rdf(class_code, auto_upload=False):
    class_data = fetch_classification(class_code)
    properties = fetch_properties(class_data["id"])

    g = Graph()
    g.bind("bsdd", BSDD)
    g.bind("ex", EX)
    g.bind("class", CLASS)
    g.bind("rdfs", RDFS)

    class_uri = CLASS[class_data["code"]]
    g.add((class_uri, RDF.type, BSDD.Class))
    g.add((class_uri, RDFS.label, Literal(class_data["name"], lang="en")))

    for prop in properties:
        prop_uri = EX[prop["propertyCode"]]
        g.add((prop_uri, RDF.type, BSDD.Property))
        g.add((prop_uri, RDFS.label, Literal(prop["name"], lang="en")))
        g.add((prop_uri, BSDD["domainClass"], class_uri))

        if prop.get("dataType"):
            g.add((prop_uri, BSDD["hasDataType"], Literal(prop["dataType"])))
        if prop.get("definition"):
            g.add((prop_uri, BSDD["definition"], Literal(prop["definition"], lang="en")))

    # Write TTL file
    output_file = f"ifc_{class_code.lower()}.ttl"
    g.serialize(destination=output_file, format="turtle")
    print(f"✅ Exported to {output_file}")

    if auto_upload:
        print("⬆️  Uploading to GraphDB not implemented yet.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch IFC4.3 class and properties from bsDD")
    parser.add_argument("--class", dest="class_code", required=True, help="e.g., IfcWall")
    parser.add_argument("--upload", action="store_true", help="Auto-upload to GraphDB (optional)")
    args = parser.parse_args()

    bsdd_to_rdf(args.class_code, auto_upload=args.upload)
