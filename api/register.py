from http.server import BaseHTTPRequestHandler
import json
class handler(BaseHTTPRequestHandler):
 def send(self,o,c):
  raw=json.dumps(o,ensure_ascii=False).encode();self.send_response(c);self.send_header("Access-Control-Allow-Origin","*");self.send_header("Access-Control-Allow-Methods","POST, OPTIONS");self.send_header("Access-Control-Allow-Headers","Content-Type");self.send_header("Content-Type","application/json; charset=utf-8");self.end_headers();self.wfile.write(raw)
 def do_OPTIONS(self):
  self.send_response(204);self.send_header("Access-Control-Allow-Origin","*");self.send_header("Access-Control-Allow-Methods","POST, OPTIONS");self.send_header("Access-Control-Allow-Headers","Content-Type");self.end_headers()
 def do_POST(self):
  self.send({"ok":False,"msg":"El registro de nuevas cuentas está temporalmente deshabilitado mientras se protege el acceso. Tu cuenta y tus datos actuales no se modifican. Si ya tienes cuenta, pulsa ENTRAR o usa recuperación de contraseña."},410)
