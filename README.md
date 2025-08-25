# propdict-project

###
***PropDict GraphDB — Clean Reload & Schema Setup***

**Goals:**

- bSDD-compatible data model using official predicates/IRIs
- Clean, reproducible bulk import (ifcClass .ttl) with one named graph per file
- Minimal schema + SHACL to prevent common data errors (no “no pSet”, no mixed namespaces)

**Repo layout**
propdict-project/
  schema/
    layers.ttl
    shapes_catalogue_layer.ttl
    schema_core.ttl
    shapes_property_bsdd.ttl
  ifc_ttl/
    IfcRail.ttl
    IfcBeam.ttl
    ...
  reload_graphdb.sh


**Core files**

- schema/layers.ttl — Catalogue layer taxonomy (Harmonised/Domain/Organisational)
- schema/shapes_catalogue_layer.ttl — SHACL for class→layer + referenceDocument rule
- schema/schema_core.ttl — Minimal project vocabulary (pd:)
- schema/shapes_property_bsdd.ttl — SHACL for properties: requires bsdd:domainClass & bsdd:propertySet
- ifc_ttl/*.ttl — 1000+ IFC class files (content)
- reload_graphdb.sh — One-shot wipe → load schema → load content → normalize → sanity-check
- Not loaded by default: express.owl, list.owl (only add if content uses those IRIs)

**Namespace policy (non-optional)**

- Use only: bsdd: = https://identifier.buildingsmart.org/def/bsdd/

- Do not use: https://bsdd.buildingsmart.org/def#

- Local authoring:
    pd: http://example.org/propdict# (project/meta: pd:catalogueLayer, pd:referenceDocument)

    prop: http://example.org/property/ (your properties)

    pset: http://example.org/pset/ (your property sets)

- IFC classes: official IRIs under https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/class/

**Prerequisites**

- GraphDB running at http://localhost:7200 (tbd)

- Repository created (default: propdict2)

- curl available


**Environment**

- export GDB="http://localhost:7200"
- export REPO="propdict2"
- export SCHEMA_DIR="./schema"
- export CONTENT_DIR="./ifc_ttl"

**Clean reload (run from repo root)**

chmod +x reload_graphdb.sh
./reload_graphdb.sh

**What the script does**

1. Clear repo: DELETE /statements

2. Load schema into urn:propdict:schema:
layers.ttl, shapes_catalogue_layer.ttl, schema_core.ttl, shapes_property_bsdd.ttl

3. Load content: each ifc_ttl/<name>.ttl → graph urn:propdict:<name>

4. Normalize:

    - Rewrite any https://bsdd.buildingsmart.org/def#… → https://identifier.buildingsmart.org/def/bsdd/…

    - Replace http://example.org/bsdd#propertySet → bsdd:propertySet

5. Sanity checks (prints counts/results)

**Post-reload checks**

*Health p1 — properties without pSet (expect 0)*

curl -s -X POST "$GDB/repositories/$REPO" -H 'Accept: application/sparql-results+json' \
 --data-urlencode 'query=
PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
SELECT (COUNT(*) AS ?cnt)
WHERE { ?prop bsdd:domainClass ?cls .
        FILTER NOT EXISTS { ?prop bsdd:propertySet ?ps } }'


*Health p2 — duplicates across graphs (expect none)*

curl -s -X POST "$GDB/repositories/$REPO" -H 'Accept: application/sparql-results+json' \
 --data-urlencode 'query=
PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
SELECT ?cls ?pset ?tail (COUNT(DISTINCT ?g) AS ?graphs)
WHERE {
  GRAPH ?g {
    ?prop bsdd:domainClass ?cls ; bsdd:propertySet ?pset .
    BIND(REPLACE(STR(?prop), ".*/", "") AS ?tail)
  }
}
GROUP BY ?cls ?pset ?tail
HAVING (COUNT(DISTINCT ?g) > 1)
ORDER BY ?cls ?pset ?tail'

###

###