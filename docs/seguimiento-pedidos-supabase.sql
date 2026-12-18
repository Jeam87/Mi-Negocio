-- Mi Negocio: token privado para seguimiento público de pedidos.
-- Revisar en la rama de desarrollo antes de ejecutar en Supabase.
ALTER TABLE public.store_orders
  ADD COLUMN IF NOT EXISTS tracking_token text;

CREATE UNIQUE INDEX IF NOT EXISTS store_orders_tracking_token_uidx
  ON public.store_orders (tracking_token)
  WHERE tracking_token IS NOT NULL;

COMMENT ON COLUMN public.store_orders.tracking_token IS
  'Token secreto de alta entropía usado únicamente para consultar el estado público del pedido.';
