# app/exporters/ttl.py
from typing import List, Dict, Optional
from rdflib import Graph, Namespace, RDF, RDFS, URIRef, Literal

BSDD = Namespace("https://identifier.buildingsmart.org/def/bsdd/")
PSET = Namespace("http://example.org/pset/")
PROP = Namespace("http://example.org/property/")

def pdt_to_ttl(
    ifc_class_uri: str,
    bindings: List[Dict],
    *,
    class_label: Optional[str] = None,
    pset_base_iri: str = "http://example.org/pset/",
    prop_base_iri: str = "http://example.org/property/",
) -> str:
    """
    Build a minimal PDT TTL:
      - Each binding becomes a bsdd:Property
      - Property is scoped to the IFC class via bsdd:domainClass
      - PropertySet is attached via bsdd:propertySet

    Params
    ------
    ifc_class_uri : the official IFC class IRI (e.g. https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/class/IfcSlab)
    bindings : list of dicts like:
        {
          "property_code": "ThermalTransmittance",
          "pset": "Pset_SlabCommon",            # or full URI
          "label": "Thermal Transmittance",     # optional
          "datatype": "Real"                    # optional (as string)
        }
    class_label : optional rdfs:label to attach to the class IRI
    pset_base_iri / prop_base_iri : customize if you host ps/props elsewhere

    Returns
    -------
    Turtle string
    """
    g = Graph()
    g.bind("bsdd", BSDD)
    g.bind("rdfs", RDFS)

    cls = URIRef(ifc_class_uri)
    if class_label:
        g.add((cls, RDFS.label, Literal(class_label)))

    for b in bindings:
        code = b["property_code"]
        pset = b["pset"]

        prop_uri = URIRef(pset if code.startswith("http") else f"{prop_base_iri}{code}")
        pset_uri = URIRef(pset if str(pset).startswith("http") else f"{pset_base_iri}{pset}")

        g.add((prop_uri, RDF.type, BSDD.Property))
        g.add((prop_uri, BSDD.domainClass, cls))
        g.add((prop_uri, BSDD.propertySet, pset_uri))

        if lbl := b.get("label"):
            g.add((prop_uri, RDFS.label, Literal(lbl)))
        if dt := b.get("datatype"):
            # free-text for now; you can align to an enum later
            g.add((prop_uri, BSDD.hasDataType, Literal(dt)))

    return g.serialize(format="turtle")
