# app/graphdb/adapter.py
import os
import re
import requests
from dataclasses import dataclass
from typing import List, Dict, Optional, Tuple, Any
from datetime import datetime

DEFAULT_TIMEOUT = 30

# Default Named Graphs fuer User-Daten (ueberschreibbar via Env)
DEFAULT_GRAPH_PROPS = os.getenv("GRAPH_PROPS", "urn:propdict:user:properties")
DEFAULT_GRAPH_CPROPS = os.getenv("GRAPH_CPROPS", "urn:propdict:user:classprops")

# Namespaces zum Minten (ueberschreibbar via Env)
NS_PROPERTY = os.getenv("NS_PROPERTY", "http://example.org/property/").rstrip("/") + "/"
NS_CLASSPROP = os.getenv("NS_CLASSPROP", "http://example.org/classprop/").rstrip("/") + "/"
NS_EX = os.getenv("NS_EX", "http://example.org/propdict#")
NS_BSDD = os.getenv("NS_BSDD", "http://example.org/bsdd#")  # optional intern

_slug_rx = re.compile(r"[^A-Za-z0-9._-]+")


def _slug(s: str) -> str:
    if not s:
        return ""
    s = s.strip().replace(" ", "_")
    s = _slug_rx.sub("-", s)
    return re.sub(r"-{2,}", "-", s).strip("-._")


