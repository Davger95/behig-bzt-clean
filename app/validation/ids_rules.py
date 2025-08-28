# app/validation/ids_rules.py
from typing import List
from app.models.ids import IdsFile, Cardinality

VALID_IFC_CLASSES = set()  # optional: befüllen, um URIs zu whitelisten

def validate_ids(ids: IdsFile) -> List[str]:
    errors: List[str] = []
    if not ids.metadata.title.strip():
        errors.append("metadata.title is required")
    if not ids.metadata.version.strip():
        errors.append("metadata.version is required")

    if not ids.specifications:
        errors.append("specifications must contain at least one specification")
        return errors

    for idx, spec in enumerate(ids.specifications, start=1):
        pref = f"specifications[{idx}]"
        if not spec.ifcSchema:
            errors.append(f"{pref}.ifcSchema is required")

        # --- applicability (entities) ---
        if not spec.applicability_entities:
            errors.append(f"{pref}.applicability_entities must contain at least one entity facet")
        else:
            for j, ent in enumerate(spec.applicability_entities, start=1):
                if not getattr(ent, "ifcClass", None):
                    errors.append(f"{pref}.applicability_entities[{j}].ifcClass (IFC class URI) is required")
                # if VALID_IFC_CLASSES and ent.ifcClass not in VALID_IFC_CLASSES: ...

        # --- property requirements ---
        for k, pf in enumerate(spec.requirements_properties, start=1):
            base_ok = bool(getattr(pf, "baseName", None))
            uri_ok  = bool(getattr(pf, "uri", None))
            if not (base_ok or uri_ok):
                errors.append(f"{pref}.requirements_properties[{k}] must define baseName or uri")
            if not getattr(pf, "propertySet", None):
                errors.append(f"{pref}.requirements_properties[{k}].propertySet is required/recommended")
            if getattr(pf, "cardinality", None) not in {
                Cardinality.required, Cardinality.optional, Cardinality.prohibited
            }:
                errors.append(f"{pref}.requirements_properties[{k}].cardinality invalid")

    return errors
