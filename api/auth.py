from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, quote
import json, os, time, urllib.request, urllib.error
from datetime import datetime, timezone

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


def authenticated_user_id(handler):
    header = (handler.headers.get("Authorization") or "").strip()
    if not header.lower().startswith("bearer "):
        raise PermissionError("Tu sesión no está validada. Vuelve a iniciar sesión.")
    token = header[7:].strip()
    base = env("SUPABASE_URL").rstrip("/")
    anon = env("SUPABASE_ANON_KEY")
    if not token or not base or not anon:
        raise PermissionError("No se pudo validar tu sesión. Vuelve a iniciar sesión.")
    req = urllib.request.Request(base + "/auth/v1/user", method="GET")
    req.add_header("apikey", anon)
    req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            user = json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError:
        raise PermissionError("Tu sesión venció o no es válida. Vuelve a iniciar sesión.")
    uid = user.get("id")
    if not uid:
        raise PermissionError("La sesión no contiene una identidad válida.")
    return str(uid)


def admin_rest(method, path, payload=None, prefer=None):
    base = env("SUPABASE_URL").rstrip("/")
    key = env("SUPABASE_SERVICE_ROLE_KEY")
    if not base or not key:
        raise RuntimeError("Falta la conexión segura con la base de datos.")
    url = base + "/rest/v1/" + path
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=raw, method=method)
    req.add_header("apikey", key)
    req.add_header("Authorization", "Bearer " + key)
    req.add_header("Accept", "application/json")
    if payload is not None:
        req.add_header("Content-Type", "application/json")
    if prefer:
        req.add_header("Prefer", prefer)
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            body = response.read().decode("utf-8") or "[]"
            return json.loads(body)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError("No se pudo consultar o actualizar el pedido: " + detail[:350])


def pedidos_tienda_operation(handler, body):
    uid = authenticated_user_id(handler)
    negocio_id = business_for_user(uid)
    action = str(body.get("action") or "list").strip().lower()

    if action == "list":
        orders = admin_rest(
            "GET",
            "store_orders?negocio_id=eq." + quote(negocio_id, safe="") +
            "&select=*&order=created_at.desc&limit=500"
        )
        if not isinstance(orders, list):
            orders = []
        ids = [str(x.get("id")) for x in orders if isinstance(x, dict) and x.get("id")]
        items = []
        if ids:
            items = admin_rest(
                "GET",
                "store_order_items?order_id=in.(" + ",".join(ids) + ")&select=*&order=created_at.asc"
            )
        por_pedido = {}
        for item in (items if isinstance(items, list) else []):
            por_pedido.setdefault(str(item.get("order_id") or ""), []).append(item)
        for order in orders:
            order["items"] = por_pedido.get(str(order.get("id") or ""), [])
        return {"ok": True, "orders": orders}, 200

    if action == "tracking-link":
        import secrets
        order_id = str(body.get("order_id") or "").strip()
        if not order_id:
            return {"ok": False, "msg": "Falta el identificador del pedido."}, 400
        path = ("store_orders?id=eq." + quote(order_id, safe="") +
                "&negocio_id=eq." + quote(negocio_id, safe=""))
        rows = admin_rest("GET", path + "&select=id,tracking_token&limit=1")
        if not rows:
            return {"ok": False, "msg": "No encontramos ese pedido en tu negocio."}, 404
        token = str(rows[0].get("tracking_token") or "").strip()
        if not token:
            admin_rest("PATCH", path + "&or=(tracking_token.is.null,tracking_token.eq.)&select=id,tracking_token",
                       {"tracking_token": secrets.token_urlsafe(32)}, "return=representation")
            rows = admin_rest("GET", path + "&select=tracking_token&limit=1")
            token = str((rows[0] if rows else {}).get("tracking_token") or "").strip()
        if not token:
            return {"ok": False, "msg": "No se pudo generar el enlace."}, 500
        return {"ok": True, "tracking_token": token}, 200

    if action == "update":
        order_id = str(body.get("order_id") or "").strip()
        estado = str(body.get("estado") or "").strip().lower()
        permitidos = {"recibido", "preparando", "en_camino", "entregado"}
        if not order_id:
            return {"ok": False, "msg": "Falta el identificador del pedido."}, 400
        if estado not in permitidos:
            return {"ok": False, "msg": "El estado seleccionado no es válido."}, 400
        actualizado = admin_rest(
            "PATCH",
            "store_orders?id=eq." + quote(order_id, safe="") +
            "&negocio_id=eq." + quote(negocio_id, safe="") +
            "&select=id,estado,estado_pago,entregado_at",
            {"estado": estado, "updated_at": datetime.now(timezone.utc).isoformat(),
             **({"entregado_at": datetime.now(timezone.utc).isoformat()} if estado == "entregado" else {})},
            "return=representation"
        )
        if not actualizado:
            return {"ok": False, "msg": "No encontramos ese pedido en tu negocio."}, 404
        return {"ok": True, "order": actualizado[0]}, 200

    if action == "mark-paid":
        order_id = str(body.get("order_id") or "").strip()
        if not order_id:
            return {"ok": False, "msg": "Falta el identificador del pedido."}, 400
        actualizado = admin_rest(
            "PATCH",
            "store_orders?id=eq." + quote(order_id, safe="") +
            "&negocio_id=eq." + quote(negocio_id, safe="") +
            "&estado_pago=neq.pagado&select=id,estado,estado_pago",
            {"estado_pago": "pagado", "updated_at": datetime.now(timezone.utc).isoformat()},
            "return=representation"
        )
        if not actualizado:
            return {"ok": False, "msg": "No encontramos el pedido o ya estaba marcado como pagado."}, 404
        return {"ok": True, "order": actualizado[0]}, 200

    return {"ok": False, "msg": "Acción de pedidos no reconocida."}, 400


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
            elif operation == "store-orders":
                result, status = pedidos_tienda_operation(self, body)
            elif operation == "register":
                result, status = ({"ok": False, "msg": "El registro de nuevas cuentas está temporalmente deshabilitado mientras se protege el acceso. Tu cuenta y tus datos actuales no se modifican. Si ya tienes cuenta, pulsa ENTRAR o usa recuperación de contraseña."}, 410)
            else:
                result, status = ({"ok": False, "msg": "Operación de autenticación no reconocida."}, 404)
            send(self, result, status)
        except PermissionError as error:
            send(self, {"ok": False, "msg": str(error)[:350]}, 401)
        except Exception as error:
            send(self, {"ok": False, "msg": str(error)[:350]}, 500)