def _ensure_uri(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    v = value.strip()
    if v.startswith("http://") or v.startswith("https://"):
        return v
    return None


def _today() -> str:
    return datetime.utcnow().date().isoformat()


def _lit(s: Optional[str]) -> Optional[str]:
    if s is None or s == "":
        return None
    # Turtle-String escaping (einfach + robust)
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _num(s: Optional[str]) -> Optional[str]:
    if s is None or s == "":
        return None
    return f'"{s}"^^<http://www.w3.org/2001/XMLSchema#decimal>'


def _prefixes() -> str:
    return "\n".join(
        [
            f"@prefix ex: <{NS_EX}> .",
            f"@prefix bsdd: <{NS_BSDD}> .",
            "@prefix rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
            "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
            "@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .",
            "@prefix dct:  <http://purl.org/dc/terms/> .",
        ]
    ) + "\n\n"


@dataclass
class GraphDBConfig:
    base_url: str = os.getenv("GRAPHDB_BASE_URL", "http://127.0.0.1:7200")
    repo: str = os.getenv("GRAPHDB_REPO", "propdict2")
    statements_path: str = "/repositories/{repo}/statements"
    query_path: str = "/repositories/{repo}"
    headers_sparql: dict = None
    headers_turtle: dict = None

    def __post_init__(self):
        if self.headers_sparql is None:
            self.headers_sparql = {"Accept": "application/sparql-results+json"}
        if self.headers_turtle is None:
            self.headers_turtle = {"Content-Type": "text/turtle; charset=utf-8"}

    @property
    def statements_url(self) -> str:
        return f"{self.base_url.rstrip('/')}{self.statements_path.format(repo=self.repo)}"

    @property
    def query_url(self) -> str:
        return f"{self.base_url.rstrip('/')}{self.query_path.format(repo=self.repo)}"


class GraphDBAdapter:
    def __init__(self, cfg: Optional[GraphDBConfig] = None):
        self.cfg = cfg or GraphDBConfig()

    # ---------- HTTP helpers (mit besseren Fehlermeldungen) ----------

    @staticmethod
    def _ensure_ok(resp: requests.Response, label: str = "GraphDB") -> None:
        if 200 <= resp.status_code < 300:
            return
        text = (resp.text or "")[:1000]
        raise RuntimeError(f"{label} failed [{resp.status_code}]: {text}")

    def _post_sparql(self, query: str, timeout=DEFAULT_TIMEOUT) -> dict:
        resp = requests.post(
            self.cfg.query_url,
            headers=self.cfg.headers_sparql,
            data={"query": query},
            timeout=timeout,
        )
        self._ensure_ok(resp, "SPARQL query")
        return resp.json()

    def put_turtle(self, ttl: str, graph_uri: str, timeout=DEFAULT_TIMEOUT) -> None:
        """
        REPLACE in Named Graph via PUT (vorsicht, ersetzt den gesamten Graph-Inhalt).
        Benutzt params={"context-uri": graph_uri} → GraphDB encodiert selbst.
        """
        params = {"context-uri": graph_uri}
        resp = requests.put(
            self.cfg.statements_url,
            params=params,
            headers=self.cfg.headers_turtle,
            data=ttl.encode("utf-8"),
            timeout=timeout,
        )
        self._ensure_ok(resp, "PUT Turtle")

    def append_turtle(self, ttl: str, graph_uri: str, timeout=DEFAULT_TIMEOUT) -> None:
        """
        APPEND in Named Graph via POST (empfohlen fuer Inkrement).
        Benutzt params={"context": f"<{graph_uri}>"}; requests URL-encodiert '<','>'.
        """
        params = {"context": f"<{graph_uri}>"}
        resp = requests.post(
            self.cfg.statements_url,
            params=params,
            headers=self.cfg.headers_turtle,
            data=ttl.encode("utf-8"),
            timeout=timeout,
        )
        self._ensure_ok(resp, "POST Turtle")

    # Optional, für /graphdb/ping
    def info(self) -> dict:
        return {
            "base_url": self.cfg.base_url,
            "repository": self.cfg.repo,
            "statements_url": self.cfg.statements_url,
            "query_url": self.cfg.query_url,
            "examples": {
                "append_props": f"{self.cfg.statements_url}?context=%3C{requests.utils.quote(DEFAULT_GRAPH_PROPS, safe='')}%3E",
                "append_cprops": f"{self.cfg.statements_url}?context=%3C{requests.utils.quote(DEFAULT_GRAPH_CPROPS, safe='')}%3E",
            },
        }

    # ---------- Read APIs for the Wizard ----------

    def get_classes(self) -> List[Dict]:
        """
        Return a list of classes available in GraphDB.
        Assumes each class graph contains a bsdd:Class with rdfs:label.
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
            out.append(
                {
                    "graph": b["graph"]["value"],
                    "class_uri": b["class"]["value"],
                    "code": b["code"]["value"],
                    "label": b["label"]["value"],
                }
            )
        return out

    def get_psets(self, class_code: str) -> List[Dict]:
        """
        List PropertySets defined for a given class code (scoped to its named graph).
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
            out.append(
                {
                    "pset_uri": b["pset"]["value"],
                    "pset_name": b.get("psetName", {}).get("value")
                    or b["pset"]["value"].split("/")[-1],
                }
            )
        return out

    def get_properties(self, class_code: str, pset_name_or_uri: str) -> List[Dict]:
        """
        List properties for (class_code, pset).
        Accepts either a PSet local name (e.g., "Pset_WallCommon") or full pset URI.
        """
        graph_uri = f"http://example.org/graph/ifc/{class_code}"
        pset_filter = (
            f"<{pset_name_or_uri}>"
            if pset_name_or_uri.startswith("http")
            else f"<http://example.org/pset/{pset_name_or_uri}>"
        )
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
            out.append(
                {
                    "property_uri": b["prop"]["value"],
                    "code": b["code"]["value"],
                    "name": b.get("name", {}).get("value") or b["code"]["value"],
                    "datatype": b.get("datatype", {}).get("value"),
                }
            )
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
            out.append(
                (
                    b["cls"]["value"],
                    b["pset"]["value"],
                    b["tail"]["value"],
                    int(b["graphs"]["value"]),
                )
            )
        return out

    # ---------- WRITE: Minting + TTL builder + Append ----------

    def mint_property_uri(
        self, dictionary_code: Optional[str], property_code: str, owned_uri: Optional[str]
    ) -> str:
        if owned_uri and _ensure_uri(owned_uri):
            return owned_uri
        left = f"{NS_PROPERTY}{_slug(dictionary_code)}/" if dictionary_code else NS_PROPERTY
        return left + _slug(property_code)

    def mint_classprop_uri(
        self, class_code_or_ifc: str, property_code_or_tail: str, pset_uri: Optional[str] = None
    ) -> str:
        head = _slug(class_code_or_ifc)
        tail = _slug(property_code_or_tail)
        if pset_uri:
            pset_tail = _slug(pset_uri.rsplit("/", 1)[-1])
            return f"{NS_CLASSPROP}{head}/{pset_tail}/{tail}"
        return f"{NS_CLASSPROP}{head}/{tail}"

    def build_property_ttl(
        self,
        *,
        uri: str,
        code: str,
        name: Optional[str],
        data_type: str,
        units: Optional[List[str]] = None,
        allowed_values: Optional[List[str]] = None,
        min_incl: Optional[str] = None,
        max_incl: Optional[str] = None,
        pattern: Optional[str] = None,
        layer: Optional[str] = None,
        usecases: Optional[List[str]] = None,
        norms: Optional[List[str]] = None,
        source: Optional[str] = "user",
    ) -> str:
        px = _prefixes()
        lines = [f"<{uri}> a ex:Property ;", f"  ex:code {_lit(code)} ;"]
        if name:
            lines.append(f"  ex:name {_lit(name)} ;")
        if data_type:
            lines.append(f"  bsdd:hasDataType {_lit(data_type)} ;")
        for u in (units or []):
            if u:
                lines.append(f"  ex:unit {_lit(u)} ;")
        for v in (allowed_values or []):
            lines.append(f"  ex:allowedValue {_lit(v)} ;")
        if min_incl:
            lines.append(f"  ex:minInclusive {_num(min_incl)} ;")
        if max_incl:
            lines.append(f"  ex:maxInclusive {_num(max_incl)} ;")
        if pattern:
            lines.append(f"  ex:pattern {_lit(pattern)} ;")
        if layer:
            # Layer kann URI (empfohlen) oder Literal sein
            l_uri = _ensure_uri(layer)
            if l_uri:
                lines.append(f"  ex:catalogueLayer <{l_uri}> ;")
            else:
                lines.append(f"  ex:catalogueLayer {_lit(layer)} ;")
        for uc in (usecases or []):
            u = _ensure_uri(uc)
            if u:
                lines.append(f"  ex:useCase <{u}> ;")
        for nr in (norms or []):
            n = _ensure_uri(nr)
            if n:
                lines.append(f"  ex:normRef <{n}> ;")
        if source:
            lines.append(f"  bsdd:source {_lit(source)} ;")
        lines.append(f"  dct:created {_lit(_today())} .")
        return px + "\n".join(lines) + "\n"

    def build_classprop_ttl(
        self,
        *,
        uri: str,
        class_uri: str,
        property_uri: str,
        pset_uri: Optional[str],
        is_required: bool,
        layer: Optional[str] = None,
        usecases: Optional[List[str]] = None,
        norms: Optional[List[str]] = None,
        overrides: Optional[Dict[str, Any]] = None,
        source: Optional[str] = "user",
    ) -> str:
        px = _prefixes()
        lines = [
            f"<{uri}> a ex:ClassProperty ;",
            f"  ex:ofClass <{class_uri}> ;",
            f"  ex:appliesProperty <{property_uri}> ;",
            f"  ex:isRequired {'true' if is_required else 'false'} ;",
        ]
        if pset_uri:
            lines.append(f"  ex:propertySet <{pset_uri}> ;")  # PSet als Ressource
        if layer:
            l_uri = _ensure_uri(layer)
            if l_uri:
                lines.append(f"  ex:catalogueLayer <{l_uri}> ;")
            else:
                lines.append(f"  ex:catalogueLayer {_lit(layer)} ;")
        for uc in (usecases or []):
            u = _ensure_uri(uc)
            if u:
                lines.append(f"  ex:useCase <{u}> ;")
        for nr in (norms or []):
            n = _ensure_uri(nr)
            if n:
                lines.append(f"  ex:normRef <{n}> ;")
        overrides = overrides or {}
        for v in (overrides.get("allowedValues") or []):
            lines.append(f"  ex:allowedValueOverride {_lit(v)} ;")
        if overrides.get("minInclusive") is not None:
            lines.append(f"  ex:minInclusiveOverride {_num(str(overrides['minInclusive']))} ;")
        if overrides.get("maxInclusive") is not None:
            lines.append(f"  ex:maxInclusiveOverride {_num(str(overrides['maxInclusive']))} ;")
        if overrides.get("pattern"):
            lines.append(f"  ex:patternOverride {_lit(overrides['pattern'])} ;")
        if source:
            lines.append(f"  bsdd:source {_lit(source)} ;")
        lines.append(f"  dct:created {_lit(_today())} .")
        return px + "\n".join(lines) + "\n"

    def write_property(
        self, dictionary_code: Optional[str], p: Dict[str, Any], graph: Optional[str] = None
    ) -> Tuple[bool, str, str]:
        """
        p Felder: Code, Name, DataType, Units, AllowedValues, MinInclusive, MaxInclusive, Pattern,
                  OwnedUri, Layer, UseCases, Norms, Source
        """
        graph_uri = graph or DEFAULT_GRAPH_PROPS
        code = p.get("Code") or p.get("code")
        if not code:
            return False, "Property.Code is required", ""
        name = p.get("Name") or p.get("name")
        data_type = p.get("DataType") or p.get("dataType") or "String"
        owned_uri = p.get("OwnedUri") or p.get("ownedUri") or p.get("Uri") or p.get("uri")
        units = p.get("Units") or p.get("Unit") or p.get("unit")
        if isinstance(units, str):
            units = [units]

        allowed_values = p.get("AllowedValues") or p.get("allowedValues")
        if isinstance(allowed_values, list):
            av_norm = []
            for v in allowed_values:
                if isinstance(v, dict):
                    av_norm.append(
                        v.get("Value") or v.get("Code") or v.get("value") or v.get("code")
                    )
                else:
                    av_norm.append(str(v))
            allowed_values = [x for x in av_norm if x]
        else:
            allowed_values = []

        uri = self.mint_property_uri(dictionary_code, code, owned_uri)
        ttl = self.build_property_ttl(
            uri=uri,
            code=code,
            name=name,
            data_type=data_type,
            units=units,
            allowed_values=allowed_values,
            min_incl=p.get("MinInclusive") or p.get("minInclusive"),
            max_incl=p.get("MaxInclusive") or p.get("maxInclusive"),
            pattern=p.get("Pattern") or p.get("pattern"),
            layer=p.get("Layer") or p.get("layer"),
            usecases=p.get("UseCases") or p.get("useCases"),
            norms=p.get("Norms") or p.get("norms"),
            source=p.get("Source") or p.get("source") or "user",
        )
        self.append_turtle(ttl, graph_uri)
        return True, "ok", uri

    def write_classproperty(
        self, payload: Dict[str, Any], graph: Optional[str] = None
    ) -> Tuple[bool, str, str]:
        """
        payload Felder:
          classUri (required)
          propertyUri ODER (dictionaryCode + propertyCode)
          psetUri (optional)
          isRequired (bool)
          layer (optional)
          useCases (list URIs)
          norms (list URIs)
          overrides: { allowedValues, minInclusive, maxInclusive, pattern }
          classCode (optional, fuer URI-Minting)
        """
        graph_uri = graph or DEFAULT_GRAPH_CPROPS
        class_uri = payload.get("classUri")
        if not class_uri:
            return False, "classUri is required", ""

        property_uri = payload.get("propertyUri")
        if not property_uri:
            pcode = payload.get("propertyCode")
            dcode = payload.get("dictionaryCode")
            if not pcode:
                return False, "propertyUri or propertyCode required", ""
            property_uri = self.mint_property_uri(dcode, pcode, None)

        class_code = payload.get("classCode") or class_uri.rsplit("/", 1)[-1]
        tail = payload.get("propertyCode") or property_uri.rsplit("/", 1)[-1]
        cp_uri = self.mint_classprop_uri(class_code, tail, payload.get("psetUri"))

        ttl = self.build_classprop_ttl(
            uri=cp_uri,
            class_uri=class_uri,
            property_uri=property_uri,
            pset_uri=payload.get("psetUri"),
            is_required=bool(payload.get("isRequired", False)),
            layer=payload.get("layer"),
            usecases=payload.get("useCases"),
            norms=payload.get("norms"),
            overrides=payload.get("overrides"),
            source=payload.get("source") or "user",
        )
        self.append_turtle(ttl, graph_uri)
        return True, "ok", cp_uri
