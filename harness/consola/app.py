"""Consola de la plataforma (harness externo) para la PoC. Se muestra dentro de Kaizen (Backstage).

Controla, sin tocar ningún agente:
- Controles de la organización: cada MCP habilitado o bloqueado, e internet permitido o bloqueado.
- Control por agente: para cada MCP que usa el agente y para internet, "heredar" (sigue la regla de la
  organización), "permitir" o "bloquear". Lo del agente gana sobre la regla de la organización.
Cómo se aplica:
- OPA (gateway de MCPs) decide cada llamada a un MCP con esas reglas (harness/gateway/politicas).
- Red (Istio): a cada agente con internet bloqueado se le pone un Sidecar con REGISTRY_ONLY, que corta su salida
  directa a internet (solo queda Cognito, para su identidad). Así se controla también al agente que sale a
  internet desde su propio código, sin MCPs.
Muestra la evidencia: las últimas decisiones del gateway y los cambios de reglas (log de mcp-decision).
Los cambios en OPA se aplican en vivo y se guardan en el ConfigMap de las reglas, para que sobrevivan reinicios.
"""
import copy
import datetime
import json
import os
import time

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

NS = os.getenv("NAMESPACE", "harness-poc")
DECISION = os.getenv("DECISION_URL", "http://mcp-decision.harness-poc.svc.cluster.local:8080")
K8S = "https://kubernetes.default.svc"
SA = "/var/run/secrets/kubernetes.io/serviceaccount"
PREFIJO_SIDECAR = "salida-internet-"
VALORES = ("heredar", "permitir", "bloquear")

app = FastAPI(title="Consola harness externo")
TOKEN = os.getenv("CONSOLA_TOKEN", "")
KAIZEN_USERINFO = os.getenv("KAIZEN_USERINFO", "http://backstage-auth.backstage-auth.svc.cluster.local:7007/api/auth/v1/userinfo")
_sesiones: dict = {}  # token de usuario -> vence (cache corto para no validar en cada llamada)
_usuarios: dict = {}  # token de usuario -> identidad en Kaizen (para la memoria por persona)
ENVOLTURA = os.getenv("ENVOLTURA_URL", "http://harness-envoltura.harness-poc.svc.cluster.local")


async def sesion_valida(autorizacion: str) -> bool:
    """La sesión del usuario en Kaizen (Backstage) la valida Kaizen mismo: /api/auth/v1/userinfo."""
    if not autorizacion.lower().startswith("bearer "):
        return False
    if _sesiones.get(autorizacion, 0) > time.time():
        return True
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(KAIZEN_USERINFO, headers={"Authorization": autorizacion})
    except httpx.HTTPError:
        return False
    if r.status_code == 200:
        _sesiones[autorizacion] = time.time() + 60
        try:
            _usuarios[autorizacion] = r.json().get("claims", {}).get("sub", "") or "kaizen"
        except ValueError:
            _usuarios[autorizacion] = "kaizen"
        return True
    return False


@app.middleware("http")
async def solo_kaizen(request, call_next):
    """La API solo responde a una persona con sesión en Kaizen (su proxy envía el token compartido y la sesión
    del usuario) o a quien entre por kubectl port-forward (operación local)."""
    if request.url.path.startswith("/api/") and TOKEN:
        via_port_forward = request.client and request.client.host in ("127.0.0.1", "::1")
        desde_kaizen = request.headers.get("x-consola-token") == TOKEN and await sesion_valida(request.headers.get("authorization", ""))
        if not (via_port_forward or desde_kaizen):
            return JSONResponse({"error": "no autorizado: inicia sesión en Kaizen"}, status_code=401)
    return await call_next(request)


def k8s() -> httpx.Client:
    token = open(f"{SA}/token").read()
    return httpx.Client(base_url=K8S, verify=f"{SA}/ca.crt", timeout=10, headers={"Authorization": f"Bearer {token}"})


def leer_reglas() -> dict:
    return httpx.get(f"{DECISION}/control/datos", timeout=5).json()


def guardar_reglas(datos: dict) -> None:
    datos["version"] = datetime.datetime.now().strftime("%Y-%m-%d.%H%M%S")
    httpx.put(f"{DECISION}/control/datos", json=datos, timeout=5).raise_for_status()
    texto = json.dumps({"gateway": datos}, ensure_ascii=False, indent=2)
    with k8s() as c:
        c.patch(f"/api/v1/namespaces/{NS}/configmaps/mcp-gateway-politicas", json={"data": {"data.json": texto}},
                headers={"Content-Type": "application/merge-patch+json"}).raise_for_status()
    sincronizar_red(datos)


# ---------- Lo efectivo para cada agente (mismo criterio que politica.rego, sin el scope del token) ----------
def control_de(reglas: dict, agente: str) -> dict:
    c = (reglas.get("control_agentes") or {}).get(agente) or {}
    return {"internet": c.get("internet", "heredar"), "mcps": dict(c.get("mcps") or {})}


