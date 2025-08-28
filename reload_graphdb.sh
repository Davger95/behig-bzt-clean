#!/usr/bin/env bash
set -euo pipefail

# --- Config ---
GDB="${GDB:-http://localhost:7200}"
REPO="${REPO:-propdict2}"
SCHEMA_DIR="${SCHEMA_DIR:-./schema}"
CONTENT_DIR="${CONTENT_DIR:-./ifc_ttl_pSets}"
SCHEMA_GRAPH="${SCHEMA_GRAPH:-urn:propdict:schema}"

endpoint_repo="$GDB/repositories/$REPO"
endpoint_statements="$endpoint_repo/statements"

enc() { printf '%%3C%s%%3E' "$1"; }

echo "== PropDict clean reload to <$REPO> =="

# 0) Clear repo
echo "[0] Clearing repository…"
curl -s -S -X DELETE "$endpoint_statements" > /dev/null
echo "   -> cleared."

# 1) Load schema -> named graph
echo "[1] Loading schema into <$SCHEMA_GRAPH>…"
enc_schema="$(enc "$SCHEMA_GRAPH")"
for f in layers.ttl shapes_catalogue_layer.ttl schema_core.ttl shapes_property_bsdd.ttl; do
  file="$SCHEMA_DIR/$f"
  echo "   -> $file"
  curl -s -S -X POST -H 'Content-Type: text/turtle' \
    --data-binary @"$file" \
    "$endpoint_statements?context=$enc_schema" > /dev/null
done
echo "   -> schema loaded."

# 2) Load content: one named graph per TTL
echo "[2] Loading content from $CONTENT_DIR…"
shopt -s nullglob
files=("$CONTENT_DIR"/*.ttl)
if [ ${#files[@]} -eq 0 ]; then
  echo "   -> no TTL files found; skipping content load."
else
  for file in "${files[@]}"; do
    base="$(basename "$file" .ttl)"
    graph="http://example.org/graph/ifc/$base"
    enc_graph="$(enc "$graph")"
    echo "   -> POST $file  to  <$graph>"
    curl -s -S -X POST -H 'Content-Type: text/turtle' \
      --data-binary @"$file" \
      "$endpoint_statements?context=$enc_graph" > /dev/null
  done
  echo "   -> content loaded."
fi

# 3) Normalize (preserve graphs)
echo "[3] Normalizing (preserve graphs)…"
curl -s -S -X POST "$endpoint_repo" -H 'Content-Type: application/sparql-update' --data-binary @- > /dev/null <<'SPARQL'
DELETE { GRAPH ?g { ?s ?p ?o } }
INSERT { GRAPH ?g { ?s2 ?p2 ?o2 } }
WHERE {
  GRAPH ?g {
    ?s ?p ?o .
    BIND(IRI(REPLACE(STR(?s), "^https://bsdd\\.buildingsmart\\.org/def#", "https://identifier.buildingsmart.org/def/bsdd/")) AS ?s2)
    BIND(IRI(REPLACE(STR(?p), "^https://bsdd\\.buildingsmart\\.org/def#", "https://identifier.buildingsmart.org/def/bsdd/")) AS ?p2)
    BIND(IF(isIRI(?o), IRI(REPLACE(STR(?o), "^https://bsdd\\.buildingsmart\\.org/def#", "https://identifier.buildingsmart.org/def/bsdd/")), ?o) AS ?o2)
    FILTER(STR(?s)!=STR(?s2) || STR(?p)!=STR(?p2) || (isIRI(?o) && STR(?o)!=STR(?o2)))
  }
}
SPARQL
curl -s -S -X POST "$endpoint_repo" -H 'Content-Type: application/sparql-update' --data-binary @- > /dev/null <<'SPARQL'
PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
DELETE { GRAPH ?g { ?prop <http://example.org/bsdd#propertySet> ?ps } }
INSERT { GRAPH ?g { ?prop bsdd:propertySet ?ps } }
WHERE  { GRAPH ?g { ?prop <http://example.org/bsdd#propertySet> ?ps } }
SPARQL
echo "   -> normalization done."

# 4) Sanity checks
echo "[4] Sanity checks…"
echo "   - Properties without pSet (expect 0):"
curl -s -X POST "$endpoint_repo" -H 'Accept: application/sparql-results+json' \
 --data-urlencode 'query=
PREFIX bsdd:<https://identifier.buildingsmart.org/def/bsdd/>
SELECT (COUNT(*) AS ?cnt) WHERE { ?prop bsdd:domainClass ?cls . FILTER NOT EXISTS { ?prop bsdd:propertySet ?ps } }' \
| jq -r '.results.bindings[0].cnt.value'

echo "   - Duplicates across graphs (expect none; empty table if OK):"
curl -s -X POST "$endpoint_repo" -H 'Accept: application/sparql-results+json' \
 --data-urlencode 'query=
PREFIX bsdd:<https://identifier.buildingsmart.org/def/bsdd/>
SELECT ?cls ?pset ?tail (COUNT(DISTINCT ?g) AS ?graphs)
WHERE { GRAPH ?g {
  ?prop bsdd:domainClass ?cls ; bsdd:propertySet ?pset .
  BIND(REPLACE(STR(?prop), ".*/", "") AS ?tail)
}}
GROUP BY ?cls ?pset ?tail
HAVING (COUNT(DISTINCT ?g) > 1)
ORDER BY ?cls ?pset ?tail' | jq

echo "== Reload complete =="
