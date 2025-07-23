import requests
from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, RDFS, XSD
import os

# === Namespaces === #
BSDD = Namespace("http://example.org/bsdd#")
IFC43 = "https://identifier.buildingsmart.org/ifc/IFC4_3/"

# === Graph === #
g = Graph()
g.bind("bsdd", BSDD)
g.bind("rdfs", RDFS)

# === Fetch bsDD properties (paged) === #
API_URL = "https://api.bsdd.buildingsmart.org/api/Property"
PAGE_SIZE = 100

print("Fetching properties from bsDD...")
page = 1
imported = 0

while True:
    response = requests.get(API_URL, params={"page": page, "pageSize": PAGE_SIZE})
    if response.status_code != 200:
        print(f"Error fetching page {page}: {response.status_code}")
        break

    data = response.json()
    if not data or "results" not in data or not data["results"]:
        break  # No more data

    for prop in data["results"]:
        applicable = prop.get("applicableClasses", [])
        if not any(cls.get("classSchema") == "IFC4.3" for cls in applicable):
            continue  # Skip if not relevant to IFC4.3

        guid = prop.get("guid")
        uri = URIRef(f"http://bsdd.buildingsmart.org/property/{guid}")
        g.add((uri, RDF.type, BSDD.Property))

        # Basic info
        g.add((uri, RDFS.label, Literal(prop.get("name", ""), lang="en")))
        g.add((uri, BSDD.code, Literal(prop.get("code", ""))))
        g.add((uri, BSDD.status, Literal(prop.get("status", ""))))
        g.add((uri, BSDD.source, Literal("bsDD")))

        # Data type and unit
        if prop.get("dataType"):
            g.add((uri, BSDD.hasDataType, Literal(prop["dataType"])))
        if prop.get("unit"):
            g.add((uri, BSDD.hasUnit, Literal(prop["unit"])))

        # Applicable IFC classes
        for cls in applicable:
            if cls.get("classSchema") != "IFC4.3":
                continue
            class_uri = URIRef(IFC43 + cls["className"])
            g.add((uri, BSDD.applicableTo, class_uri))
            g.add((class_uri, RDF.type, RDFS.Class))
            g.add((class_uri, RDFS.label, Literal(cls["className"])))

        imported += 1

    page += 1

print(f"Imported {imported} IFC4.3-related properties.")

# === Save to Turtle === #
TTL_FILE = "bsdd_properties.ttl"
g.serialize(destination=TTL_FILE, format="turtle")
print(f"Written to {TTL_FILE}")

# === Upload to GraphDB === #
REPO = "propdict"
GRAPH = "http://bsdd.buildingsmart.org/"
print("Uploading to GraphDB...")

with open(TTL_FILE, "rb") as f:
    r = requests.post(
        f"http://localhost:7200/repositories/{REPO}/statements",
        params={"context": GRAPH},
        headers={"Content-Type": "text/turtle"},
        data=f.read()
    )
    if r.status_code == 204:
        print("✅ Upload successful.")
    else:
        print(f"❌ Upload failed: {r.status_code}\n{r.text}")
