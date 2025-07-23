import psycopg2
from rdflib import Graph, Namespace, Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD

# Verbindung zur PostgreSQL-Datenbank
conn = psycopg2.connect(
    dbname="propdict",
    user="propadmin",
    password="secret",
    host="localhost",  # falls du aus Docker/WSL heraus zugreifst: evtl. "host.docker.internal"
    port=5432
)
cur = conn.cursor()

# RDF-Graph initialisieren
g = Graph()

# Namespaces definieren
EX = Namespace("http://example.org/property/")
BSDD = Namespace("https://identifier.buildingsmart.org/def/bsdd/")
g.bind("ex", EX)
g.bind("bsdd", BSDD)
g.bind("rdfs", RDFS)

# Daten abrufen
cur.execute("SELECT guid, name, definition, data_type, unit_guid, bsdd_uri, reference_code, status FROM property")
rows = cur.fetchall()

# Properties als RDF-Triplets hinzufügen
for guid, name, definition, data_type, unit_guid, bsdd_uri, reference_code, status in rows:
    prop_uri = EX[guid]
    g.add((prop_uri, RDF.type, BSDD.Property))
    g.add((prop_uri, RDFS.label, Literal(name, lang="en")))
    if definition:
        g.add((prop_uri, BSDD["definition"], Literal(definition, lang="en")))
    if data_type:
        g.add((prop_uri, BSDD["hasDataType"], Literal(data_type)))
    if unit_guid:
        g.add((prop_uri, BSDD["hasUnit"], EX[unit_guid]))
    if reference_code:
        g.add((prop_uri, BSDD["referenceCode"], Literal(reference_code)))
    if status:
        g.add((prop_uri, BSDD["status"], Literal(status)))
    # bsdd_uri optional
    if bsdd_uri and bsdd_uri != "[optional]":
        g.add((prop_uri, BSDD["hasBsddURI"], URIRef(bsdd_uri)))

# Ergebnis als Turtle-Datei speichern
g.serialize("properties.ttl", format="turtle")

# Verbindung schließen
cur.close()
conn.close()

print("✅ Export abgeschlossen: properties.ttl")
