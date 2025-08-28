# app/graphdb/adapter.py
import os   
import requests
from dataclasses import dataclass
from typing import List, Dict, Optional, Tuple

DEFAULT_TIMEOUT = 30

@dataclass
class GraphDBConfig:
    base_url: str = os.getenv("GRAPHDB_BASE_URL", "http://localhost:7200")
    repo: str = os.getenv("GRAPHDB_REPO", "propdict2")
    statements_path: str = "/repositories/{repo}/statements"
    query_path: str = "/repositories/{repo}"
    headers_sparql: dict = None
    headers_turtle: dict = None

    def __post_init__(self):
        if self.headers_sparql is None:
            self.headers_sparql = {"Accept": "application/sparql-results+json"}
        if self.headers_turtle is None:
            self.headers_turtle = {"Content-Type": "text/turtle"}

    @property
    def statements_url(self) -> str:
        return f"{self.base_url}{self.statements_path.format(repo=self.repo)}"

    @property
    def query_url(self) -> str:
        return f"{self.base_url}{self.query_path.format(repo=self.repo)}"


class GraphDBAdapter:
    def __init__(self, cfg: Optional[GraphDBConfig] = None):
        self.cfg = cfg or GraphDBConfig()

    # ---------- Low-level helpers ----------
    def _post_sparql(self, query: str, timeout=DEFAULT_TIMEOUT) -> dict:
        resp = requests.post(
            self.cfg.query_url,
            headers=self.cfg.headers_sparql,
            data={"query": query},
            timeout=timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def put_turtle(self, ttl: str, graph_uri: str, timeout=DEFAULT_TIMEOUT) -> None:
        """
        Upsert TTL into a named graph via PUT ?context-uri=...
        """
        params = {"context-uri": graph_uri}
        resp = requests.put(
            self.cfg.statements_url,
            params=params,
            headers=self.cfg.headers_turtle,
            data=ttl.encode("utf-8"),
            timeout=timeout,
        )
        resp.raise_for_status()

    # ---------- Read APIs for the Wizard ----------
    def get_classes(self) -> List[Dict]:
        """
        Return a list of classes available in GraphDB.
        Assumes:
          - each class graph contains a bsdd:Class node with rdfs:label
          - graphs are named like http://example.org/graph/ifc/<ClassCode>
        Output: [ { "code": "IfcSlab", "class_uri": ".../IfcSlab", "graph": "http://example.org/graph/ifc/IfcSlab", "label": "Ifc Slab" } ]
        """
        q = """
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
        SELECT DISTINCT ?graph ?class ?code ?label WHERE {
          GRAPH ?graph {
            ?class a bsdd:Class ;
                   rdfs:label ?label .
            BIND(REPLACE(STR(?graph), ".*/", "") AS ?code)
          }
        }
        ORDER BY ?code
        """
        js = self._post_sparql(q)
        out = []
        for b in js.get("results", {}).get("bindings", []):
            out.append({
                "graph": b["graph"]["value"],
                "class_uri": b["class"]["value"],
                "code": b["code"]["value"],
                "label": b["label"]["value"],
            })
        return out

    def get_psets(self, class_code: str) -> List[Dict]:
        """
        List PropertySets defined for a given class code (scoped to its named graph).
        Output: [ { "pset_uri": ".../pset/Pset_WallCommon", "pset_name": "Pset_WallCommon" } ]
        """
        graph_uri = f"http://example.org/graph/ifc/{class_code}"
        q = f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
        SELECT DISTINCT ?pset ?psetName WHERE {{
          GRAPH <{graph_uri}> {{
            ?prop a bsdd:Property ;
                  bsdd:propertySet ?pset .
            OPTIONAL {{ ?pset rdfs:label ?psetName . }}
          }}
        }}
        ORDER BY ?psetName ?pset
        """
        js = self._post_sparql(q)
        out = []
        for b in js.get("results", {}).get("bindings", []):
            out.append({
                "pset_uri": b["pset"]["value"],
                "pset_name": b.get("psetName", {}).get("value") or b["pset"]["value"].split("/")[-1],
            })
        return out

    def get_properties(self, class_code: str, pset_name_or_uri: str) -> List[Dict]:
        """
        List properties for (class_code, pset).
        Accepts either a PSet local name (e.g., "Pset_WallCommon") or full pset URI.
        Output: [ { "property_uri": ".../property/FireRating", "code": "FireRating", "name": "Fire Rating", "datatype": "IFCLABEL" } ]
        """
        graph_uri = f"http://example.org/graph/ifc/{class_code}"
        # Allow passing local name
        pset_filter = f"<{pset_name_or_uri}>" if pset_name_or_uri.startswith("http") else f"<http://example.org/pset/{pset_name_or_uri}>"

        q = f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
        SELECT DISTINCT ?prop ?code ?name ?datatype WHERE {{
          GRAPH <{graph_uri}> {{
            ?prop a bsdd:Property ;
                  bsdd:propertySet {pset_filter} ;
                  bsdd:domainClass ?cls .
            OPTIONAL {{ ?prop rdfs:label ?name . }}
            OPTIONAL {{ ?prop bsdd:hasDataType ?datatype . }}
            BIND(REPLACE(STR(?prop), ".*/", "") AS ?code)
          }}
        }}
        ORDER BY ?code
        """
        js = self._post_sparql(q)
        out = []
        for b in js.get("results", {}).get("bindings", []):
            out.append({
                "property_uri": b["prop"]["value"],
                "code": b["code"]["value"],
                "name": b.get("name", {}).get("value") or b["code"]["value"],
                "datatype": b.get("datatype", {}).get("value"),
            })
        return out

    # ---------- Health checks ----------
    def health_props_without_pset(self) -> int:
        """
        Count properties that have a domainClass but no propertySet (expect 0).
        """
        q = """
        PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
        SELECT (COUNT(*) AS ?cnt) WHERE {
          ?prop bsdd:domainClass ?cls .
          FILTER NOT EXISTS { ?prop bsdd:propertySet ?ps }
        }
        """
        js = self._post_sparql(q)
        b = js["results"]["bindings"][0]["cnt"]["value"]
        return int(b)

    def health_crossgraph_duplicates(self) -> List[Tuple[str, str, str, int]]:
        """
        Find duplicates across graphs:
        same (class, pset, property tail) appearing in >1 named graph.
        Returns list of tuples (class_uri, pset_uri, property_tail, graphs_count)
        """
        q = """
        PREFIX bsdd: <https://identifier.buildingsmart.org/def/bsdd/>
        SELECT ?cls ?pset ?tail (COUNT(DISTINCT ?g) AS ?graphs) WHERE {
          GRAPH ?g {
            ?prop bsdd:domainClass ?cls ;
                  bsdd:propertySet ?pset .
            BIND(REPLACE(STR(?prop), ".*/", "") AS ?tail)
          }
        } GROUP BY ?cls ?pset ?tail
          HAVING (COUNT(DISTINCT ?g) > 1)
        ORDER BY ?cls ?pset ?tail
        """
        js = self._post_sparql(q)
        out = []
        for b in js.get("results", {}).get("bindings", []):
            out.append((
                b["cls"]["value"],
                b["pset"]["value"],
                b["tail"]["value"],
                int(b["graphs"]["value"]),
            ))
        return out