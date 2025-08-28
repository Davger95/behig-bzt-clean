# app/exporters/bsdd_json.py
"""
bSDD JSON Exporter — ModelVersion 2.0
- Fügt "ModelVersion": "2.0" hinzu
- Normalisiert Felder
- Merged ClassProperties in die passende Klasse (Classes[].ClassProperties[])
- Wandelt AllowedValues/Units in das 2.0-Format um
"""

from typing import Any, Dict, List, Optional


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


def _str(x) -> Optional[str]:
    if x is None:
        return None
    s = str(x).strip()
    return s if s else None


def _list(o: Any, path: str) -> List[Any]:
    v = _get(o, path)
    if not v:
        return []
    return list(v)


def _allowed_values_v2(values: Any) -> List[Dict[str, Any]]:
    """
    Akzeptiert:
      - ["A","B"] -> [{"Value":"A"},{"Value":"B"}]
      - [{"Value":"A"}, {"Value":"B"}] -> passthrough
    """
    if not values:
        return []
    out: List[Dict[str, Any]] = []
    if isinstance(values, (list, tuple)):
        for i, v in enumerate(values, 1):
            if isinstance(v, dict):
                # nur die erlaubten Felder beibehalten
                out.append({
                    "Code": _str(v.get("Code")),
                    "Value": _str(v.get("Value") or v.get("value")),
                    "Description": _str(v.get("Description") or v.get("description")),
                    "Uri": _str(v.get("Uri") or v.get("uri")),
                    "SortNumber": v.get("SortNumber"),
                    "OwnedUri": _str(v.get("OwnedUri")),
                })
            else:
                out.append({"Value": _str(v)})
    return [x for x in out if x.get("Value") or x.get("Code") or x.get("Uri")]


def _units_v2(units: Any) -> List[str]:
    """2.0 hat 'Units': [] (Strings)."""
    if not units:
        return []
    if isinstance(units, (list, tuple)):
        return [str(u) for u in units]
    # single string -> liste
    return [str(units)]


def _norm_class(c: Any) -> Dict[str, Any]:
    return {
        "Code": _str(_get(c, "Code") or _get(c, "code")),
        "Name": _str(_get(c, "Name") or _get(c, "name")),
        "ClassType": _str(_get(c, "ClassType") or _get(c, "classType")),
        "Definition": _str(_get(c, "Definition") or _get(c, "definition")),
        "Description": _str(_get(c, "Description") or _get(c, "description")),
        "ParentClassCode": _str(_get(c, "ParentClassCode") or _get(c, "parentClassCode")),
        "RelatedIfcEntityNamesList": _list(c, "RelatedIfcEntityNamesList") or _list(c, "relatedIfcEntityNamesList"),
        "DocumentReference": _str(_get(c, "DocumentReference") or _get(c, "documentReference")),
        "OwnedUri": _str(_get(c, "OwnedUri") or _get(c, "ownedUri")),
        # Platzhalter-Arrays der 2.0-Struktur (leer lassen, wenn nicht genutzt)
        "Synonyms": [],
        "CountriesOfUse": [],
        "ReplacedObjectCodes": [],
        "ReplacingObjectCodes": [],
        "SubdivisionsOfUse": [],
        "ClassProperties": [],   # wird später befüllt
        "ClassRelations": [],    # optional
        # diverse optionale Metadaten leer lassen
        "ActivationDateUtc": None,
        "CreatorLanguageIsoCode": None,
        "DeActivationDateUtc": None,
        "DeprecationExplanation": None,
        "RevisionDateUtc": None,
        "RevisionNumber": None,
        "Status": None,
        "Uid": None,
        "VersionDateUtc": None,
        "VersionNumber": None,
        "VisualRepresentationUri": None,
        "ReferenceCode": None,
        "CountryOfOrigin": None,
    }


