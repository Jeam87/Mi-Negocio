import os, json, urllib.parse, urllib.request, urllib.error, base64, uuid, secrets
from http.server import BaseHTTPRequestHandler

def responder(h, data, code=200):
    body=json.dumps(data,ensure_ascii=False).encode()
    h.send_response(code)
    h.send_header("Access-Control-Allow-Origin","*")
    h.send_header("Access-Control-Allow-Methods","POST, OPTIONS")
    h.send_header("Access-Control-Allow-Headers","Content-Type")
    h.send_header("Content-Type","application/json; charset=utf-8")
    h.send_header("Content-Length",str(len(body)))
    h.end_headers(); h.wfile.write(body)

def leer_json(h):
    try:
        n=int(h.headers.get("Content-Length","0"))
        return json.loads(h.rfile.read(n).decode() or "{}")
    except Exception: return {}

def env(n): return os.getenv(n,"").strip()
SUPABASE_URL=env("SUPABASE_URL")
SUPABASE_KEY=env("SUPABASE_SERVICE_ROLE_KEY")
STRIPE_SECRET_KEY=env("STRIPE_SECRET_KEY")
STORE_URL=env("STORE_URL")

def supabase_request(method, table, data=None, filters=None, select=None, prefer="return=representation"):
    if not SUPABASE_URL: raise RuntimeError("Falta SUPABASE_URL.")
    if not SUPABASE_KEY: raise RuntimeError("Falta SUPABASE_SERVICE_ROLE_KEY.")
    url=SUPABASE_URL.rstrip()+"/rest/v1/"+table
    q=[]
    for k,v in (filters or {}).items():
        q.append(urllib.parse.quote(k,safe="")+"=eq."+urllib.parse.quote(str(v),safe=""))
    if select: q.append("select="+urllib.parse.quote(select,safe=""))
    if q: url+="?"+"&".join(q)
    body=None if data is None else json.dumps(data,ensure_ascii=False).encode()
    r=urllib.request.Request(url,data=body,method=method)
    r.add_header("apikey",SUPABASE_KEY); r.add_header("Authorization","Bearer "+SUPABASE_KEY)
    r.add_header("Content-Type","application/json"); r.add_header("Accept","application/json"); r.add_header("Prefer",prefer)
    try:
        with urllib.request.urlopen(r,timeout=25) as x:
            t=x.read().decode(); return json.loads(t) if t else []
    except urllib.error.HTTPError as e:
        try: t=e.read().decode()
        except Exception: t=""
        raise RuntimeError(t or ("Error de Supabase HTTP "+str(e.code)))

def supabase_rpc(name,data):
    url=SUPABASE_URL.rstrip()+"/rest/v1/rpc/"+name
    r=urllib.request.Request(url,data=json.dumps(data).encode(),method="POST")
    r.add_header("apikey",SUPABASE_KEY); r.add_header("Authorization","Bearer "+SUPABASE_KEY)
    r.add_header("Content-Type","application/json"); r.add_header("Accept","application/json")
    try:
        with urllib.request.urlopen(r,timeout=25) as x:
            t=x.read().decode(); return json.loads(t) if t else None
    except urllib.error.HTTPError as e:
        try: t=e.read().decode()
        except Exception: t=""
        raise RuntimeError(t or ("Error RPC HTTP "+str(e.code)))

def cargar_negocio(nid):
    rows=supabase_request("GET","negocios",filters={"id":nid},
        select="id,user_id")
    if not rows: raise RuntimeError("No se encontró el negocio.")
    return rows[0]

def cargar_datos_negocio(nid):
    data=supabase_rpc("store_get_business_data",{"p_negocio_id":nid})
    if isinstance(data,str):
        try: data=json.loads(data)
        except Exception: data={}
    if not isinstance(data,dict):
        data={}
    # Stripe Connect guarda su cuenta en una fila de negocio_data identificada
    # por el UUID del negocio; el RPC anterior devuelve la fila del correo.
    # Unimos únicamente los dos campos de conexión, sin sobrescribir catálogo
    # ni configuración comercial guardada por la aplicación principal.
    filas=supabase_request("GET","negocio_data",filters={"user_id":nid},select="data")
    if filas:
        extra=filas[0].get("data") or {}
        if isinstance(extra,str):
            try: extra=json.loads(extra)
            except Exception: extra={}
        if isinstance(extra,dict):
            for clave in ("stripe_account_id","stripeAccountId","stripe_connected"):
                if clave in extra:
                    data[clave]=extra[clave]
    return data

