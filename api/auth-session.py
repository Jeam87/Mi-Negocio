from http.server import BaseHTTPRequestHandler
import json, os, time, urllib.request, urllib.error, urllib.parse
def send(h,o,c=200):
 raw=json.dumps(o,ensure_ascii=False).encode();h.send_response(c);h.send_header("Access-Control-Allow-Origin","*");h.send_header("Access-Control-Allow-Methods","POST, OPTIONS");h.send_header("Access-Control-Allow-Headers","Content-Type");h.send_header("Content-Type","application/json; charset=utf-8");h.send_header("Cache-Control","no-store");h.end_headers();h.wfile.write(raw)
def env(n):return (os.environ.get(n) or "").strip()
def business(uid):
 base=env("SUPABASE_URL").rstrip("/");key=env("SUPABASE_SERVICE_ROLE_KEY");url=base+"/rest/v1/negocios?user_id=eq."+urllib.parse.quote(str(uid),safe="")+"&select=id&limit=1"
 req=urllib.request.Request(url,method="GET");req.add_header("apikey",key);req.add_header("Authorization","Bearer "+key)
 with urllib.request.urlopen(req,timeout=20) as r:rows=json.loads(r.read().decode() or "[]")
 if not rows:raise RuntimeError("No encontramos el negocio asociado a esta cuenta.")
 return str(rows[0]["id"])
class handler(BaseHTTPRequestHandler):
 def do_OPTIONS(self):
  self.send_response(204);self.send_header("Access-Control-Allow-Origin","*");self.send_header("Access-Control-Allow-Methods","POST, OPTIONS");self.send_header("Access-Control-Allow-Headers","Content-Type");self.end_headers()
 def do_POST(self):
  try:
   n=int(self.headers.get("Content-Length",0));b=json.loads(self.rfile.read(n).decode() if n else "{}");rt=(b.get("refresh_token") or "").strip();base=env("SUPABASE_URL").rstrip("/");anon=env("SUPABASE_ANON_KEY")
   if not rt or not base or not anon:return send(self,{"ok":False,"msg":"La sesión terminó. Inicia sesión nuevamente."},401)
   req=urllib.request.Request(base+"/auth/v1/token?grant_type=refresh_token",data=json.dumps({"refresh_token":rt}).encode(),method="POST");req.add_header("apikey",anon);req.add_header("Authorization","Bearer "+anon);req.add_header("Content-Type","application/json")
   with urllib.request.urlopen(req,timeout=20) as r:s=json.loads(r.read().decode() or "{}")
   u=s.get("user") or {};access=s.get("access_token")
   if not access or not u.get("id") or not u.get("email"):return send(self,{"ok":False,"msg":"No se pudo renovar la sesión."},401)
   bid=business(u["id"]);exp=int(s.get("expires_in") or 3600)
   return send(self,{"ok":True,"email":u["email"].lower(),"user_id":u["id"],"negocio_id":bid,"access_token":access,"refresh_token":s.get("refresh_token"),"expires_at":int(time.time()*1000)+exp*1000})
  except urllib.error.HTTPError:return send(self,{"ok":False,"msg":"La sesión venció. Inicia sesión nuevamente."},401)
  except Exception as e:return send(self,{"ok":False,"msg":str(e)[:300]},500)
