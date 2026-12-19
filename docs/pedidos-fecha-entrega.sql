-- Ejecutar antes de publicar el historial por fecha de entrega.
ALTER TABLE public.store_orders ADD COLUMN IF NOT EXISTS entregado_at timestamptz;
