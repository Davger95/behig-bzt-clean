import os
from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, RDFS

INPUT_DIR = "ttl_exports"
OUTPUT_DIR = "ttl_labeled"

os.makedirs(OUTPUT_DIR, exist_ok=True)

for filename in os.listdir(INPUT_DIR):
    if not filename.endswith(".ttl"):
        continue

    file_path = os.path.join(INPUT_DIR, filename)
    print(f"🔧 Processing {file_path}")

    g = Graph()
    g.parse(file_path, format="turtle")

    updated = False

    for s, p, o in g.triples((None, RDF.type, URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#Property"))):
        # Check if label already exists
        if not (s, RDFS.label, None) in g:
            label = s.split("/")[-1]
            g.add((s, RDFS.label, Literal(label)))
            print(f"➕ Added label: {label}")
            updated = True

    if updated:
        out_path = os.path.join(OUTPUT_DIR, filename)
        g.serialize(destination=out_path, format="turtle")
        print(f"✅ Written with labels → {out_path}")
    else:
        print("⏭ No label added, skipping save.")
