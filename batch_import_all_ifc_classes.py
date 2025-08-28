import json, subprocess, os
from pathlib import Path

# === CONFIGURATION ===
JSON_PATH = "ifc_classes_minimal.json"
TTL_OUTPUT_FOLDER = "ifc_ttl_pSets"
GRAPHDB_ENDPOINT = "http://localhost:7200/repositories/propdict2/statements"
TTL_IMPORT_SCRIPT = "import_ifc_class_from_bsdd.py"

Path(TTL_OUTPUT_FOLDER).mkdir(parents=True, exist_ok=True)

with open(JSON_PATH, "r", encoding="utf-8") as f:
    classes = json.load(f)

def enc_graph(iri: str) -> str:
    return f"%3C{iri}%3E"  # N-Triples IRI, URL-encoded <...>

for cls in classes:
    class_code = cls["code"]
    ttl_path = f"{TTL_OUTPUT_FOLDER}/{class_code}.ttl"

    if os.path.exists(ttl_path):
        print(f"✅ {class_code} already exists — skipping.")
    else:
        print(f"📥 Fetching: {class_code}")
        try:
            subprocess.run(["python", TTL_IMPORT_SCRIPT, "--uri", cls["uri"]], check=True)
        except subprocess.CalledProcessError:
            print(f"❌ Failed to import {class_code}")
            continue

    print(f"📤 Uploading to GraphDB: {class_code}")
    graph_uri = f"http://example.org/graph/ifc/{class_code}"
    try:
        subprocess.run([
            "curl","-sS","-X","POST",
            "-H","Content-Type: text/turtle",
            "--data-binary", f"@{ttl_path}",
            f"{GRAPHDB_ENDPOINT}?context={enc_graph(graph_uri)}"
        ], check=True)
    except subprocess.CalledProcessError:
        print(f"❌ Failed to upload {class_code} to GraphDB")
