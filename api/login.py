from http.server import BaseHTTPRequestHandler
import json, os, time, urllib.request, urllib.parse, urllib.error
def send(h,obj,code=200):
 raw=json.dumps(obj,ensure_ascii=False).encode();h.send_response(code);h.send_header("Access-Control-Allow-Origin","*");h.send_header("Access-Control-Allow-Methods","POST, OPTIONS");h.send_header("Access-Control-Allow-Headers","Content-Type");h.send_header("Content-Type","application/json; charset=utf-8");h.send_header("Cache-Control","no-store");h.end_headers();h.wfile.write(raw)
def env(n): return (os.environ.get(n) or "").strip()
def call(url,payload,key):
 req=urllib.request.Request(url,data=json.dumps(payload).encode(),method="POST");req.add_header("apikey",key);req.add_header("Authorization","Bearer "+key);req.add_header("Content-Type","application/json")
 with urllib.request.urlopen(req,timeout=20) as r:return json.loads(r.read().decode() or "{}")
def business_for_user(uid):
 base=env("SUPABASE_URL").rstrip("/");key=env("SUPABASE_SERVICE_ROLE_KEY")
 if not base or not key:raise RuntimeError("Falta la conexión segura con la base de datos.")
 url=base+"/rest/v1/negocios?user_id=eq."+urllib.parse.quote(str(uid),safe="")+"&select=id&limit=1"
 req=urllib.request.Request(url,method="GET");req.add_header("apikey",key);req.add_header("Authorization","Bearer "+key)
 with urllib.request.urlopen(req,timeout=20) as r:rows=json.loads(r.read().decode() or "[]")
 if not rows:raise RuntimeError("Tu cuenta inició sesión, pero no encontramos el negocio asociado. No se modificó ningún dato; solicita revisión.")
 return str(rows[0]["id"])
class handler(BaseHTTPRequestHandler):
 def do_OPTIONS(self):
  self.send_response(204);self.send_header("Access-Control-Allow-Origin","*");self.send_header("Access-Control-Allow-Methods","POST, OPTIONS");self.send_header("Access-Control-Allow-Headers","Content-Type");self.end_headers()
 def do_POST(self):
  try:
   n=int(self.headers.get("Content-Length",0));b=json.loads(self.rfile.read(n).decode() if n else "{}");email=(b.get("email") or "").strip().lower();password=b.get("password") or ""
   if not email or not password:return send(self,{"ok":False,"msg":"Escribe tu correo y contraseña."},400)
   base=env("SUPABASE_URL").rstrip("/");anon=env("SUPABASE_ANON_KEY")
   if not base or not anon:return send(self,{"ok":False,"msg":"Falta configurar la conexión de autenticación."},500)
   s=call(base+"/auth/v1/token?grant_type=password",{"email":email,"password":password},anon);u=s.get("user") or {};access=s.get("access_token")
   if not access or not u.get("id") or not u.get("email"):return send(self,{"ok":False,"msg":"Supabase no devolvió una sesión válida."},401)
   bid=business_for_user(u["id"]);expires=int(s.get("expires_in") or 3600)
   return send(self,{"ok":True,"email":u["email"].lower(),"user_id":u["id"],"negocio_id":bid,"access_token":access,"refresh_token":s.get("refresh_token"),"expires_at":int(time.time()*1000)+expires*1000})
  except urllib.error.HTTPError as e:
   if e.code in (400,401):return send(self,{"ok":False,"msg":"El correo o la contraseña no coinciden, o la cuenta requiere confirmar el correo."},401)
   return send(self,{"ok":False,"msg":"No se pudo validar el acceso con Supabase."},502)
  except Exception as e:return send(self,{"ok":False,"msg":str(e)[:350]},500)
