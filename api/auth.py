from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, quote
import json, os, time, urllib.request, urllib.error

def env(name):
    return (os.environ.get(name) or "").strip()

def send(h, obj, code=200):
    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    h.send_response(code)
    h.send_header("Access-Control-Allow-Origin", "*")
    h.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
    h.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Cache-Control", "no-store")
    h.end_headers()
    h.wfile.write(raw)

def post_json(url, payload, key):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST")
    req.add_header("apikey", key)
    req.add_header("Authorization", "Bearer " + key)
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.loads(response.read().decode() or "{}")

def business_for_user(uid):
    base = env("SUPABASE_URL").rstrip("/")
    key = env("SUPABASE_SERVICE_ROLE_KEY")
    if not base or not key:
        raise RuntimeError("Falta la conexión segura con la base de datos.")
    url = base + "/rest/v1/negocios?user_id=eq." + quote(str(uid), safe="") + "&select=id&limit=1"
    req = urllib.request.Request(url, method="GET")
    req.add_header("apikey", key)
    req.add_header("Authorization", "Bearer " + key)
    with urllib.request.urlopen(req, timeout=20) as response:
        rows = json.loads(response.read().decode() or "[]")
    if not rows:
        raise RuntimeError("No encontramos el negocio asociado a esta cuenta. No se modificó ningún dato; solicita revisión.")
    return str(rows[0]["id"])

def login(body):
    email = (body.get("email") or "").strip().lower()
    password = body.get("password") or ""
    if not email or not password:
        return {"ok": False, "msg": "Escribe tu correo y contraseña."}, 400
    base = env("SUPABASE_URL").rstrip("/")
    anon = env("SUPABASE_ANON_KEY")
    if not base or not anon:
        return {"ok": False, "msg": "Falta configurar la conexión de autenticación."}, 500
    try:
        session = post_json(base + "/auth/v1/token?grant_type=password", {"email": email, "password": password}, anon)
    except urllib.error.HTTPError as error:
        if error.code in (400, 401):
            return {"ok": False, "msg": "El correo o la contraseña no coinciden, o la cuenta requiere confirmar el correo."}, 401
        return {"ok": False, "msg": "No se pudo validar el acceso con Supabase."}, 502
    user = session.get("user") or {}
    access = session.get("access_token")
    if not access or not user.get("id") or not user.get("email"):
        return {"ok": False, "msg": "Supabase no devolvió una sesión válida."}, 401
    bid = business_for_user(user["id"])
    expires = int(session.get("expires_in") or 3600)
    return {"ok": True, "email": user["email"].lower(), "user_id": user["id"],
            "negocio_id": bid, "access_token": access,
            "refresh_token": session.get("refresh_token"),
            "expires_at": int(time.time() * 1000) + expires * 1000}, 200

def refresh_session(body):
    refresh = (body.get("refresh_token") or "").strip()
    base = env("SUPABASE_URL").rstrip("/")
    anon = env("SUPABASE_ANON_KEY")
    if not refresh or not base or not anon:
        return {"ok": False, "msg": "La sesión terminó. Inicia sesión nuevamente."}, 401
    try:
        session = post_json(base + "/auth/v1/token?grant_type=refresh_token", {"refresh_token": refresh}, anon)
    except urllib.error.HTTPError:
        return {"ok": False, "msg": "La sesión venció. Inicia sesión nuevamente."}, 401
    user = session.get("user") or {}
    access = session.get("access_token")
    if not access or not user.get("id") or not user.get("email"):
        return {"ok": False, "msg": "No se pudo renovar la sesión."}, 401
    bid = business_for_user(user["id"])
    expires = int(session.get("expires_in") or 3600)
    return {"ok": True, "email": user["email"].lower(), "user_id": user["id"],
            "negocio_id": bid, "access_token": access,
            "refresh_token": session.get("refresh_token"),
            "expires_at": int(time.time() * 1000) + expires * 1000}, 200

def recover_password(body):
    email = (body.get("email") or "").strip().lower()
    if not email:
        return {"ok": False, "msg": "Falta el correo."}, 400
    base = env("SUPABASE_URL").rstrip("/")
    key = env("SUPABASE_SERVICE_ROLE_KEY")
    app = env("NEXTAUTH_URL").rstrip("/")
    if not base or not key:
        return {"ok": False, "msg": "Faltan las variables de Supabase en Vercel."}, 500
    if not app:
        return {"ok": False, "msg": "Falta NEXTAUTH_URL en Vercel."}, 500
    redirect = quote(app + "/reset-password.html", safe=":/")
    req = urllib.request.Request(base + "/auth/v1/recover?redirect_to=" + redirect,
        data=json.dumps({"email": email}).encode(),
        method="POST")
    req.add_header("apikey", key)
    req.add_header("Authorization", "Bearer " + key)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            response.read()
        return {"ok": True}, 200
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")
        return {"ok": False, "msg": "Supabase rechazó la recuperación: " + detail[:500]}, 502

def update_password(body):
    token = (body.get("access_token") or "").strip()
    password = body.get("password") or ""
    if not token:
        return {"ok": False, "msg": "El enlace de recuperación no es válido o ya venció."}, 401
    if len(password) < 6:
        return {"ok": False, "msg": "La contraseña debe tener al menos 6 caracteres."}, 400
    base = env("SUPABASE_URL").rstrip("/")
    key = env("SUPABASE_SERVICE_ROLE_KEY")
    if not base or not key:
        return {"ok": False, "msg": "Faltan las variables de Supabase en Vercel."}, 500
    req = urllib.request.Request(base + "/auth/v1/user",
        data=json.dumps({"password": password}).encode(), method="PUT")
    req.add_header("apikey", key)
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            response.read()
        return {"ok": True}, 200
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")
        return {"ok": False, "msg": "Supabase rechazó el cambio de contraseña: " + detail[:500]}, 502

class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode() if length else "{}")
            operation = parse_qs(urlparse(self.path).query).get("op", [""])[0]
            if operation == "login":
                result, status = login(body)
            elif operation == "refresh":
                result, status = refresh_session(body)
            elif operation == "recover":
                result, status = recover_password(body)
            elif operation == "update":
                result, status = update_password(body)
            elif operation == "register":
                result, status = ({"ok": False, "msg": "El registro de nuevas cuentas está temporalmente deshabilitado mientras se protege el acceso. Tu cuenta y tus datos actuales no se modifican. Si ya tienes cuenta, pulsa ENTRAR o usa recuperación de contraseña."}, 410)
            else:
                result, status = ({"ok": False, "msg": "Operación de autenticación no reconocida."}, 404)
            send(self, result, status)
        except Exception as error:
            send(self, {"ok": False, "msg": str(error)[:350]}, 500)