def _norm_property(p: Any) -> Dict[str, Any]:
    return {
        "Code": _str(_get(p, "Code") or _get(p, "code")),
        "Name": _str(_get(p, "Name") or _get(p, "name")),
        "Definition": _str(_get(p, "Definition") or _get(p, "definition")),
        "Description": _str(_get(p, "Description") or _get(p, "description")),
        "DataType": _str(_get(p, "DataType") or _get(p, "dataType")),
        # 2.0: Units ist eine Liste
        "Units": _units_v2(_get(p, "Units") or _get(p, "Unit") or _get(p, "unit")),
        "Example": _str(_get(p, "Example") or _get(p, "example")),
        "Dimension": _str(_get(p, "Dimension") or _get(p, "dimension")),
        "DocumentReference": _str(_get(p, "DocumentReference") or _get(p, "documentReference")),
        "OwnedUri": _str(_get(p, "OwnedUri") or _get(p, "uri") or _get(p, "Uri")),
        # AllowedValues 2.0
        "AllowedValues": _allowed_values_v2(_get(p, "AllowedValues") or _get(p, "allowedValues")),
        # optionale numerische Felder (als Strings ok)
        "MinExclusive": _str(_get(p, "MinExclusive") or _get(p, "minExclusive")),
        "MinInclusive": _str(_get(p, "MinInclusive") or _get(p, "minInclusive")),
        "MaxExclusive": _str(_get(p, "MaxExclusive") or _get(p, "maxExclusive")),
        "MaxInclusive": _str(_get(p, "MaxInclusive") or _get(p, "maxInclusive")),
        # Rest leer lassen
        "ConnectedPropertyCodes": [],
        "DynamicParameterPropertyCodes": [],
        "IsDynamic": False,
        "CountriesOfUse": [],
        "ReplacedObjectCodes": [],
        "ReplacingObjectCodes": [],
        "SubdivisionsOfUse": [],
        "PropertyRelations": [],
        "ActivationDateUtc": None,
        "CreatorLanguageIsoCode": None,
        "DeActivationDateUtc": None,
        "DeprecationExplanation": None,
        "DimensionLength": None,
        "DimensionMass": None,
        "DimensionTime": None,
        "DimensionElectricCurrent": None,
        "DimensionThermodynamicTemperature": None,
        "DimensionAmountOfSubstance": None,
        "DimensionLuminousIntensity": None,
        "MethodOfMeasurement": None,
        "Pattern": None,
        "PhysicalQuantity": None,
        "PropertyValueKind": None,
        "RevisionDateUtc": None,
        "RevisionNumber": None,
        "Status": None,
        "TextFormat": None,
        "Uid": None,
        "VersionDateUtc": None,
        "VersionNumber": None,
        "VisualRepresentationUri": None,
        "DocumentReference": _str(_get(p, "DocumentReference") or _get(p, "documentReference")),
        "CountryOfOrigin": None,
    }


def _norm_class_property_v2(cp: Any) -> Dict[str, Any]:
    """
    Zielstruktur = Classes[].ClassProperties[] (2.0)
    """
    return {
        "Code": _str(_get(cp, "Code") or _get(cp, "code")),  # optional
        "PropertyCode": _str(_get(cp, "PropertyCode") or _get(cp, "propertyCode")),
        "PropertyUri": _str(_get(cp, "PropertyUri") or _get(cp, "propertyUri")),
        "Description": _str(_get(cp, "Description") or _get(cp, "description")),
        "PropertySet": _str(_get(cp, "PropertySet") or _get(cp, "propertySet")),
        "Unit": _str(_get(cp, "Unit") or _get(cp, "unit")),
        "PredefinedValue": _str(_get(cp, "PredefinedValue") or _get(cp, "predefinedValue")),
        "IsRequired": bool(_get(cp, "IsRequired") if _get(cp, "IsRequired") is not None else _get(cp, "isRequired")),
        "IsWritable": _get(cp, "IsWritable"),
        "MaxExclusive": _str(_get(cp, "MaxExclusive") or _get(cp, "maxExclusive")),
        "MaxInclusive": _str(_get(cp, "MaxInclusive") or _get(cp, "maxInclusive")),
        "MinExclusive": _str(_get(cp, "MinExclusive") or _get(cp, "minExclusive")),
        "MinInclusive": _str(_get(cp, "MinInclusive") or _get(cp, "minInclusive")),
        "Pattern": _str(_get(cp, "Pattern") or _get(cp, "pattern")),
        "OwnedUri": _str(_get(cp, "OwnedUri")),
        "PropertyType": _str(_get(cp, "PropertyType") or _get(cp, "propertyType")),
        "SortNumber": _get(cp, "SortNumber"),
        "Symbol": _str(_get(cp, "Symbol") or _get(cp, "symbol")),
        "AllowedValues": _allowed_values_v2(_get(cp, "AllowedValues")),
    }


