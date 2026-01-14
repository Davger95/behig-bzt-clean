# app/api/graphdb_write.py
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Optional, List, Any, Dict
from datetime import date
import re

from app.graphdb.adapter import GraphDBAdapter

router = APIRouter(prefix="/graphdb", tags=["graphdb"])
gdb = GraphDBAdapter()

# ---- Namespaces ------------------------------------------------------------

EX   = "http://example.org/propdict#"
BSDD = "https://identifier.buildingsmart.org/def/bsdd/"
DCT  = "http://purl.org/dc/terms/"
XSD  = "http://www.w3.org/2001/XMLSchema#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"

# ---- Helpers ---------------------------------------------------------------

def _is_iri(x: Optional[str]) -> bool:
    if not x: return False
    return x.startswith("http://") or x.startswith("https://")

def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')

def lit(value: Any, datatype: Optional[str] = None) -> str:
    if value is True:  return "true"
    if value is False: return "false"
    if value is None:  return '""'
    if datatype:
        return f"\"{_esc(str(value))}\"^^<{datatype}>"
    return f"\"{_esc(str(value))}\""

def iri_or_lit(val: str) -> str:
    return f"<{val}>" if _is_iri(val) else lit(val)

def layer_iri(layer: Optional[str]) -> Optional[str]:
    if not layer: return None
    norm = layer.strip().lower()
    if norm == "harmonised":     return f"<{EX}Harmonised>"
    elif norm == "domain":       return f"<{EX}Domain>"
    elif norm == "organisational": return f"<{EX}Organisational>"
    return None

def today_xsd_date() -> str:
    return f"\"{date.today().isoformat()}\"^^<{XSD}date>"

def _tail(iri: str) -> str:
    x = iri.rstrip("/").split("/")[-1]
    return re.sub(r"[^A-Za-z0-9_-]+", "_", x)

# ---- Payload-Modelle -------------------------------------------------------

class PropertyIn(BaseModel):
    Code: str
    DataType: str
    Name: Optional[str] = None
    Units: Optional[List[str]] = None
    Dimension: Optional[str] = None
    OwnedUri: Optional[str] = None
    AllowedValues: Optional[List[str]] = None
    MinInclusive: Optional[str] = None
    MaxInclusive: Optional[str] = None
    Pattern: Optional[str] = None
    DocumentReference: Optional[str] = None
    UseCases: Optional[List[str]] = None
    Norms: Optional[List[str]] = None

class RegisterPropertyPayload(BaseModel):
    dictionaryCode: str
    source: Optional[str] = "user"
    layer: Optional[str]  = None
    property: PropertyIn

class OverridesIn(BaseModel):
    allowedValues: Optional[List[str]] = None
    minInclusive: Optional[str] = None
    maxInclusive: Optional[str] = None
    pattern: Optional[str] = None

class RegisterClassPropertyPayload(BaseModel):
    classUri: str
    dictionaryCode: str
    propertyCode: str
    psetUri: Optional[str] = None
    isRequired: bool = True
    layer: str
    useCases: Optional[List[str]] = None
    norms: Optional[List[str]] = None
    overrides: Optional[OverridesIn] = None
    source: Optional[str] = "user"

# ---- Endpunkte -------------------------------------------------------------

@router.get("/ping")
def ping():
    return {"ok": True, "write": gdb.info()}