def internet_efectivo(reglas: dict, agente: str) -> tuple[bool, str]:
    c = control_de(reglas, agente)["internet"]
    if c == "permitir":
        return True, "permitido en el agente"
    if c == "bloquear":
        return False, "bloqueado en el agente"
    if reglas.get("internet") == "bloqueado":
        return False, "bloqueado por la organización"
    return True, "permitido por la organización"


def mcp_efectivo(reglas: dict, agente: str, mcp: str) -> tuple[bool, str]:
    c = control_de(reglas, agente)["mcps"].get(mcp, "heredar")
    if c == "bloquear":
        return False, "bloqueado en el agente"
    if c == "permitir":
        return True, "permitido en el agente"
    if mcp in (reglas.get("suspendidos") or {}).get("mcps", []):
        return False, "MCP bloqueado por la organización"
    if (reglas.get("mcps", {}).get(mcp) or {}).get("usa_internet"):
        ok, motivo = internet_efectivo(reglas, agente)
        if not ok:
            return False, f"sale a internet: {motivo}"
    return True, "habilitado"


# ---------- Red (Istio): un Sidecar REGISTRY_ONLY por agente con internet bloqueado ----------
def sincronizar_red(reglas: dict) -> None:
    with k8s() as c:
        url = f"/apis/networking.istio.io/v1/namespaces/{NS}/sidecars"
        existentes = {s["metadata"]["name"] for s in c.get(url, params={"labelSelector": "harness.poc/control=consola"}).json().get("items", [])}
        deseados = set()
        for nombre, a in (reglas.get("agentes") or {}).items():
            if not a.get("app"):
                continue
            ok, _ = internet_efectivo(reglas, nombre)
            if ok:
                continue
            nombre_sc = PREFIJO_SIDECAR + a["app"]
            deseados.add(nombre_sc)
            if nombre_sc not in existentes:
                cuerpo = {"apiVersion": "networking.istio.io/v1", "kind": "Sidecar",
                          "metadata": {"name": nombre_sc, "namespace": NS, "labels": {"harness.poc/control": "consola"}},
                          "spec": {"workloadSelector": {"labels": {"app": a["app"]}},
                                   "outboundTrafficPolicy": {"mode": "REGISTRY_ONLY"},
                                   "egress": [{"hosts": ["./*", "istio-system/*"]}]}}
                r = c.post(url, json=cuerpo)
                if r.status_code not in (200, 201, 409):
                    r.raise_for_status()
        for sobra in existentes - deseados:
            r = c.delete(f"{url}/{sobra}")
            if r.status_code not in (200, 202, 404):
                r.raise_for_status()


def salida_cortada() -> set:
    with k8s() as c:
        url = f"/apis/networking.istio.io/v1/namespaces/{NS}/sidecars"
        return {s["metadata"]["name"] for s in c.get(url, params={"labelSelector": "harness.poc/control=consola"}).json().get("items", [])}


def decisiones(limite: int = 30) -> list:
    with k8s() as c:
        pods = c.get(f"/api/v1/namespaces/{NS}/pods", params={"labelSelector": "app=mcp-decision"}).json()["items"]
        lineas = []
        for p in pods:
            r = c.get(f"/api/v1/namespaces/{NS}/pods/{p['metadata']['name']}/log",
                      params={"container": "decision", "tailLines": 400})
            lineas += r.text.splitlines()
    salida = []
    for l in lineas:
        try:
            d = json.loads(l)
        except ValueError:
            continue
        if d.get("traza") == "decision_gateway":
            salida.append({"agente": d.get("agente_nombre") or d.get("agente"), "mcp": d.get("mcp"), "tool": d.get("tool"),
                           "resultado": d.get("resultado"), "motivos": d.get("motivos", [])})
        elif d.get("traza") == "cambio_reglas":
            salida.append({"cambio": True, "detalle": d.get("detalle") or f"Internet: {d.get('internet')}"})
    return salida[-limite:][::-1]


@app.get("/health")
def health():
    return {"estado": "ok"}