def cargar_stripe(nid):
    return cargar_datos_negocio(nid)

def cargar_productos(nid,ids,data=None):
    data=data if isinstance(data,dict) else cargar_datos_negocio(nid)
    raw=data.get("productosV2_"+nid) or data.get("productosV2") or []
    if isinstance(raw,str):
        try: raw=json.loads(raw)
        except Exception: raw=[]
    if not isinstance(raw,list): raw=[]
    catalogo={}
    for p in raw:
        if not isinstance(p,dict): continue
        pid=str(p.get("id") or "").strip()
        destino=str(p.get("destinoVenta") or "ambas").strip().lower()
        if pid and not p.get("esBase") and destino in ("online","ambas"):
            catalogo[pid]={
                "id":pid,
                "name":p.get("nombre") or "Producto",
                "price":p.get("venta",0),
                "stock":p.get("stock"),
                "category":p.get("categoria") or "Otros"
            }
    out=[]; seen=set()
    for pid in ids:
        pid=str(pid).strip()
        if not pid or pid in seen: continue
        seen.add(pid)
        if pid not in catalogo:
            raise RuntimeError("No se encontró el producto "+pid+" en el catálogo de esta tienda.")
        out.append(catalogo[pid])
    return out


def calcular_consumo_inventario(data,items,nid):
    if not isinstance(data,dict): return []
    catalog_raw=data.get("productosV2_"+str(nid)) or data.get("productosV2") or []
    if isinstance(catalog_raw,str):
        try: catalog_raw=json.loads(catalog_raw)
        except Exception: catalog_raw=[]
    inv_raw=data.get("inventarioMaestro_"+str(nid)) or data.get("inventarioMaestro") or []
    if isinstance(inv_raw,str):
        try: inv_raw=json.loads(inv_raw)
        except Exception: inv_raw=[]
    if not isinstance(catalog_raw,list) or not isinstance(inv_raw,list): return []
    catalog={str(p.get("id")):p for p in catalog_raw if isinstance(p,dict) and p.get("id") is not None}
    inventory={str(x.get("id")):x for x in inv_raw if isinstance(x,dict) and x.get("id") is not None}
    factors={"g":1.0,"kg":1000.0,"ml":1.0,"l":1000.0,"pza":1.0}
    def unit(u):
        u=str(u or "kg").strip().lower()
        return "l" if u in ("litro","litros") else u
    def convert(qty,src,dst):
        src=unit(src); dst=unit(dst)
        if src==dst: return float(qty)
        if src not in factors or dst not in factors: return float(qty)
        if (src in ("g","kg")) != (dst in ("g","kg")): return float(qty)
        if (src in ("ml","l")) != (dst in ("ml","l")): return float(qty)
        if src=="pza" or dst=="pza": return float(qty)
        return float(qty)*factors[src]/factors[dst]
    totals={}
    def expand(product,multiplier=1.0,stack=None,depth=0):
        if depth>12 or not isinstance(product,dict): return
        stack=set(stack or [])
        pid=str(product.get("id",""))
        if pid in stack: return
        stack.add(pid)
        recipe=product.get("receta")
        if isinstance(recipe,str):
            try: recipe=json.loads(recipe)
            except Exception: recipe=[]
        if not isinstance(recipe,list): return
        for part in recipe:
            if not isinstance(part,dict): continue
            inv_id=part.get("invId")
            if inv_id is not None:
                inv=inventory.get(str(inv_id))
                if not inv: continue
                try: amount=float(part.get("cu",part.get("cant",0)) or 0)*multiplier
                except Exception: continue
                if amount<=0: continue
                inv_unit=inv.get("unidad") or part.get("uu") or "kg"
                amount=convert(amount,part.get("uu") or inv_unit,inv_unit)
                totals[str(inv_id)]=totals.get(str(inv_id),0.0)+amount
                continue
            base_id=part.get("baseId")
            if base_id is None: continue
            base=catalog.get(str(base_id))
            if not base: continue
            rendimiento=base.get("rendimiento") or {}
            try:
                yield_qty=float(rendimiento.get("cant",0) or 0)
                used=float(part.get("cant",part.get("cu",0)) or 0)
            except Exception: continue
            if yield_qty<=0 or used<=0: continue
            yield_unit=rendimiento.get("uni") or "pza"
            fraction=convert(used,part.get("uu") or yield_unit,yield_unit)/yield_qty
            expand(base,multiplier*fraction,stack,depth+1)
    for item in items:
        product=catalog.get(str(item.get("product_id","")))
        if not product: continue
        try: quantity=int(item.get("cantidad",0) or 0)
        except Exception: quantity=0
        if quantity>0: expand(product,float(quantity))
    return [{"inv_id":k,"cantidad":round(v,6)} for k,v in totals.items() if v>0]

