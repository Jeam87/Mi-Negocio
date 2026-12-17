from http.server import BaseHTTPRequestHandler
from auth_helpers import authenticated_user
import json, os, urllib.request, urllib.parse
from urllib.parse import urlparse, parse_qs

class handler(BaseHTTPRequestHandler):
    def send(self, obj, code=200):
        self.send_response(code)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()

    def supabase(self):
        return ((os.environ.get("SUPABASE_URL") or "").strip().rstrip("/"),
                (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip())

    def get_rows(self, user_id):
        url, key = self.supabase()
        if not url or not key:
            raise RuntimeError("Faltan SUPABASE_URL o SUPABASE_SERVICE_ROLE_KEY en Vercel")
        target = f"{url}/rest/v1/negocio_data?user_id=eq.{urllib.parse.quote(user_id, safe='')}&select=user_id,data"
        req = urllib.request.Request(target, method="GET")
        req.add_header("apikey", key)
        req.add_header("Authorization", "Bearer " + key)
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8") or "[]")

    @staticmethod
    def as_dict(value):
        if isinstance(value, str):
            try: value = json.loads(value)
            except Exception: return {}
        return value if isinstance(value, dict) else {}

    @staticmethod
    def as_list(value):
        if isinstance(value, str):
            try: value = json.loads(value or "[]")
            except Exception: return None
        return value if isinstance(value, list) else None

    @staticmethod
    def inv_keys(data):
        return [k for k in data if (k == "inventarioMaestro" or k.startswith("inventarioMaestro_")) and k != "inventarioMaestro_updatedAt"]

    @staticmethod
    def business_id(data):
        value = data.get("session_negocio", "")
        if isinstance(value, str):
            try:
                decoded = json.loads(value)
                if isinstance(decoded, str): value = decoded
            except Exception: pass
        return str(value).strip() if value else ""

    def inv_sources(self, data):
        keys = self.inv_keys(data)
        bid = self.business_id(data)
        preferred = f"inventarioMaestro_{bid}" if bid else ""
        ordered = ([preferred] if preferred in keys else [])
        if "inventarioMaestro" in keys and "inventarioMaestro" not in ordered:
            ordered.append("inventarioMaestro")
        ordered += [k for k in keys if k not in ordered]
        return [a for k in ordered if (a := self.as_list(data.get(k))) is not None]

    @staticmethod
    def merge_lists(sources):
        out, pos = [], {}
        for arr in sources:
            for item in arr:
                if not isinstance(item, dict): continue
                ident = item.get("id")
                key = str(ident) if ident is not None else None
                if key is not None and key in pos:
                    current = out[pos[key]]
                    for field, value in item.items():
                        if value not in (None, "", []):
                            current[field] = value
                        else:
                            current.setdefault(field, value)
                else:
                    out.append(dict(item))
                    if key is not None: pos[key] = len(out) - 1
        return out

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8") if length else "{}")
            uid = authenticated_user(self)
            incoming = body.get("data") or {}
            if not isinstance(incoming, dict): return self.send({"ok": False, "msg": "data debe ser un objeto"}, 400)
            url, key = self.supabase()
            if not url or not key: return self.send({"ok": False, "msg": "Faltan SUPABASE_URL o SUPABASE_SERVICE_ROLE_KEY en Vercel"}, 500)

            rows = self.get_rows(uid)
            old = {}
            for row in rows: old.update(self.as_dict(row.get("data")))
            merged = dict(old)

            # FIX LOGO - extraer de empresaConfig si viene ahi
            def sacar_logo(d):
                try:
                    v = d.get("logo_url") or d.get("logoUrl") or ""
                    if v: return v
                    ec = d.get("empresaConfig") or d.get("empresaConfig_"+self.business_id(d)) or ""
                    if isinstance(ec, str):
                        try: ec = json.loads(ec)
                        except: ec = {}
                    if isinstance(ec, dict) and ec.get("logo"): return ec.get("logo")
                    for k2,v2 in d.items():
                        if k2.startswith("empresaConfig"):
                            vv = self.as_dict(v2)
                            if vv.get("logo"): return vv.get("logo")
                except: pass
                return ""

            old_logo = sacar_logo(old)
            new_logo = sacar_logo(incoming)
            if new_logo:
                merged["logo_url"] = new_logo
                merged["logoUrl"] = new_logo
            elif old_logo:
                merged["logo_url"] = old_logo
                merged["logoUrl"] = old_logo

            listas_union = ["inventarioMaestro", "productosV2", "proveedores", "clientes", "comandas", "ventas"]

            for k, v in incoming.items():
                if any(k == b or k.startswith(b + "_") for b in listas_union):
                    continue
                if k in ("logo_url", "logoUrl") and not v:
                    continue
                if k.startswith("empresaConfig") and not v:
                    continue
                merged[k] = v

            def fusionar(base_name):
                old_l, new_l = [], []
                for kk, vv in old.items():
                    if kk == base_name or kk.startswith(base_name + "_"):
                        a = self.as_list(vv)
                        if a is not None: old_l.append(a)
                for kk, vv in incoming.items():
                    if kk == base_name or kk.startswith(base_name + "_"):
                        a = self.as_list(vv)
                        if a is not None: new_l.append(a)
                if old_l or new_l:
                    comb = self.merge_lists(old_l + new_l)
                    merged[base_name] = comb
                    for kk in set([x for x in old if x==base_name or x.startswith(base_name+"_")] + [x for x in incoming if x==base_name or x.startswith(base_name+"_")] ):
                        merged[kk] = comb

            for base in listas_union:
                fusionar(base)

            # Las credenciales de sesión nunca deben persistirse dentro del respaldo del negocio.
            for session_key in list(merged):
                if str(session_key).startswith("session_"):
                    merged.pop(session_key, None)

            payload = json.dumps({"user_id": uid, "data": merged}, ensure_ascii=False).encode("utf-8")
            if rows:
                target = f"{url}/rest/v1/negocio_data?user_id=eq.{urllib.parse.quote(uid, safe='')}"
                req = urllib.request.Request(target, data=payload, method="PATCH")
            else:
                req = urllib.request.Request(f"{url}/rest/v1/negocio_data", data=payload, method="POST")
            req.add_header("apikey", key)
            req.add_header("Authorization", "Bearer " + key)
            req.add_header("Content-Type", "application/json")
            req.add_header("Prefer", "return=minimal")
            with urllib.request.urlopen(req, timeout=30) as r: r.read()
            return self.send({"ok": True, "user_id": uid, "logo_url": merged.get("logo_url","")})
        except PermissionError as e:
            return self.send({"ok": False, "msg": str(e)}, 401)
        except Exception as e:
            return self.send({"ok": False, "msg": str(e)}, 500)

    def do_GET(self):
        try:
            uid = authenticated_user(self)
            rows = self.get_rows(uid)
            data = {}
            for row in rows: data.update(self.as_dict(row.get("data")))
            return self.send({"ok": True, "data": data, "user_id": uid})
        except PermissionError as e:
            return self.send({"ok": False, "msg": str(e)}, 401)
        except Exception as e:
            return self.send({"ok": False, "msg": str(e)}, 500)
