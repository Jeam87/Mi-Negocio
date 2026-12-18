import os, json, urllib.parse, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler

def send(h, data, code=200):
    body=json.dumps(data,ensure_ascii=False).encode()
    h.send_response(code)
    h.send_header("Access-Control-Allow-Origin","*")
    h.send_header("Access-Control-Allow-Methods","GET, OPTIONS")
    h.send_header("Content-Type","application/json; charset=utf-8")
    h.send_header("Cache-Control","no-store")
    h.send_header("Content-Length",str(len(body)))
    h.end_headers()
    h.wfile.write(body)

class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self): send(self,{"ok":True})
    def do_GET(self):
        try:
            token=urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("t",[""])[0].strip()
            if len(token)<40 or len(token)>100:
                return send(self,{"ok":False,"msg":"Enlace de seguimiento no válido."},404)
            # Los enlaces de prueba se atienden sin consultar ni leer pedidos reales.
            if os.getenv("VERCEL_ENV", "").strip().lower()=="preview" and os.getenv("STORE_ORDER_TEST_MODE", "").strip().lower()=="true" and token.startswith("PRUEBA_"):
                return send(self,{"ok":True,"estado":"recibido","estado_pago":"pendiente","created_at":None,"updated_at":None,"modo_prueba":True})
            base=os.getenv("SUPABASE_URL","").strip().rstrip("/")
            key=os.getenv("SUPABASE_SERVICE_ROLE_KEY","").strip()
            if not base or not key: raise RuntimeError("Servicio temporalmente no disponible.")
            query=urllib.parse.urlencode({"tracking_token":"eq."+token,"select":"estado,estado_pago,created_at,updated_at","limit":"1"})
            req=urllib.request.Request(base+"/rest/v1/store_orders?"+query,method="GET")
            req.add_header("apikey",key); req.add_header("Authorization","Bearer "+key)
            with urllib.request.urlopen(req,timeout=15) as response:
                rows=json.loads(response.read().decode() or "[]")
            if not rows: return send(self,{"ok":False,"msg":"No encontramos este pedido. Verifica el enlace."},404)
            p=rows[0]
            return send(self,{"ok":True,"estado":p.get("estado") or "pendiente","estado_pago":p.get("estado_pago") or "pendiente","created_at":p.get("created_at"),"updated_at":p.get("updated_at")})
        except Exception as e:
            print("ERROR seguimiento:",str(e))
            send(self,{"ok":False,"msg":"No se pudo consultar el pedido. Intenta de nuevo."},503)
