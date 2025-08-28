# app/validation/bsdd_rules.py
from typing import Any, List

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

def validate_bsdd(dic: Any) -> List[str]:
    errs: List[str] = []

    mv = _get(dic, "ModelVersion")
    if mv not in ("2.0", "2"):
        errs.append('ModelVersion must be "2.0"')

    org   = _get(dic, "OrganizationCode") or _get(dic, "organizationCode")
    dcode = _get(dic, "DictionaryCode")   or _get(dic, "dictionaryCode")
    dname = _get(dic, "DictionaryName")   or _get(dic, "dictionaryName")
    dver  = _get(dic, "DictionaryVersion") or _get(dic, "dictionaryVersion")
    lang  = _get(dic, "LanguageIsoCode")  or _get(dic, "languageIsoCode")

    if not org:   errs.append("OrganizationCode is required")
    if not dcode: errs.append("DictionaryCode is required")
    if not dname: errs.append("DictionaryName is required")  # <-- neu
    if not dver:  errs.append("DictionaryVersion is required")
    if not lang:  errs.append("LanguageIsoCode is required")

    classes = _get(dic, "Classes") or _get(dic, "classes") or []
    class_codes = set()
    for i, c in enumerate(classes, 1):
        code = _get(c, "Code") or _get(c, "code")
        name = _get(c, "Name") or _get(c, "name")
        if not code:
            errs.append(f"Classes[{i}].Code is required")
        if not name:
            errs.append(f"Classes[{i}].Name is required")
        if code:
            class_codes.add(code)

    props = _get(dic, "Properties") or _get(dic, "properties") or []
    prop_codes = set()
    for i, p in enumerate(props, 1):
        pcode = _get(p, "Code") or _get(p, "code")
        if not pcode:
            errs.append(f"Properties[{i}].Code is required")
        if not (_get(p, "DataType") or _get(p, "dataType")):
            errs.append(f"Properties[{i}].DataType is required")
        if pcode:
            prop_codes.add(pcode)

    cps = _get(dic, "ClassProperties") or _get(dic, "classProperties") or []
    for i, cp in enumerate(cps, 1):
        ccode = _get(cp, "ClassCode") or _get(cp, "classCode")
        pcode = (_get(cp, "PropertyCode") or _get(cp, "propertyCode")
                 or _get(cp, "PropertyUri") or _get(cp, "propertyUri"))
        if not ccode:
            errs.append(f"ClassProperties[{i}].ClassCode is required")
        if not pcode:
            errs.append(f"ClassProperties[{i}].PropertyCode or PropertyUri is required")
        # sanfte Plausibilitätschecks (nur wenn Codes vorhanden)
        if ccode and class_codes and (ccode not in class_codes):
            errs.append(f"ClassProperties[{i}].ClassCode '{ccode}' not found in Classes[ ].Code")
        if pcode and isinstance(pcode, str) and pcode.startswith("http") is False:
            if prop_codes and (pcode not in prop_codes):
                errs.append(f"ClassProperties[{i}].PropertyCode '{pcode}' not found in Properties[ ].Code")

    return errs