def preparar_items(received,products):
    if not isinstance(received,list) or not received: raise RuntimeError("El carrito está vacío.")
    mp={str(p["id"]):p for p in products}; out=[]; total=0.0
    cantidades={}
    for it in received:
        if not isinstance(it,dict): raise RuntimeError("Hay un producto inválido.")
        pid=str(it.get("product_id","")).strip()
        try: qty=int(it.get("cantidad",0) or 0)
        except Exception: qty=0
        if not pid or qty<=0: raise RuntimeError("Producto o cantidad inválida.")
        p=mp.get(pid)
        if not p: raise RuntimeError("Producto no válido.")
        cantidades[pid]=cantidades.get(pid,0)+qty
        stock=p.get("stock")
        if stock is not None and stock!="":
            try: s=int(stock)
            except Exception: s=0
            if s<cantidades[pid]: raise RuntimeError("No hay suficientes unidades de "+str(p.get("name","producto"))+".")
        try: price=float(p.get("price",0) or 0)
        except Exception: price=0
        if price<=0: raise RuntimeError("El producto "+str(p.get("name","producto"))+" no tiene un precio válido.")
        sub=round(price*qty,2); total+=sub
        out.append({"product_id":str(p["id"]),"nombre":p.get("name","Producto"),"precio":round(price,2),"cantidad":qty,"subtotal":sub})
    return out,round(total,2)

def contenido(items):
    return " | ".join("{} x{} = ${:.2f}".format(i["nombre"],i["cantidad"],i["subtotal"]) for i in items)