@router.post("/register-property")
def register_property(payload: RegisterPropertyPayload):
    try:
        dic = payload.dictionaryCode.strip()
        src = (payload.source or "user").strip()
        layer = layer_iri(payload.layer)

        p = payload.property
        code = p.Code.strip()
        if not code:
            raise HTTPException(422, "property.Code is required")
        if not p.DataType:
            raise HTTPException(422, "property.DataType is required")

        prop_uri = f"http://example.org/property/{dic}/{code}"

        lines = [
            f"@prefix ex:   <{EX}> .",
            f"@prefix bsdd: <{BSDD}> .",
            f"@prefix dct:  <{DCT}> .",
            f"@prefix xsd:  <{XSD}> .",
            f"@prefix rdfs: <{RDFS}> .",
            "",
            f"<{prop_uri}> a ex:Property ;",
            f"  ex:code {lit(code)} ;",
            f"  bsdd:hasDataType {lit(p.DataType)} ;",
            f"  dct:created {today_xsd_date()} ;",
            f"  ex:source {lit(src)} ;",
        ]
        if p.Name:
            lines.append(f"  rdfs:label {lit(p.Name)} ;")
        if p.OwnedUri:
            lines.append(f"  ex:ownedUri {iri_or_lit(p.OwnedUri)} ;")
        if p.Dimension:
            lines.append(f"  ex:dimension {lit(p.Dimension)} ;")
        if p.Units:
            for u in p.Units:
                lines.append(f"  ex:unit {lit(u)} ;")
        if p.DocumentReference:
            lines.append(f"  ex:referenceDocument {iri_or_lit(p.DocumentReference)} ;")
        if p.UseCases:
            for u in p.UseCases:
                lines.append(f"  ex:useCase {iri_or_lit(u)} ;")
        if p.Norms:
            for n in p.Norms:
                lines.append(f"  ex:norm {iri_or_lit(n)} ;")
        if p.AllowedValues:
            for v in p.AllowedValues:
                lines.append(f"  bsdd:allowedValue {lit(v)} ;")
        if p.MinInclusive is not None:
            lines.append(f"  bsdd:minInclusive {lit(p.MinInclusive)} ;")
        if p.MaxInclusive is not None:
            lines.append(f"  bsdd:maxInclusive {lit(p.MaxInclusive)} ;")
        if p.Pattern:
            lines.append(f"  bsdd:pattern {lit(p.Pattern)} ;")
        if layer:
            lines.append(f"  ex:catalogueLayer {layer} ;")

        if lines[-1].endswith(";"):
            lines[-1] = lines[-1][:-1] + " ."
        else:
            lines.append(".")

        ttl = "\n".join(lines)
        gdb.append_turtle(ttl, "urn:propdict:user:properties")

        return {"ok": True, "uri": prop_uri, "graph": "urn:propdict:user:properties", "ttl": ttl}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.post("/register-classproperty")
def register_classproperty(payload: RegisterClassPropertyPayload):
    try:
        cls = payload.classUri.strip()
        dic = payload.dictionaryCode.strip()
        pcode = payload.propertyCode.strip()
        if not cls or not dic or not pcode:
            raise HTTPException(422, "classUri, dictionaryCode, propertyCode are required")

        if not payload.layer or not layer_iri(payload.layer):
            raise HTTPException(422, "layer is required (Harmonised/Domain/Organisational)")

        src = (payload.source or "user").strip()
        layer = layer_iri(payload.layer)
        pset = (payload.psetUri or "").strip() or None

        prop_uri = f"http://example.org/property/{dic}/{pcode}"
        if pset:
            key_ps = re.sub(r"[^A-Za-z0-9_-]+", "_", pset.split("/")[-1])
            cp_uri = f"http://example.org/classprop/{_tail(cls)}/{key_ps}/{pcode}"
        else:
            cp_uri = f"http://example.org/classprop/{_tail(cls)}/{pcode}"

        lines = [
            f"@prefix ex:   <{EX}> .",
            f"@prefix bsdd: <{BSDD}> .",
            f"@prefix dct:  <{DCT}> .",
            f"@prefix xsd:  <{XSD}> .",
            "",
            f"<{cp_uri}> a ex:ClassProperty ;",
            f"  ex:ofClass <{cls}> ;",
            f"  ex:appliesProperty <{prop_uri}> ;",
            f"  ex:isRequired {lit(payload.isRequired)} ;",
            f"  dct:created {today_xsd_date()} ;",
            f"  ex:source {lit(src)} ;",
            f"  ex:catalogueLayer {layer} ;",
        ]
        if pset:
            lines.append(f"  ex:propertySet <{pset}> ;")
        if payload.useCases:
            for u in payload.useCases:
                lines.append(f"  ex:useCase {iri_or_lit(u)} ;")
        if payload.norms:
            for n in payload.norms:
                lines.append(f"  ex:norm {iri_or_lit(n)} ;")

        ov = payload.overrides or OverridesIn()
        if ov.allowedValues:
            for v in ov.allowedValues:
                lines.append(f"  ex:allowedValueOverride {lit(v)} ;")
        if ov.minInclusive is not None:
            lines.append(f"  ex:minInclusiveOverride {lit(ov.minInclusive)} ;")
        if ov.maxInclusive is not None:
            lines.append(f"  ex:maxInclusiveOverride {lit(ov.maxInclusive)} ;")
        if ov.pattern:
            lines.append(f"  ex:patternOverride {lit(ov.pattern)} ;")

        if lines[-1].endswith(";"):
            lines[-1] = lines[-1][:-1] + " ."
        else:
            lines.append(".")

        ttl = "\n".join(lines)
        gdb.append_turtle(ttl, "urn:propdict:user:classprops")

        return {"ok": True, "uri": cp_uri, "graph": "urn:propdict:user:classprops", "ttl": ttl}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
