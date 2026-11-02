-- Una fila por sucursal: id = "{id_comercio}-{id_bandera}-{id_sucursal}" de SEPA.
CREATE TABLE IF NOT EXISTS comercio (
    id          TEXT PRIMARY KEY,
    cadena      TEXT NOT NULL,
    nombre      TEXT NOT NULL,
    direccion   TEXT,
    localidad   TEXT,
    provincia   TEXT,
    lat         REAL,
    lon         REAL
);

-- codigo = EAN si es real; si no, "{id_comercio}:{id_producto}" (código interno de la cadena).
CREATE TABLE IF NOT EXISTS producto (
    id          INTEGER PRIMARY KEY,
    codigo      TEXT NOT NULL UNIQUE,
    ean         TEXT,
    descripcion TEXT NOT NULL,
    marca       TEXT,
    cantidad    REAL,           -- en unidad base
    unidad      TEXT,           -- 'kg', 'l' o 'un'
    categoria   TEXT,
    origen      TEXT            -- sucursal que definió descripción y tamaño: la de menor id (determinista)
);

CREATE TABLE IF NOT EXISTS precio (
    producto_id  INTEGER NOT NULL REFERENCES producto(id),
    comercio_id  TEXT    NOT NULL REFERENCES comercio(id),
    precio_lista REAL    NOT NULL,
    precio_promo REAL,
    fecha        TEXT    NOT NULL,
    UNIQUE (producto_id, comercio_id, fecha)   -- idempotencia: el UPSERT no duplica
);

CREATE INDEX IF NOT EXISTS idx_precio_comercio ON precio(comercio_id);
CREATE INDEX IF NOT EXISTS idx_producto_ean ON producto(ean);