def stripe_post(path,form,account):
    if not STRIPE_SECRET_KEY: raise RuntimeError("Falta STRIPE_SECRET_KEY.")
    if not account: raise RuntimeError("Este negocio todavía no tiene Stripe conectado.")
    body=urllib.parse.urlencode(form).encode()
    r=urllib.request.Request("https://api.stripe.com"+path,data=body,method="POST")
    auth=base64.b64encode((STRIPE_SECRET_KEY+":").encode()).decode()
    r.add_header("Authorization","Basic "+auth); r.add_header("Stripe-Account",account)
    r.add_header("Content-Type","application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(r,timeout=30) as x: return json.loads(x.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try: raw=e.read().decode()
        except Exception: raw=""
        try: msg=json.loads(raw).get("error",{}).get("message") or raw
        except Exception: msg=raw
        raise RuntimeError(msg or "Error de Stripe.")

def borrar_pedido(oid):
    try: supabase_request("DELETE","store_orders",filters={"id":oid},prefer="return=minimal")
    except Exception: pass

def devolver_stock(nid,items,consumos):
    try: return supabase_rpc("store_adjust_order_inventory",{"p_negocio_id":nid,"p_items":items,"p_consumos":consumos,"p_delta":1})
    except Exception as e:
        print("ADVERTENCIA al devolver existencias:",str(e))
        return None

def crear_entrega(nid,pedido):
    entrega={
        "negocio_id":nid,
        "fecha_venta":str(pedido.get("created_at",""))[:10] or None,
        "fecha_entrega":pedido.get("fecha_entrega"),
        "hora_entrega":pedido.get("hora_entrega"),
        "contenido":pedido.get("contenido",""),
        "observaciones":pedido.get("comentarios",""),
        "quien_ordena":pedido.get("cliente_nombre",""),
        "telefono_ordena":pedido.get("cliente_telefono",""),
        "entregar_a":pedido.get("direccion","") if pedido.get("tipo_entrega")=="domicilio" else "Recoger en tienda",
        "estado":"pendiente"
    }
    return supabase_request("POST","entregas_programadas",data=entrega)

def modo_prueba_preview():
    # El modo de simulación solo puede activarse en despliegues Preview de Vercel.
    return os.getenv("VERCEL_ENV", "").strip().lower()=="preview" and env("STORE_ORDER_TEST_MODE").lower()=="true"

def simular_pedido_preview(d, host):
    # No consulta Supabase, no modifica inventario y nunca llama a Stripe.
    metodo=str(d.get("metodo_pago","efectivo") or "efectivo").strip().lower()
    if metodo=="stripe":
        raise RuntimeError("En esta vista de pruebas solo se simula el pago en efectivo. Stripe no se ejecuta ni se realiza ningún cobro.")
    items=d.get("items",[])
    if not isinstance(items,list) or not items:
        raise RuntimeError("Agrega al menos un producto para probar el pedido.")
    total=0.0
    for item in items:
        if not isinstance(item,dict): raise RuntimeError("Hay un producto de prueba inválido.")
        try:
            cantidad=int(item.get("cantidad",0) or 0)
            precio=float(item.get("precio",0) or 0)
        except Exception:
            raise RuntimeError("La cantidad o el precio de prueba no son válidos.")
        if cantidad<=0 or precio<0: raise RuntimeError("La cantidad o el precio de prueba no son válidos.")
        total+=cantidad*precio
    host=str(host or "").split(":")[0].strip().lower()
    if not host.endswith(".vercel.app"):
        raise RuntimeError("No se pudo identificar el dominio seguro de la vista previa.")
    token="PRUEBA_"+secrets.token_urlsafe(32)
    tracking_url="https://"+host+"/seguimiento.html?t="+urllib.parse.quote(token)
    return {"ok":True,"modo_prueba":True,"metodo_pago":"efectivo",
        "order_id":"PRUEBA-"+uuid.uuid4().hex[:8].upper(),
        "tracking_url":tracking_url,
        "mensaje":"SIMULACIÓN: el pedido no se guardó, no se descontó inventario y no se realizó ningún cobro."}

def crear_pedido(d):
    nid=str(d.get("negocio_id","")).strip()
    if not nid: raise RuntimeError("Falta negocio_id.")
    negocio=cargar_negocio(nid); uid=negocio.get("user_id")
    if not uid: raise RuntimeError("El negocio no tiene user_id.")
    # La tienda envía los datos agrupados; aceptar también el formato plano antiguo.
    cliente=d.get("cliente") if isinstance(d.get("cliente"),dict) else {}
    entrega=d.get("entrega") if isinstance(d.get("entrega"),dict) else {}
    received=d.get("items",[])
    ids=[str(x.get("product_id","")).strip() for x in received if isinstance(x,dict) and x.get("product_id")]
    config_data=cargar_stripe(nid)
    products=cargar_productos(nid,ids,config_data)
    items,subtotal=preparar_items(received,products)
    consumos=calcular_consumo_inventario(config_data,items,nid)

    nombre=str(d.get("cliente_nombre") or cliente.get("nombre") or "").strip()
    tel=str(d.get("cliente_telefono") or cliente.get("telefono") or "").strip()
    email=str(d.get("cliente_email") or cliente.get("email") or "").strip()
    tipo=str(d.get("tipo_entrega") or entrega.get("tipo") or "domicilio").strip().lower()
    direccion=str(d.get("direccion") or entrega.get("direccion") or "").strip()
    referencia=str(d.get("referencia") or entrega.get("referencia") or "").strip()
    fecha=str(d.get("fecha_entrega") or entrega.get("fecha") or "").strip()
    hora=str(d.get("hora_entrega") or entrega.get("hora") or "").strip()
    comentarios=str(d.get("comentarios","") or "").strip()
    metodo=str(d.get("metodo_pago","stripe") or "stripe").strip().lower()

    # Leer la configuración vigente desde la nube; nunca confiar en precios enviados por el navegador.
    raw_config=config_data.get("empresaConfig_"+nid) or config_data.get("empresaConfig") or {}
    if isinstance(raw_config,str):
        try: raw_config=json.loads(raw_config)
        except Exception: raw_config={}
    if not isinstance(raw_config,dict): raw_config={}
    if raw_config.get("tiendaActiva",True) is False:
        raise RuntimeError("La tienda en línea está cerrada temporalmente.")

    # Horario por día (hora local de México). Si un día está desactivado, no se aceptan pedidos.
    horarios=raw_config.get("horariosTienda") or {}
    if horarios:
        try:
            from zoneinfo import ZoneInfo
            from datetime import datetime
            ahora=datetime.now(ZoneInfo("America/Mexico_City"))
            nombres_dia=["lunes","martes","miercoles","jueves","viernes","sabado","domingo"]
            regla=horarios.get(nombres_dia[ahora.weekday()],{})
            if regla and regla.get("activo") is False:
                raise RuntimeError("Hoy la tienda no recibe pedidos.")
            if regla and regla.get("activo") is True:
                apertura=str(regla.get("abre","00:00"))
                cierre=str(regla.get("cierra","23:59"))
                actual=ahora.strftime("%H:%M")
                if apertura <= cierre:
                    dentro=apertura <= actual <= cierre
                else:
                    dentro=actual >= apertura or actual <= cierre
                if not dentro:
                    raise RuntimeError("La tienda está fuera de su horario de atención.")
        except RuntimeError:
            raise
        except Exception:
            raise RuntimeError("No se pudo validar el horario de la tienda. Intenta más tarde.")

    envio=0.0
    descuento_envio=0.0
    pais=str(d.get("pais") or entrega.get("pais") or "").strip()
    estado=str(d.get("estado") or entrega.get("estado") or "").strip()
    ciudad=str(d.get("ciudad") or entrega.get("ciudad") or "").strip()
    colonia=str(d.get("colonia") or entrega.get("colonia") or "").strip()
    porcentaje_descuento=0.0
    if tipo=="domicilio":
        tarifas=raw_config.get("tarifasColonias") or []
        if not tarifas:
            raise RuntimeError("El negocio todavía no ha configurado zonas de envío a domicilio. Elige recoger en tienda o contacta al negocio.")
        if tarifas:
            if pais and estado and ciudad and colonia:
                regla=next((x for x in tarifas if isinstance(x,dict)
                    and str(x.get("pais","")).strip().casefold()==pais.casefold()
                    and str(x.get("estado","")).strip().casefold()==estado.casefold()
                    and str(x.get("ciudad","")).strip().casefold()==ciudad.casefold()
                    and str(x.get("colonia","")).strip().casefold()==colonia.casefold()
                    and x.get("activa",True) is not False),None)
            else:
                # Compatibilidad temporal con tarifas antiguas mientras el administrador las reclasifica.
                candidatas=[x for x in tarifas if isinstance(x,dict) and not x.get("pais") and
                    str(x.get("colonia","")).strip().casefold()==colonia.casefold() and x.get("activa",True) is not False]
                regla=candidatas[0] if len(candidatas)==1 else None
            if not regla:
                raise RuntimeError("Selecciona una zona de entrega válida: país, estado, ciudad y colonia.")
            try: envio=max(0.0,float(regla.get("envio",0) or 0))
            except Exception: envio=0.0
            rangos=regla.get("descuentos")
            if isinstance(rangos,list) and rangos:
                aplicable=[t for t in rangos if isinstance(t,dict) and float(t.get("desde",0) or 0)<=subtotal]
                if aplicable:
                    elegido=max(aplicable,key=lambda t:float(t.get("desde",0) or 0))
                    try: porcentaje_descuento=max(0.0,min(100.0,float(elegido.get("porcentaje",0) or 0)))
                    except Exception: porcentaje_descuento=0.0
                # El porcentaje de apoyo se calcula sobre el subtotal de productos, no sobre la tarifa del taxi.
                # El negocio cubre ese apoyo al taxista.
                descuento_envio=round(min(envio, max(0.0, subtotal)*porcentaje_descuento/100),2)
            else:
                # Compatibilidad con descuentos guardados en el formato anterior.
                tipo_desc=str(regla.get("descuentoTipo","ninguno") or "ninguno").lower()
                try: valor=max(0.0,float(regla.get("descuentoValor",0) or 0))
                except Exception: valor=0.0
                if tipo_desc=="gratis": descuento_envio=envio
                elif tipo_desc=="fijo": descuento_envio=min(envio,valor)
                elif tipo_desc=="porcentaje": descuento_envio=min(envio,envio*min(valor,100)/100)
                porcentaje_descuento=round((descuento_envio/envio*100),2) if envio else 0.0
    envio=round(envio,2)
    descuento_envio=round(min(envio,descuento_envio),2)
    total=round(subtotal+envio-descuento_envio,2)
    if tipo=="domicilio":
        ubicacion=", ".join(x for x in [pais,estado,ciudad,("Colonia "+colonia) if colonia else ""] if x)
        if ubicacion and ubicacion.casefold() not in direccion.casefold():
            direccion=(direccion+" - "+ubicacion).strip(" -")

    if not nombre: raise RuntimeError("Falta el nombre del cliente.")
    if not tel: raise RuntimeError("Falta el teléfono del cliente.")
    if tipo not in ("domicilio","recoger","pickup"): tipo="domicilio"
    if tipo=="domicilio" and not direccion: raise RuntimeError("Falta la dirección de entrega.")
    if metodo not in ("stripe","efectivo"): metodo="stripe"

    oid=str(uuid.uuid4())
    tracking_token=secrets.token_urlsafe(32)
    tracking_url="https://mi-negocio-mauve.vercel.app/seguimiento.html?t="+urllib.parse.quote(tracking_token)
    pedido={
        "id":oid,"tracking_token":tracking_token,"negocio_id":nid,"cliente_nombre":nombre,"cliente_telefono":tel,
        "cliente_email":email,"tipo_entrega":tipo,"direccion":direccion,"referencia":referencia,
        "fecha_entrega":fecha or None,"hora_entrega":hora or None,"comentarios":comentarios,
        "contenido":contenido(items) + ((" | Envío a " + ", ".join(x for x in [pais,estado,ciudad,colonia] if x) + ": $" + "%.2f" % max(0.0, envio-descuento_envio) + " (descuento " + "%.2f" % porcentaje_descuento + "%)") if tipo=="domicilio" else ""),
        "metodo_pago":metodo,"total":total,
        "estado":"pendiente","estado_pago":"pendiente","agenda_created":False,
        "consumo_inventario":consumos
    }
    stock_applied=False
    try:
        rows=supabase_request("POST","store_orders",data=pedido)
        if rows: pedido=rows[0]; oid=str(pedido.get("id",oid))
        supabase_request("POST","store_order_items",data=[
            {"order_id":oid,"product_id":i["product_id"],"nombre":i["nombre"],"precio":i["precio"],"cantidad":i["cantidad"],"subtotal":i["subtotal"]} for i in items
        ])
        supabase_rpc("store_adjust_order_inventory",{"p_negocio_id":nid,"p_items":[{"product_id":i["product_id"],"cantidad":i["cantidad"]} for i in items],"p_consumos":consumos,"p_delta":-1})
        stock_applied=True
    except Exception:
        if stock_applied:
            devolver_stock(nid,[{"product_id":i["product_id"],"cantidad":i["cantidad"]} for i in items],consumos)
        borrar_pedido(oid)
        raise

    if metodo=="efectivo":
        try:
            rows=supabase_request("PATCH","store_orders",
                data={"estado":"confirmado","estado_pago":"pendiente"},filters={"id":oid})
            if rows: pedido=rows[0]
            crear_entrega(nid,pedido)
            supabase_request("PATCH","store_orders",data={"agenda_created":True},filters={"id":oid},select=None)
        except Exception as e:
            return {"ok":True,"metodo_pago":"efectivo","order_id":oid,"tracking_url":tracking_url,"total":total,"agenda_warning":str(e)}
        return {"ok":True,"metodo_pago":"efectivo","order_id":oid,"tracking_url":tracking_url,"total":total,"mensaje":"Pedido registrado correctamente. Pago pendiente en efectivo."}

    sd=cargar_stripe(nid)
    account=sd.get("stripe_account_id") or sd.get("stripeAccountId") or ""
    if not account:
        devolver_stock(nid,[{"product_id":i["product_id"],"cantidad":i["cantidad"]} for i in items],consumos)
        borrar_pedido(oid)
        raise RuntimeError("Este negocio todavía no tiene Stripe conectado.")

    try: stripe_pct=max(0.0,min(100.0,float(raw_config.get("stripeCostoPorcentaje",0) or 0)))
    except Exception: stripe_pct=0.0
    costo_stripe_estimado=round(total*stripe_pct/100,2)

    success=str(d.get("success_url","") or "").strip()
    cancel=str(d.get("cancel_url","") or "").strip()
    if not success:
        if not STORE_URL: raise RuntimeError("Falta STORE_URL o success_url.")
        sep="&" if "?" in STORE_URL else "?"
        success=STORE_URL+sep+"pago=exito&order_id="+urllib.parse.quote(oid)+"&session_id={CHECKOUT_SESSION_ID}"
    if not cancel:
        if not STORE_URL: raise RuntimeError("Falta STORE_URL o cancel_url.")
        sep="&" if "?" in STORE_URL else "?"
        cancel=STORE_URL+sep+"pago=cancelado&order_id="+urllib.parse.quote(oid)

    form={
        "mode":"payment","success_url":success,"cancel_url":cancel,
        "client_reference_id":oid,"customer_email":email,
        "automatic_payment_methods[enabled]":"true",
        "metadata[order_id]":oid,"metadata[negocio_id]":nid,
        "metadata[cliente_nombre]":nombre[:500],"metadata[cliente_telefono]":tel[:500],
        "metadata[fecha_entrega]":fecha[:100],"metadata[hora_entrega]":hora[:100],
        "metadata[stripe_cost_pct]":str(stripe_pct),"metadata[stripe_cost_estimate_mxn]":str(costo_stripe_estimado)
    }
    for n,i in enumerate(items):
        form[f"line_items[{n}][price_data][currency]"]="mxn"
        form[f"line_items[{n}][price_data][unit_amount]"]=str(int(round(i["precio"]*100)))
        form[f"line_items[{n}][price_data][product_data][name]"]=str(i["nombre"])[:500]
        form[f"line_items[{n}][quantity]"]=str(i["cantidad"])
    if envio > descuento_envio:
        form["line_items[{}][price_data][currency]".format(len(items))]="mxn"
        form["line_items[{}][price_data][unit_amount]".format(len(items))]=str(int(round((envio-descuento_envio)*100)))
        form["line_items[{}][price_data][product_data][name]".format(len(items))]="Envío a "+(colonia or "domicilio")
        form["line_items[{}][quantity]".format(len(items))]="1"

    try:
        session=stripe_post("/v1/checkout/sessions",form,account)
        url=session.get("url")
        if not url: raise RuntimeError("Stripe no devolvió el enlace de pago.")
    except Exception as e:
        devolver_stock(nid,[{"product_id":i["product_id"],"cantidad":i["cantidad"]} for i in items],consumos)
        borrar_pedido(oid)
        raise RuntimeError("No se pudo crear el pago de Stripe: "+str(e))

    sid=session.get("id","")
    supabase_request("PATCH","store_orders",
        data={"stripe_session_id":sid,"estado":"pendiente","estado_pago":"pendiente"},
        filters={"id":oid},select=None)
    return {"ok":True,"metodo_pago":"stripe","order_id":oid,"stripe_session_id":sid,"url":url,"tracking_url":tracking_url,"total":total,"costo_stripe_estimado":costo_stripe_estimado}

class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self): responder(self,{"ok":True})
    def do_POST(self):
        try:
            datos=leer_json(self)
            if modo_prueba_preview():
                responder(self,simular_pedido_preview(datos,self.headers.get("Host", "")),200)
                return
            responder(self,crear_pedido(datos),200)
        except Exception as e:
            print("ERROR crear-pedido-tienda:",str(e))
            responder(self,{"ok":False,"msg":str(e)},400)
