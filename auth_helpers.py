import os, json, urllib.request, urllib.error
def authenticated_user(handler):
 header=(handler.headers.get("Authorization") or "").strip()
 if not header.lower().startswith("bearer "):raise PermissionError("Tu sesión no está validada. Vuelve a iniciar sesión.")
 token=header[7:].strip();base=(os.environ.get("SUPABASE_URL") or "").strip().rstrip("/");anon=(os.environ.get("SUPABASE_ANON_KEY") or "").strip()
 if not token or not base or not anon:raise PermissionError("No se pudo validar tu sesión. Vuelve a iniciar sesión.")
 req=urllib.request.Request(base+"/auth/v1/user",method="GET");req.add_header("apikey",anon);req.add_header("Authorization","Bearer "+token)
 try:
  with urllib.request.urlopen(req,timeout=15) as r:user=json.loads(r.read().decode() or "{}")
 except urllib.error.HTTPError:raise PermissionError("Tu sesión venció o no es válida. Vuelve a iniciar sesión.")
 email=(user.get("email") or "").strip().lower()
 if not email or not user.get("id"):raise PermissionError("La sesión no contiene una identidad válida.")
 return email
