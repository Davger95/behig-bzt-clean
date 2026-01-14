# app/models/bsdd.py
from pydantic import BaseModel, Field, validator, root_validator
from typing import List, Optional, Literal, Union
from enum import Enum
import re

class DataType(str, Enum):
    Boolean = "Boolean"
    Integer = "Integer"
    Real = "Real"
    String = "String"
    Time = "Time"
    Character = "Character"

class Status(str, Enum):
    Draft = "Draft"
    Preview = "Preview"
    Active = "Active"
    Deprecated = "Deprecated"

CODE_RX = re.compile(r'^[^#%/\\:\`\{\}\[\]\|;<>?~]+$')  # basic unsafe-char block

class AllowedValue(BaseModel):
    Code: Optional[str] = Field(None, max_length=20)
    Value: Optional[str] = None
    Description: Optional[str] = None
    SortNumber: Optional[int] = None

class Property(BaseModel):
    Code: str
    Name: str
    DataType: DataType
    Definition: Optional[str] = None
    Unit: Optional[str] = None
    Dimension: Optional[str] = None
    Example: Optional[str] = None
    # Globale AllowedValues (als Liste einfacher Strings ODER Objekte)
    AllowedValues: Optional[Union[List[AllowedValue], List[str]]] = None
    OwnedUri: Optional[str] = None
    # NEU: Globale Constraints
    MinInclusive: Optional[str] = None
    MaxInclusive: Optional[str] = None
    MinExclusive: Optional[str] = None
    MaxExclusive: Optional[str] = None
    Pattern: Optional[str] = None

    @validator("Code")
    def valid_code(cls, v):
        if not CODE_RX.match(v):
            raise ValueError("Illegal characters in Code")
        if v.startswith("Ifc") or v.startswith("Pset"):
            raise ValueError("Reserved prefix")
        return v

    @root_validator
    def boolean_no_enums(cls, values):
        if values.get("DataType") == DataType.Boolean and values.get("AllowedValues"):
            raise ValueError("Boolean must not define AllowedValues")
        # Zahlenspanne validieren (wenn beide gesetzt)
        mn, mx = values.get("MinInclusive"), values.get("MaxInclusive")
        if mn is not None and mx is not None:
            try:
                if float(mn) > float(mx):
                    raise ValueError("MinInclusive must be <= MaxInclusive")
            except ValueError:
                pass
        # Pattern Syntax
        pat = values.get("Pattern")
        if pat:
            try:
                re.compile(pat)
            except re.error:
                raise ValueError("Pattern is not a valid regex")
        return values

class ClassProperty(BaseModel):
    PropertyCode: Optional[str] = None
    PropertyUri: Optional[str] = None
    PropertySet: str
    IsRequired: bool = False
    Unit: Optional[str] = None
    # OVERRIDES (enger als global)
    AllowedValuesOverride: Optional[List[str]] = None
    MinInclusiveOverride: Optional[str] = None
    MaxInclusiveOverride: Optional[str] = None
    PatternOverride: Optional[str] = None
    # Sonstiges
    Remark: Optional[str] = None
    # (keine IDS-Felder hier nötig; Exporter macht Mapping)

    @root_validator
    def code_xor_uri(cls, v):
        pc, pu = v.get("PropertyCode"), v.get("PropertyUri")
        if bool(pc) == bool(pu):
            raise ValueError("Exactly one of PropertyCode or PropertyUri must be set")
        return v

class Class(BaseModel):
    Code: str
    Name: str
    ClassType: Literal["Class","Material","GroupOfProperties","AlternativeUse"] = "Class"
    RelatedIfcEntityNamesList: List[str] = Field(default_factory=list)
    DocumentReference: Optional[str] = None
    Definition: Optional[str] = None
    Description: Optional[str] = None
    ClassProperties: List[ClassProperty] = Field(default_factory=list)
    OwnedUri: Optional[str] = None

    @validator("Code")
    def class_code_rules(cls, v):
        if not CODE_RX.match(v):
            raise ValueError("Illegal characters in Class Code")
        if v.startswith("Ifc"):
            raise ValueError("Class Code must not start with 'Ifc'")
        return v

class Dictionary(BaseModel):
    OrganizationCode: str
    DictionaryCode: str
    DictionaryName: Optional[str] = None
    DictionaryVersion: str
    LanguageIsoCode: str
    LanguageOnly: bool = False
    UseOwnUri: bool = False
    DictionaryUri: Optional[str] = None
    Status: Optional[Status] = None
    Classes: List[Class] = Field(default_factory=list)
    Properties: List[Property] = Field(default_factory=list)

    @root_validator
    def uri_dependency(cls, v):
        if v.get("UseOwnUri") and not v.get("DictionaryUri"):
            raise ValueError("DictionaryUri required when UseOwnUri=true")
        return v