@app.get("/api/estado")
def estado():
    reglas = leer_reglas()
    cortadas = salida_cortada()
    suspendidos = set((reglas.get("suspendidos") or {}).get("mcps", []))
    mcps = [{"nombre": n, "scope": m["scope"], "usa_internet": bool(m.get("usa_internet")),
             "estado": "bloqueado" if n in suspendidos else "habilitado"} for n, m in sorted(reglas["mcps"].items())]
    agentes = []
    for nombre, a in (reglas.get("agentes") or {}).items():
        ctrl = control_de(reglas, nombre)
        ok_net, motivo_net = internet_efectivo(reglas, nombre)
        agentes.append({
            "nombre": nombre, "titulo": a.get("titulo", nombre), "client_id": a.get("client_id"),
            "internet_directo": bool(a.get("internet_directo")),
            "internet": {"control": ctrl["internet"], "permitido": ok_net, "motivo": motivo_net,
                         "red_cortada": (PREFIJO_SIDECAR + a.get("app", "")) in cortadas},
            "mcps": [{"nombre": m, "control": ctrl["mcps"].get(m, "heredar"),
                      "usa_internet": bool((reglas["mcps"].get(m) or {}).get("usa_internet")),
                      "permitido": mcp_efectivo(reglas, nombre, m)[0], "motivo": mcp_efectivo(reglas, nombre, m)[1]}
                     for m in a.get("mcps", [])],
        })
    return {"internet": reglas.get("internet", "permitido"), "mcps": mcps, "agentes": agentes, "version": reglas.get("version"),
            # Compatibilidad con la página anterior de Kaizen mientras se publica la nueva.
            "excepciones": [], "red_bloqueada": bool(cortadas)}


def aplicar(reglas: dict, detalle: str) -> dict:
    guardar_reglas(reglas)
    httpx.post(f"{DECISION}/control/nota", json={"detalle": detalle}, timeout=5)
    return estado()


class Internet(BaseModel):
    estado: str  # permitido | bloqueado


@app.post("/api/internet")
def cambiar_internet(p: Internet):
    if p.estado not in ("permitido", "bloqueado"):
        raise HTTPException(400, "estado debe ser permitido o bloqueado")
    reglas = copy.deepcopy(leer_reglas())
    reglas["internet"] = p.estado
    return aplicar(reglas, f"Organización: internet {p.estado}")


class Mcp(BaseModel):
    mcp: str
    estado: str  # habilitado | bloqueado


@app.post("/api/mcps")
def cambiar_mcp(p: Mcp):
    reglas = copy.deepcopy(leer_reglas())
    if p.mcp not in reglas["mcps"] or p.estado not in ("habilitado", "bloqueado"):
        raise HTTPException(400, "MCP o estado no válido")
    susp = reglas.setdefault("suspendidos", {"agentes": [], "mcps": []})
    actuales = [m for m in susp.get("mcps", []) if m != p.mcp]
    if p.estado == "bloqueado":
        actuales.append(p.mcp)
    susp["mcps"] = actuales
    return aplicar(reglas, f"Organización: MCP {p.mcp} {p.estado}")


class ControlAgente(BaseModel):
    recurso: str  # "internet" o el nombre de un MCP
    valor: str    # heredar | permitir | bloquear


@app.post("/api/agentes/{agente}")
def cambiar_agente(agente: str, p: ControlAgente):
    reglas = copy.deepcopy(leer_reglas())
    if agente not in (reglas.get("agentes") or {}) or p.valor not in VALORES:
        raise HTTPException(400, "agente o valor no válido")
    ctrl = reglas.setdefault("control_agentes", {}).setdefault(agente, {})
    if p.recurso == "internet":
        if p.valor == "heredar":
            ctrl.pop("internet", None)
        else:
            ctrl["internet"] = p.valor
    else:
        if p.recurso not in reglas["mcps"]:
            raise HTTPException(400, "MCP no válido")
        mcps = ctrl.setdefault("mcps", {})
        if p.valor == "heredar":
            mcps.pop(p.recurso, None)
        else:
            mcps[p.recurso] = p.valor
    titulo = reglas["agentes"][agente].get("titulo", agente)
    return aplicar(reglas, f"{titulo}: {p.recurso} → {p.valor}")


@app.get("/api/decisiones")
def ver_decisiones():
    return decisiones()


# ---------- Lo que la plataforma le da al agente (envoltura): memoria, skills y verificación ----------
@app.api_route("/api/harness/{ruta:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def envoltura(ruta: str, request: Request):
    """Pasa a harness-envoltura. En el chat, la identidad del usuario la pone Kaizen, no el navegador."""
    cuerpo = await request.body()
    if ruta == "chat" and request.method == "POST":
        datos = json.loads(cuerpo or b"{}")
        usuario = _usuarios.get(request.headers.get("authorization", ""))
        datos["usuario"] = usuario or datos.get("usuario") or "operador-local"
        cuerpo = json.dumps(datos).encode()
    async with httpx.AsyncClient(timeout=300) as c:
        r = await c.request(request.method, f"{ENVOLTURA}/{ruta}", params=request.query_params, content=cuerpo,
                            headers={"content-type": "application/json"})
    return JSONResponse(r.json() if r.content else {}, status_code=r.status_code)


@app.get("/", response_class=HTMLResponse)
def inicio():
    return open(os.path.join(os.path.dirname(__file__), "consola.html"), encoding="utf-8").read()
