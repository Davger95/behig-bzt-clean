# app/exporters/ids_xml.py
"""
IDS XML Exporter – kompatibel zu zwei Schemas:
- Neu (aus UI/Modellen):
  spec.applicability_entities[0].ifcClass / .predefinedType
  spec.requirements_properties[
     {propertySet, baseName, uri, cardinality,
      restriction{
        simpleValue|enumerations|pattern|
        minInclusive|minExclusive|maxInclusive|maxExclusive
      }}
  ]
- Alt (Fallback):
  spec.applicability.entity.name / .predefinedType
  spec.requirements[ {type:'property', property{...}} ]
"""

from typing import Any, List, Optional
from xml.sax.saxutils import escape

def _get(o: Any, path: str, default=None):
    cur = o
    for seg in path.split("."):
        if cur is None:
            return default
        if isinstance(cur, dict):
            cur = cur.get(seg, default)
        else:
            cur = getattr(cur, seg, default)
    return cur

def _text(tag: str, value: Optional[str]) -> str:
    if value is None or value == "":
        return f"<{tag}/>"
    return f"<{tag}>{escape(str(value))}</{tag}>"

def _entity_facet(name_uri: Optional[str], predefined: Optional[str]) -> str:
    parts: List[str] = []
    parts.append("<applicability>")
    parts.append("<entity>")
    parts.append(_text("name", name_uri))
    if predefined:
        parts.append(_text("predefinedType", predefined))
    parts.append("</entity>")
    parts.append("</applicability>")
    return "".join(parts)

def _value_block_from_restriction(restr: Any) -> str:
    """
    Unterstützt:
      - simpleValue
      - enumerations (List of simpleValue)
      - pattern
      - minInclusive / minExclusive / maxInclusive / maxExclusive
    Priorität:
      1) Range (min/max) falls vorhanden
      2) enumerations
      3) pattern
      4) simpleValue
    """
    if restr is None:
        return ""
    simple = _get(restr, "simpleValue") or _get(restr, "value")
    enums  = _get(restr, "enumerations")
    patt   = _get(restr, "pattern")
    minI   = _get(restr, "minInclusive")
    minE   = _get(restr, "minExclusive")
    maxI   = _get(restr, "maxInclusive")
    maxE   = _get(restr, "maxExclusive")

    # 1) Range
    if any(x is not None and x != "" for x in [minI, minE, maxI, maxE]):
        out: List[str] = ["<value>"]
        if minI is not None and minI != "":
            out.append(_text("minInclusive", minI))
        if minE is not None and minE != "":
            out.append(_text("minExclusive", minE))
        if maxI is not None and maxI != "":
            out.append(_text("maxInclusive", maxI))
        if maxE is not None and maxE != "":
            out.append(_text("maxExclusive", maxE))
        out.append("</value>")
        return "".join(out)

    # 2) Enumeration
    if isinstance(enums, list) and enums:
        out: List[str] = ["<value><list>"]
        for e in enums:
            out.append(_text("simpleValue", e))
        out.append("</list></value>")
        return "".join(out)

    # 3) Pattern
    if patt:
        return "<value>" + _text("pattern", patt) + "</value>"

    # 4) Simple
    if simple:
        return "<value>" + _text("simpleValue", simple) + "</value>"

    return ""

def _property_facet(pset: Optional[str], base: Optional[str], uri: Optional[str],
                    card: Optional[str], restr: Any) -> str:
    parts: List[str] = []
    parts.append("<requirements>")
    parts.append("<property>")

    parts.append("<propertySet>"); parts.append(_text("name", pset)); parts.append("</propertySet>")
    parts.append("<baseName>");    parts.append(_text("name", base)); parts.append("</baseName>")
    if uri:
        parts.append("<uri>"); parts.append(_text("name", uri)); parts.append("</uri>")

    parts.append(_value_block_from_restriction(restr))

    parts.append(_text("cardinality", card or "required"))
    parts.append("</property>")
    parts.append("</requirements>")
    return "".join(parts)

def to_ids_xml(ids: Any) -> str:
    title = _get(ids, "metadata.title", "Untitled")
    version = _get(ids, "metadata.version", "1.0")
    description = _get(ids, "metadata.description", "")
    author = _get(ids, "metadata.author", "")
    specs = _get(ids, "specifications", []) or []

    out: List[str] = []
    out.append('<?xml version="1.0" encoding="UTF-8"?>')
    out.append('<ids:ids xmlns:ids="http://standards.buildingsmart.org/IDS">')
    out.append("<ids:info>")
    out.append(_text("title", title))
    out.append(_text("version", version))
    out.append(_text("author", author))
    out.append(_text("description", description))
    out.append("</ids:info>")

    for spec in specs:
        name = _get(spec, "name", title)
        ifc_schema = _get(spec, "ifcSchema") or _get(spec, "ifcVersion") or "IFC4X3_ADD2"

        # Applicability (neu bevorzugt)
        ent_uri = None
        predef  = None
        ents = _get(spec, "applicability_entities") or []
        if ents:
            ent_uri = _get(ents[0], "ifcClass")
            predef  = _get(ents[0], "predefinedType")
        else:
            # Fallback alt
            ent_uri = _get(spec, "applicability.entity.name")
            predef  = _get(spec, "applicability.entity.predefinedType")

        out.append("<ids:specification>")
        out.append(_text("name", name))
        out.append(_text("ifcVersion", ifc_schema))
        out.append(_entity_facet(ent_uri, predef))

        # Requirements (neu bevorzugt)
        reqs_out: List[str] = []
        rprops = _get(spec, "requirements_properties") or []
        if rprops:
            for rp in rprops:
                reqs_out.append(_property_facet(
                    pset=_get(rp, "propertySet"),
                    base=_get(rp, "baseName"),
                    uri=_get(rp, "uri"),
                    card=_get(rp, "cardinality"),
                    restr=_get(rp, "restriction"),
                ))
        else:
            # Fallback alt (type:'property')
            old = _get(spec, "requirements") or []
            for r in old:
                if _get(r, "type") != "property":
                    continue
                prop = _get(r, "property", {}) or {}
                reqs_out.append(_property_facet(
                    pset=_get(prop, "propertySet"),
                    base=_get(prop, "baseName"),
                    uri=_get(prop, "uri"),
                    card=_get(prop, "cardinality"),
                    restr={"simpleValue": _get(prop, "value")}
                ))

        out.extend(reqs_out)
        out.append("</ids:specification>")

    out.append("</ids:ids>")
    return "".join(out)
