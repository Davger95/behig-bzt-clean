# app/models/ids.py
from pydantic import BaseModel, Field, validator
from typing import List, Optional, Literal
from enum import Enum

class Cardinality(str, Enum):
    required="required"; optional="optional"; prohibited="prohibited"

class IfcSchema(str, Enum):
    IFC2X3="IFC2X3"; IFC4="IFC4"; IFC4X3_ADD2="IFC4X3_ADD2"

class FileMetadata(BaseModel):
    title: str
    version: str
    author: Optional[str] = None
    description: Optional[str] = None
    purpose: Optional[str] = None
    date: Optional[str] = None  # ISO date

class EntityFacet(BaseModel):
    ifcClass: str
    predefinedType: Optional[str] = None

class PropertyRestriction(BaseModel):
    enumerations: Optional[List[str]] = None
    minInclusive: Optional[str] = None
    maxInclusive: Optional[str] = None
    minExclusive: Optional[str] = None
    maxExclusive: Optional[str] = None
    pattern: Optional[str] = None

class PropertyFacet(BaseModel):
    propertySet: str
    baseName: str
    dataType: Optional[str] = None   # e.g., IFCLABEL, IFCINTEGER, IFCLENGTHMEASURE
    uri: Optional[str] = None
    restriction: Optional[PropertyRestriction] = None
    cardinality: Cardinality = Cardinality.required

class ClassificationFacet(BaseModel):
    system: str
    value: str
    uri: Optional[str] = None

class MaterialFacet(BaseModel):
    value: Optional[str] = None
    uri: Optional[str] = None

class Specification(BaseModel):
    name: str
    description: Optional[str] = None
    ifcSchema: IfcSchema
    applicability_entities: List[EntityFacet] = Field(default_factory=list)
    applicability_classifications: List[ClassificationFacet] = Field(default_factory=list)
    applicability_materials: List[MaterialFacet] = Field(default_factory=list)
    requirements_properties: List[PropertyFacet] = Field(default_factory=list)
    optionality: Cardinality = Cardinality.required

class IdsFile(BaseModel):
    metadata: FileMetadata
    specifications: List[Specification] = Field(default_factory=list)
