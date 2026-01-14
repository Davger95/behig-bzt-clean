# app/validation/bsdd_rules.py
from typing import Any, List, Dict, Set
import re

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

def _norm_allowed_values(values: Any) -> Set[str]:
    """
    Normalisiert AllowedValues zu einer String-Menge:
      - ["A","B"] -> {"A","B"}
      - [{"Value":"A"}, {"Code":"B"}] -> {"A","B"}
    """
    out: Set[str] = set()
    if not values:
        return out
    if isinstance(values, (list, tuple)):
        for v in values:
            if isinstance(v, dict):
                val = v.get("Value") or v.get("value") or v.get("Code") or v.get("code")
                if val is not None:
                    out.add(str(val))
            else:
                out.add(str(v))
    return out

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
    if not dname: errs.append("DictionaryName is required")  # Pflichtfeld in 2.0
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
    prop_by_code: Dict[str, Dict[str, Any]] = {}
    for i, p in enumerate(props, 1):
        pcode = _get(p, "Code") or _get(p, "code")
        if not pcode:
            errs.append(f"Properties[{i}].Code is required")
        if not (_get(p, "DataType") or _get(p, "dataType")):
            errs.append(f"Properties[{i}].DataType is required")
        # GLOBALE Constraints prüfen
        gmin = _get(p, "MinInclusive") or _get(p, "minInclusive")
        gmax = _get(p, "MaxInclusive") or _get(p, "maxInclusive")
        patt = _get(p, "Pattern") or _get(p, "pattern") or _get(p, "GlobalPattern")

        if gmin is not None and gmax is not None:
            try:
                if float(gmin) > float(gmax):
                    errs.append(f"Properties[{i}]: MinInclusive must be <= MaxInclusive")
            except ValueError:
                errs.append(f"Properties[{i}]: MinInclusive/MaxInclusive must be numeric if provided")

        if patt is not None:
            try:
                re.compile(str(patt))
            except re.error:
                errs.append(f"Properties[{i}]: Pattern is not a valid regex")

        if pcode:
            prop_codes.add(pcode)
            prop_by_code[pcode] = p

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

        # --- Override-Validierung (nur möglich, wenn PropertyCode verfügbar) ---
        if isinstance(pcode, str) and not pcode.startswith("http") and pcode in prop_by_code:
            base = prop_by_code[pcode]
            base_vals = _norm_allowed_values(_get(base, "AllowedValues") or _get(base, "allowedValues"))
            base_min = _get(base, "MinInclusive") or _get(base, "minInclusive")
            base_max = _get(base, "MaxInclusive") or _get(base, "maxInclusive")

            # AllowedValuesOverride muss Teilmenge sein
            ovals = _get(cp, "AllowedValuesOverride") or _get(cp, "allowedValuesOverride")
            if ovals is not None:
                subset = set(ovals) if isinstance(ovals, list) else set([ovals])
                if base_vals and not subset.issubset(base_vals):
                    errs.append(f"ClassProperties[{i}].AllowedValuesOverride must be subset of global AllowedValues")

            # Min/Max Override enger als global
            omin = _get(cp, "MinInclusiveOverride") or _get(cp, "minInclusiveOverride")
            omax = _get(cp, "MaxInclusiveOverride") or _get(cp, "maxInclusiveOverride")

            # Zahlenformat prüfen
            def _to_float(x):
                if x is None: return None
                try: return float(x)
                except ValueError:
                    return "NaN"
            fv_omin, fv_omax = _to_float(omin), _to_float(omax)
            if fv_omin == "NaN" or fv_omax == "NaN":
                errs.append(f"ClassProperties[{i}].MinInclusiveOverride/MaxInclusiveOverride must be numeric if provided")

            if (fv_omin is not None and fv_omax is not None and
                fv_omin != "NaN" and fv_omax != "NaN" and fv_omin > fv_omax):
                errs.append(f"ClassProperties[{i}]: MinInclusiveOverride must be <= MaxInclusiveOverride")

            if base_min is not None and fv_omin not in (None, "NaN"):
                try:
                    if float(fv_omin) < float(base_min):
                        errs.append(f"ClassProperties[{i}].MinInclusiveOverride must be >= global MinInclusive")
                except ValueError:
                    pass
            if base_max is not None and fv_omax not in (None, "NaN"):
                try:
                    if float(fv_omax) > float(base_max):
                        errs.append(f"ClassProperties[{i}].MaxInclusiveOverride must be <= global MaxInclusive")
                except ValueError:
                    pass

            # PatternOverride: Regex prüfen (strengere Logik ist hart, daher nur Syntaxcheck)
            opatt = _get(cp, "PatternOverride") or _get(cp, "patternOverride")
            if opatt is not None:
                try:
                    re.compile(str(opatt))
                except re.error:
                    errs.append(f"ClassProperties[{i}].PatternOverride is not a valid regex")

    return errs
