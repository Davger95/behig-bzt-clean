# app/graphdb/writer.py
import os
import re
import json
import base64
from datetime import datetime
from typing import Optional, Dict, Any, Tuple, List
import requests
from urllib.parse import quote

# -------------------- Config --------------------
GDB_BASE = os.getenv("GDB", "http://localhost:7200").rstrip("/")
GDB_REPO = os.getenv("REPO", "propdict2")
GDB_USER = os.getenv("GDB_USER")
GDB_PASS = os.getenv("GDB_PASS")

STATEMENTS_ENDPOINT = f"{GDB_BASE}/repositories/{GDB_REPO}/statements"

DEFAULT_GRAPH_PROPS = os.getenv("GRAPH_PROPS", "urn:propdict:user:properties")
DEFAULT_GRAPH_CPROPS = os.getenv("GRAPH_CPROPS", "urn:propdict:user:classprops")

# Base namespaces for minted resources (override via env, falls gewuenscht)
NS_PROPERTY = os.getenv("NS_PROPERTY", "http://example.org/property/").rstrip("/") + "/"
NS_CLASSPROP = os.getenv("NS_CLASSPROP", "http://example.org/classprop/").rstrip("/") + "/"
NS_EX = os.getenv("NS_EX", "http://example.org/propdict#")
NS_BSDD = os.getenv("NS_BSDD", "http://example.org/bsdd#")

# Optional: feste Layer-URIs, wenn gewuenscht
LAYER_ENUM = {
    "Harmonised": f"{NS_EX}Harmonised",
    "Domain": f"{NS_EX}Domain",
    "Organisational": f"{NS_EX}Organisational",
}

# -------------------- Helpers --------------------
def _auth_kwargs() -> Dict[str, Any]:
    if GDB_USER and GDB_PASS:
        return {"auth": (GDB_USER, GDB_PASS)}
    return {}

_slug_rx = re.compile(r"[^A-Za-z0-9._-]+")

def slugify(s: str) -> str:
    if not s:
        return ""
    s = s.strip().replace(" ", "_")
    s = _slug_rx.sub("-", s)
    return re.sub(r"-{2,}", "-", s).strip("-._")

def now_date() -> str:
    return datetime.utcnow().date().isoformat()