def to_bsdd_json(dic: Any) -> Dict[str, Any]:
    """
    Baut ein 2.0-kompatibles bSDD JSON:
      - ModelVersion = "2.0"
      - Classes[].ClassProperties[] befüllt aus top-level ClassProperties
    """
    # Header
    root: Dict[str, Any] = {
        "ModelVersion": "2.0",
        "OrganizationCode": _str(_get(dic, "OrganizationCode") or _get(dic, "organizationCode")),
        "DictionaryCode": _str(_get(dic, "DictionaryCode") or _get(dic, "dictionaryCode")),
        "DictionaryName": _str(_get(dic, "DictionaryName") or _get(dic, "dictionaryName")),
        "DictionaryVersion": _str(_get(dic, "DictionaryVersion") or _get(dic, "dictionaryVersion")),
        "LanguageIsoCode": _str(_get(dic, "LanguageIsoCode") or _get(dic, "languageIsoCode")),
        "LanguageOnly": bool(_get(dic, "LanguageOnly") or False),
        "UseOwnUri": bool(_get(dic, "UseOwnUri") if _get(dic, "UseOwnUri") is not None else _get(dic, "useOwnUri")),
        # optionale Metadaten
        "DictionaryUri": _str(_get(dic, "DictionaryUri")),
        "License": _str(_get(dic, "License")),
        "LicenseUrl": _str(_get(dic, "LicenseUrl")),
        "ChangeRequestEmailAddress": _str(_get(dic, "ChangeRequestEmailAddress")),
        "MoreInfoUrl": _str(_get(dic, "MoreInfoUrl")),
        "QualityAssuranceProcedure": _str(_get(dic, "QualityAssuranceProcedure")),
        "QualityAssuranceProcedureUrl": _str(_get(dic, "QualityAssuranceProcedureUrl")),
        "ReleaseDate": _str(_get(dic, "ReleaseDate")),
        "Status": _str(_get(dic, "Status")),
    }

    # Klassen normalisieren
    classes_in = _list(dic, "Classes") or _list(dic, "classes")
    classes: List[Dict[str, Any]] = []
    for c in classes_in:
        nc = _norm_class(c)
        if nc.get("Code"):
            classes.append(nc)

    # Properties normalisieren
    props_in = _list(dic, "Properties") or _list(dic, "properties")
    props: List[Dict[str, Any]] = []
    for p in props_in:
        np = _norm_property(p)
        if np.get("Code") and np.get("DataType"):
            props.append(np)

    # ClassProperties top-level -> in die passende Klasse mergen
    cps_in = _list(dic, "ClassProperties") or _list(dic, "classProperties")
    idx_by_class = {c["Code"]: i for i, c in enumerate(classes) if c.get("Code")}
    for raw_cp in cps_in:
        class_code = _str(_get(raw_cp, "ClassCode") or _get(raw_cp, "classCode"))
        if not class_code or class_code not in idx_by_class:
            # wenn Klasse nicht vorhanden ist, überspringen (oder: neue anlegen?)
            continue
        cp = _norm_class_property_v2(raw_cp)
        if not (cp.get("PropertyCode") or cp.get("PropertyUri")):
            continue
        classes[idx_by_class[class_code]]["ClassProperties"].append(cp)

    root["Classes"] = classes
    root["Properties"] = props

    return root
