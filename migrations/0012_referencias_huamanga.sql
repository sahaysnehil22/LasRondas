-- Migration 0012: referencias_huamanga and unmapped_location_logs
CREATE TABLE IF NOT EXISTS referencias_huamanga (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  nombre TEXT NOT NULL,
  nombre_norm TEXT NOT NULL,
  aliases TEXT[] DEFAULT '{}',
  nivel INT NOT NULL,
  ambito TEXT DEFAULT 'urbano',
  distrito TEXT,
  tipo TEXT,
  geom_tipo TEXT DEFAULT 'punto',
  lat NUMERIC,
  lng NUMERIC,
  lat_fin NUMERIC,
  lng_fin NUMERIC,
  confianza TEXT DEFAULT 'alta',
  grupo_ambiguo TEXT,
  requiere_precision BOOLEAN DEFAULT FALSE,
  apto_cotizacion_auto BOOLEAN DEFAULT TRUE,
  activo BOOLEAN DEFAULT TRUE,
  fuente TEXT,
  origen_escalada_id UUID,
  creado_en TIMESTAMPTZ DEFAULT NOW(),
  aprobado_por TEXT,
  nota TEXT
);

CREATE INDEX IF NOT EXISTS idx_referencias_huamanga_norm ON referencias_huamanga (nombre_norm);
CREATE INDEX IF NOT EXISTS idx_referencias_huamanga_grupo ON referencias_huamanga (grupo_ambiguo);

CREATE TABLE IF NOT EXISTS unmapped_location_logs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  customer_id UUID,
  raw_text TEXT NOT NULL,
  normalized_text TEXT,
  resolution_status TEXT DEFAULT 'unmapped',
  created_at TIMESTAMPTZ DEFAULT NOW()
);