def ensure_uri(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    v = value.strip()
    if v.startswith("http://") or v.startswith("https://"):
        return v
    return None  # nur echte URIs akzeptieren

def mint_property_uri(dictionary_code: Optional[str], property_code: str, owned_uri: Optional[str]) -> str:
    # Wenn OwnedUri gesetzt und eine echte URI ist, diese nehmen
    if owned_uri and ensure_uri(owned_uri):
        return owned_uri
    # Sonst minten nach Schema: NS_PROPERTY/{DictionaryCode}/{PropertyCode}
    left = f"{NS_PROPERTY}{slugify(dictionary_code)}/" if dictionary_code else NS_PROPERTY
    return left + slugify(property_code)

def mint_classprop_uri(class_code_or_ifc: str, property_code: str, pset_uri: Optional[str] = None) -> str:
    tail = slugify(property_code)
    head = slugify(class_code_or_ifc)
    if pset_uri:
        pset_tail = slugify(pset_uri.rsplit("/", 1)[-1])
        return f"{NS_CLASSPROP}{head}/{pset_tail}/{tail}"
    return f"{NS_CLASSPROP}{head}/{tail}"

def _prefixes() -> str:
    return "\n".join([
        f"@prefix ex: <{NS_EX}> .",
        f"@prefix bsdd: <{NS_BSDD}> .",
        "@prefix rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .",
        "@prefix dct:  <http://purl.org/dc/terms/> .",
    ]) + "\n\n"

def _lit(s: Optional[str]) -> Optional[str]:
    if s is None or s == "":
        return None
    # escape quotes and backslashes minimal
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"') + '"'

def _num(s: Optional[str]) -> Optional[str]:
    if s is None or s == "":
        return None
    return f'"{s}"^^xsd:decimal'

def _as_uris(values: Optional[List[str]]) -> List[str]:
    out = []
    for v in values or []:
        u = ensure_uri(v)
        if u:
            out.append(f"<{u}>")
    return out

# -------------------- Writer --------------------
def post_turtle(turtle: str, graph: Optional[str]) -> Tuple[bool, str]:
    params = {}
    if graph:
        params["context"] = f"<{graph}>"
    headers = {"Content-Type": "text/turtle; charset=utf-8"}
    resp = requests.post(STATEMENTS_ENDPOINT, params=params, data=turtle.encode("utf-8"),
                         headers=headers, **_auth_kwargs())
    if resp.status_code in (200, 204):
        return True, "ok"
    return False, f"{resp.status_code}: {resp.text}"

def build_property_ttl(*, uri: str, code: str, name: Optional[str], data_type: str,
                       units: Optional[List[str]] = None,
                       allowed_values: Optional[List[str]] = None,
                       min_incl: Optional[str] = None, max_incl: Optional[str] = None,
                       pattern: Optional[str] = None,
                       layer: Optional[str] = None,
                       usecases: Optional[List[str]] = None,
                       norms: Optional[List[str]] = None,
                       source: Optional[str] = "user") -> str:
    px = _prefixes()
    triples = [f"<{uri}> a ex:Property ;",
               f"  ex:code {_lit(code)} ;"]
    if name:
        triples.append(f"  ex:name {_lit(name)} ;")
    if data_type:
        triples.append(f"  bsdd:hasDataType {_lit(data_type)} ;")
    if units:
        for u in units:
            if u:
                triples.append(f"  ex:unit {_lit(u)} ;")
    if allowed_values:
        for v in allowed_values:
            triples.append(f"  ex:allowedValue {_lit(v)} ;")
    if min_incl:
        triples.append(f"  ex:minInclusive {_num(min_incl)} ;")
    if max_incl:
        triples.append(f"  ex:maxInclusive {_num(max_incl)} ;")
    if pattern:
        triples.append(f"  ex:pattern {_lit(pattern)} ;")
    if layer:
        layer_uri = LAYER_ENUM.get(layer) or ensure_uri(layer)
        if layer_uri:
            triples.append(f"  ex:catalogueLayer <{layer_uri}> ;")
        else:
            triples.append(f"  ex:catalogueLayer {_lit(layer)} ;")
    for u in _as_uris(usecases):
        triples.append(f"  ex:useCase {u} ;")
    for n in _as_uris(norms):
        triples.append(f"  ex:normRef {n} ;")
    if source:
        triples.append(f"  bsdd:source {_lit(source)} ;")
    triples.append(f"  dct:created {_lit(now_date())} .")
    return px + "\n".join(triples) + "\n"

def build_classprop_ttl(*, uri: str,
                        class_uri: str,
                        property_uri: str,
                        pset_uri: Optional[str],
                        is_required: bool,
                        layer: Optional[str] = None,
                        usecases: Optional[List[str]] = None,
                        norms: Optional[List[str]] = None,
                        overrides: Optional[Dict[str, Any]] = None,
                        source: Optional[str] = "user") -> str:
    px = _prefixes()
    triples = [f"<{uri}> a ex:ClassProperty ;",
               f"  ex:ofClass <{class_uri}> ;",
               f"  ex:appliesProperty <{property_uri}> ;",
               f"  ex:isRequired {'true' if is_required else 'false'} ;"]
    if pset_uri:
        triples.append(f"  ex:propertySet <{pset_uri}> ;")  # PSet als Ressource, kein Literal
    # Layer
    if layer:
        layer_uri = LAYER_ENUM.get(layer) or ensure_uri(layer)
        if layer_uri:
            triples.append(f"  ex:catalogueLayer <{layer_uri}> ;")
        else:
            triples.append(f"  ex:catalogueLayer {_lit(layer)} ;")
    # Tags
    for u in _as_uris(usecases):
        triples.append(f"  ex:useCase {u} ;")
    for n in _as_uris(norms):
        triples.append(f"  ex:normRef {n} ;")
    # Overrides
    overrides = overrides or {}
    avs = overrides.get("allowedValues") or []
    for v in avs:
        triples.append(f"  ex:allowedValueOverride {_lit(v)} ;")
    if overrides.get("minInclusive") is not None:
        triples.append(f"  ex:minInclusiveOverride {_num(str(overrides['minInclusive']))} ;")
    if overrides.get("maxInclusive") is not None:
        triples.append(f"  ex:maxInclusiveOverride {_num(str(overrides['maxInclusive']))} ;")
    if overrides.get("pattern"):
        triples.append(f"  ex:patternOverride {_lit(overrides['pattern'])} ;")
    if source:
        triples.append(f"  bsdd:source {_lit(source)} ;")
    triples.append(f"  dct:created {_lit(now_date())} .")
    return px + "\n".join(triples) + "\n"

def write_property(dic_code: Optional[str], p: Dict[str, Any],
                   graph: Optional[str] = None) -> Tuple[bool, str, str]:
    """
    p erwartet Felder: Code, Name, DataType, Units, AllowedValues, MinInclusive, MaxInclusive, Pattern,
                     OwnedUri, Layer, UseCases, Norms, Source
    Rueckgabe: ok, msg, uri
    """
    graph = graph or DEFAULT_GRAPH_PROPS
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
    # Normiere AllowedValues auf einfache Strings
    if isinstance(allowed_values, list):
        av_norm = []
        for v in allowed_values:
            if isinstance(v, dict):
                av_norm.append(v.get("Value") or v.get("Code") or v.get("value") or v.get("code"))
            else:
                av_norm.append(str(v))
        allowed_values = [x for x in av_norm if x]
    else:
        allowed_values = []
    ttl = build_property_ttl(
        uri=mint_property_uri(dic_code, code, owned_uri),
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
        source=p.get("Source") or p.get("source") or "user"
    )
    ok, msg = post_turtle(ttl, graph)
    return ok, msg, mint_property_uri(dic_code, code, owned_uri)

def write_classproperty(payload: Dict[str, Any],
                        graph: Optional[str] = None) -> Tuple[bool, str, str]:
    """
    payload Felder:
      classUri (required)
      propertyUri OR (dictionaryCode + propertyCode)
      psetUri (optional)
      isRequired (bool)
      layer (optional)
      useCases (list of URIs)
      norms (list of URIs)
      overrides: { allowedValues, minInclusive, maxInclusive, pattern }
      classCode (optional - fuer URI)
    """
    graph = graph or DEFAULT_GRAPH_CPROPS
    class_uri = payload.get("classUri")
    if not class_uri:
        return False, "classUri is required", ""
    property_uri = payload.get("propertyUri")
    if not property_uri:
        pcode = payload.get("propertyCode")
        dcode = payload.get("dictionaryCode")
        if not pcode:
            return False, "propertyUri or propertyCode required", ""
        property_uri = mint_property_uri(dcode, pcode, None)

    # Class-Code fuer die URI: classCode bevorzugen, sonst Ifc-Kurzform
    class_code = payload.get("classCode")
    if not class_code:
        class_code = class_uri.rsplit("/", 1)[-1]

    cp_uri = mint_classprop_uri(class_code, payload.get("propertyCode") or property_uri.rsplit("/", 1)[-1],
                                payload.get("psetUri"))

    ttl = build_classprop_ttl(
        uri=cp_uri,
        class_uri=class_uri,
        property_uri=property_uri,
        pset_uri=payload.get("psetUri"),
        is_required=bool(payload.get("isRequired", False)),
        layer=payload.get("layer"),
        usecases=payload.get("useCases"),
        norms=payload.get("norms"),
        overrides=payload.get("overrides"),
        source=payload.get("source") or "user"
    )
    ok, msg = post_turtle(ttl, graph)
    return ok, msg, cp_uri
