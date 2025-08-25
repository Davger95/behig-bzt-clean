import requests
import os
import json
from rdflib import Graph, Namespace, Literal, URIRef
from rdflib.namespace import RDF, RDFS

# --- Constants ---
BSDD_API_BASE = "https://api.bsdd.buildingsmart.org/api/4.0"
IFC43_DICTIONARY_URI = "https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3"
IFC43_PROP_PREFIX = "https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/prop/#Property"

OUTPUT_DIR = "../ttl_properties_with_pset"
os.makedirs(OUTPUT_DIR, exist_ok=True)

# --- Namespaces ---
BSDD = Namespace("https://identifier.buildingsmart.org/def/bsdd/")
CLASS = Namespace("http://example.org/class/")

# --- Get all IFC 4.3 classes ---
def fetch_ifc43_class_uris():
    print("🔍 Fetching classes from IFC 4.3 dictionary...")
    url = f"{BSDD_API_BASE}/Classes"
    params = {
        "$filter": f"dictionaryUri eq '{IFC43_DICTIONARY_URI}'",
        "$select": "uri,code,name",
        "$top": 1000
    }
    res = requests.get(url, params=params)
    res.raise_for_status()
    return res.json().get("items", [])

# --- Fetch full class including its properties ---
def fetch_class_details(uri):
    url = f"{BSDD_API_BASE}/Classes"
    params = {
        "$filter": f"uri eq '{uri}'",
        "$expand": "properties"
    }
    res = requests.get(url, params=params)
    res.raise_for_status()
    items = res.json().get("items", [])
    return items[0] if items else None

# --- Write .ttl file for IFC class ---
def write_class_ttl(class_data):
    g = Graph()
    g.bind("bsdd", BSDD)
    g.bind("rdfs", RDFS)

    class_uri = URIRef(class_data["uri"])
    g.add((class_uri, RDF.type, BSDD.Class))
    g.add((class_uri, RDFS.label, Literal(class_data.get("name", class_data.get("code")), lang="en")))

    count = 0
    for prop in class_data.get("properties", []):
        prop_uri_str = prop.get("uri", "")
        if not prop_uri_str.startswith(IFC43_PROP_PREFIX):
            continue  # ❌ Skip non-standardized props

        prop_uri = URIRef(prop_uri_str)
        g.add((prop_uri, RDF.type, BSDD.Property))
        g.add((prop_uri, RDFS.label, Literal(prop.get("name", "Unnamed Property"), lang="en")))
        g.add((prop_uri, BSDD.domainClass, class_uri))

        # ✅ Add definition if available
        if prop.get("definition"):
            g.add((prop_uri, BSDD.definition, Literal(prop["definition"], lang="en")))

        # ✅ Add dataType if available
        if prop.get("dataType"):
            g.add((prop_uri, BSDD.hasDataType, Literal(prop["dataType"])))

        # ✅ NEW: Add propertySet if available
        if prop.get("propertySet"):
            g.add((prop_uri, BSDD.propertySet, Literal(prop["propertySet"])))

        count += 1

    if count > 0:
        file_path = os.path.join(OUTPUT_DIR, f"{class_data['code']}.ttl")
        g.serialize(file_path, format="turtle")
        print(f"✅ {class_data['code']}: Saved {count} props → {file_path}")
    else:
        print(f"⚠️  {class_data['code']}: No IFC 4.3 standardized properties found.")

# --- Main ---
def main():
    classes = fetch_ifc43_class_uris()
    print(f"🔁 Processing {len(classes)} IFC classes...")

    for cls in classes:
        uri = cls.get("uri")
        if not uri:
            continue
        try:
            details = fetch_class_details(uri)
            if details:
                write_class_ttl(details)
        except Exception as e:
            print(f"❌ Failed for {cls.get('code')}: {e}")

if __name__ == "__main__":
    main()
