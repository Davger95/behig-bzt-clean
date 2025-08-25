#!/usr/bin/env bash
set -euo pipefail

# -------- Configuration --------
GDB="${GDB:-http://localhost:7200}"
REPO="${REPO:-propdict2}"

# Directory containing schema files. Put the following here:
# - layers.ttl
# - shapes_catalogue_layer.ttl
# - schema_core.ttl (from this package)
# - shapes_property_bsdd.ttl (from this package)
SCHEMA_DIR="${SCHEMA_DIR:-./schema}"

# Directory containing ALL your IFC class .ttl files (1000+ files)
CONTENT_DIR="${CONTENT_DIR:-./ifc_ttl}"

# Named graph for schema/meta
SCHEMA_GRAPH="${SCHEMA_GRAPH:-urn:propdict:schema}"

# -------- Helpers --------
post_ttl () {
  local file="$1"
  local graph="$2"
  echo "   -> POST $file  to  <$graph>"
  curl -s -S -X POST -H 'Content-Type: text/turtle' \
    --data-binary @"$file" \
    "$GDB/repositories/$REPO/statements?context=<${graph}>" > /dev/null
}

sparql_update () {
  local update="$1"
  curl -s -S -X POST "$GDB/repositories/$REPO/statements" \
    --data-urlencode "update=$update" > /dev/null
}

# -------- 0) Sanity --------
echo "[i] Endpoint: $GDB  Repository: $REPO"
echo "[i] Schema dir: $SCHEMA_DIR"
echo "[i] Content dir: $CONTENT_DIR"

# -------- 1) Clear repository --------
echo "[1/5] Clearing repository '$REPO'..."
curl -s -S -X DELETE "$GDB/repositories/$REPO/statements" > /dev/null
echo "     Cleared."

# -------- 2) Load schema/meta into a single named graph --------
echo "[2/5] Loading schema/meta into <$SCHEMA_GRAPH>..."

# Required files (adjust as needed)
req_files=( "layers.ttl" "shapes_catalogue_layer.ttl" "schema_core.ttl" "shapes_property_bsdd.ttl" )
for f in "${req_files[@]}"; do
  if [[ ! -f "$SCHEMA_DIR/$f" ]]; then
    echo "ERROR: Missing required schema file: $SCHEMA_DIR/$f" >&2
    exit 1
  fi
  post_ttl "$SCHEMA_DIR/$f" "$SCHEMA_GRAPH"
done
echo "     Schema loaded."

# -------- 3) Load content: one named graph per file --------
echo "[3/5] Loading content .ttl files into per-file graphs..."
shopt -s nullglob
mapfile -t files < <(find "$CONTENT_DIR" -type f -name '*.ttl' | sort)
if [[ ${#files[@]} -eq 0 ]]; then
  echo "WARNING: No .ttl files found in $CONTENT_DIR" >&2
fi
for f in "${files[@]}"; do
  base="$(basename "$f" .ttl)"
  graph="urn:propdict:${base}"
  post_ttl "$f" "$graph"
done
echo "     Content loaded."

# -------- 4) Normalize namespaces/predicates (non-optional cleanup) --------
echo "[4/5] Normalizing legacy bSDD IRIs and predicates..."

# 4a) Rewrite old bSDD predicate base: https://bsdd.buildingsmart.org/def#*  -> https://identifier.buildingsmart.org/def/bsdd/*  (PREDICATES)
sparql_update '
  DELETE { ?s ?old ?o }
  INSERT { ?s ?new ?o }
  WHERE {
    ?s ?old ?o .
    FILTER(STRSTARTS(STR(?old), "https://bsdd.buildingsmart.org/def#"))
    BIND( IRI( CONCAT("https://identifier.buildingsmart.org/def/bsdd/", REPLACE(STR(?old), "^https://bsdd.buildingsmart.org/def#", "")) ) AS ?new )
  }
'

# 4b) Rewrite old bSDD OBJECT IRIs to the new base
sparql_update '
  DELETE { ?s ?p ?old }
  INSERT { ?s ?p ?new }
  WHERE {
    ?s ?p ?old .
    FILTER(isIRI(?old))
    FILTER(STRSTARTS(STR(?old), "https://bsdd.buildingsmart.org/def#"))
    BIND( IRI( CONCAT("https://identifier.buildingsmart.org/def/bsdd/", REPLACE(STR(?old), "^https://bsdd.buildingsmart.org/def#", "")) ) AS ?new )
  }
'

# 4c) Replace legacy example predicate for propertySet -> official bsdd:propertySet
sparql_update '
  PREFIX old:  <http://example.org/bsdd#>
  PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
  DELETE { ?p old:propertySet ?ps }
  INSERT { ?p bsdd:propertySet ?ps }
  WHERE  { ?p old:propertySet ?ps }
'

echo "     Normalization done."

# -------- 5) Quick sanity checks --------
echo "[5/5] Running quick sanity checks..."

echo "- Properties without bsdd:propertySet (should be 0):"
curl -s -S -X POST "$GDB/repositories/$REPO" -H 'Accept: application/sparql-results+json' \
  --data-urlencode 'query=
PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
SELECT (COUNT(*) AS ?cnt)
WHERE {
  ?prop bsdd:domainClass ?cls .
  FILTER NOT EXISTS { ?prop bsdd:propertySet ?ps }
}' | sed -E 's/.*"value":"?([0-9]+)"?.*/  -> \1/'

echo "- Duplicate properties across multiple graphs (should be none):"
curl -s -S -X POST "$GDB/repositories/$REPO" -H 'Accept: application/sparql-results+json' \
  --data-urlencode 'query=
PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
SELECT ?cls ?pset ?tail (COUNT(DISTINCT ?g) AS ?graphs)
WHERE {
  GRAPH ?g {
    ?prop bsdd:domainClass ?cls ;
          bsdd:propertySet ?pset .
    BIND(REPLACE(STR(?prop), ".*/", "") AS ?tail)
  }
}
GROUP BY ?cls ?pset ?tail
HAVING (COUNT(DISTINCT ?g) > 1)
ORDER BY ?cls ?pset ?tail' | sed -E 's/.*"bindings":\[(.*)\].*/  -> check JSON output above/'

echo "Done."
