import json
import subprocess
import os
from pathlib import Path

# === CONFIGURATION ===
JSON_PATH = "bsdd_data/ifc_classes_minimal.json"
TTL_OUTPUT_FOLDER = "ifc_ttl"
GRAPHDB_ENDPOINT = "http://localhost:7200/repositories/propdict/statements"
TTL_IMPORT_SCRIPT = "import_ifc_class_from_bsdd.py"

# === ENSURE FOLDERS EXIST ===
Path(TTL_OUTPUT_FOLDER).mkdir(parents=True, exist_ok=True)

# === LOAD CLASS LIST ===
with open(JSON_PATH, "r", encoding="utf-8") as f:
    classes = json.load(f)

# === LOOP THROUGH CLASSES ===
for cls in classes:
    class_code = cls["code"]
    ttl_path = f"{TTL_OUTPUT_FOLDER}/{class_code}.ttl"

    # Skip if TTL file already exists
    if os.path.exists(ttl_path):
        print(f"✅ {class_code} already exists — skipping.")
        continue

    # === Step 1: Run Python script to fetch from bsDD ===
    print(f"📥 Fetching: {class_code}")
    try:
        subprocess.run(["python", TTL_IMPORT_SCRIPT, "--class", class_code], check=True)
    except subprocess.CalledProcessError:
        print(f"❌ Failed to import {class_code}")
        continue

    # === Step 2: Upload to GraphDB ===
    print(f"📤 Uploading to GraphDB: {class_code}")
    graph_uri = f"http://example.org/graph/ifc/{class_code}"
    try:
        subprocess.run([
            "curl", "-X", "POST",
            "-H", "Content-Type: text/turtle",
            "--data-binary", f"@{ttl_path}",
            f"{GRAPHDB_ENDPOINT}?context-uri={graph_uri}"
        ], check=True)
    except subprocess.CalledProcessError:
        print(f"❌ Failed to upload {class_code} to GraphDB")
