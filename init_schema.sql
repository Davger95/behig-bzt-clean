-- === UNITS ===
CREATE TABLE unit (
    guid UUID PRIMARY KEY,
    symbol TEXT NOT NULL,
    name TEXT,
    description TEXT
);

-- === CLASSIFICATIONS ===
CREATE TABLE classification (
    guid UUID PRIMARY KEY,
    system TEXT NOT NULL,
    code TEXT NOT NULL,
    name TEXT
);

-- === PROPERTIES ===
CREATE TABLE property (
    guid UUID PRIMARY KEY,
    name TEXT NOT NULL,
    definition TEXT,
    data_type TEXT NOT NULL, -- e.g. Text, Number, Boolean, Enum
    unit_guid UUID REFERENCES unit(guid),
    bsdd_uri TEXT,
    reference_code TEXT,
    status TEXT DEFAULT 'Draft'
);

-- === PROPERTY SETS ===
CREATE TABLE property_set (
    guid UUID PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT
);

-- === PROPERTY TO PROPERTY SET ===
CREATE TABLE property_to_pset (
    property_guid UUID REFERENCES property(guid),
    pset_guid UUID REFERENCES property_set(guid),
    sort_order INT,
    PRIMARY KEY (property_guid, pset_guid)
);

-- === PROPERTY TO CLASS ===
CREATE TABLE property_to_class (
    property_guid UUID REFERENCES property(guid),
    class_guid UUID REFERENCES classification(guid),
    PRIMARY KEY (property_guid, class_guid)
);
