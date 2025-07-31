import os
import json
import time
import requests
from urllib.parse import quote
from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, RDFS, XSD

# ----------------- CONFIG -----------------
INPUT_JSON = "ifc_classes_minimal.json"
OUTPUT_DIR = "ttl_exports"
BSDD_ENDPOINT = "https://api.bsdd.buildingsmart.org/api/Class/Properties/v1"
BASE_URI = "https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/class/"
IFC43_PROP = "https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/prop/"
SLEEP_BETWEEN_CALLS = 0.5  # seconds
# ------------------------------------------

BSDD = Namespace("https://identifier.buildingsmart.org/def/bsdd/")
IFC_CLASS = Namespace(BASE_URI)

successes = []
failures = []


def fetch_props(class_uri):
    full_url = f"{BSDD_ENDPOINT}?ClassUri={quote(class_uri, safe='')}"
    print(f"🌐 Requesting: {full_url}")
    headers = {"accept": "application/json"}
    try:
        res = requests.get(full_url, headers=headers)
        print(f"📥 Status code: {res.status_code}")
        res.raise_for_status()
        data = res.json()
        print("📦 Response keys:", list(data.keys()))
        return data.get("classProperties", [])
    except Exception as e:
        print(f"❌ Error fetching {class_uri}: {e}")
        return []


def write_ttl(class_code, class_uri, properties):
    g = Graph()
    g.bind("bsdd", BSDD)
    g.bind("rdfs", RDFS)
    g.bind("xsd", XSD)

    class_ref = URIRef(class_uri)
    count = 0

    for p in properties:
        uri = p.get("propertyUri") or p.get("property", {}).get("uri", "")
        prop = p.get("property", {})
        label = prop.get("name")
        data_type = prop.get("dataType")

        if not uri or "ifc/4.3/prop/" not in uri:
            print(f"⛔️ Skipped: {uri}")
            continue

        print(f"➕ Added property: {label} ({uri})")
        prop_ref = URIRef(uri)
        g.add((prop_ref, RDF.type, RDF.Property))
        if label:
            g.add((prop_ref, RDFS.label, Literal(label)))
        g.add((prop_ref, BSDD.domainClass, class_ref))
        if data_type:
            g.add((prop_ref, BSDD.dataType, Literal(data_type)))
        count += 1



    print(f"🧮 Properties added to graph for {class_code}: {count}")
    if count > 0:
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        file_path = os.path.join(OUTPUT_DIR, f"{class_code}.ttl")
        try:
            g.serialize(destination=file_path, format="turtle")
            print(f"✅ TTL written: {file_path}")
            successes.append(class_code)
        except Exception as e:
            print(f"❌ Failed to write TTL for {class_code}: {e}")
            failures.append(class_code)
    else:
        failures.append(class_code)


def main():
    with open(INPUT_JSON) as f:
        classes = json.load(f)

    print(f"🔁 Processing {len(classes)} classes...")
    for entry in classes:
        class_uri = entry.get("uri")
        class_code = entry.get("code")
        if not class_uri or not class_code:
            continue

        props = fetch_props(class_uri)
        print(f"🔎 Retrieved {len(props)} properties for {class_code}")
        if props:
            print("🔸 Sample property:", json.dumps(props[0], indent=2))

        write_ttl(class_code, class_uri, props)
        time.sleep(SLEEP_BETWEEN_CALLS)

    # Summary
    print(f"\n✅ Exported {len(successes)} classes with properties.")
    print(f"⚠️ Skipped {len(failures)} classes with no IFC 4.3 properties.")

    with open("successful_classes.json", "w") as f:
        json.dump(successes, f, indent=2)
    with open("failed_classes.json", "w") as f:
        json.dump(failures, f, indent=2)


if __name__ == "__main__":
    main()
