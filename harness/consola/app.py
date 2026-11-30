"""Consola de la plataforma (harness externo) para la PoC. Se muestra dentro de Kaizen (Backstage).

Controla, sin tocar ningún agente:
- El interruptor de internet de la organización, en las dos capas a la vez:
  * OPA (gateway de MCPs): los MCPs marcados usa_internet se niegan, salvo excepción por agente y MCP.
  * Red (Istio): un Sidecar con REGISTRY_ONLY corta la salida directa a internet de todos los agentes
    (pods con la etiqueta harness.poc/tipo=agent); solo queda abierto Cognito, para la identidad.
- Las excepciones aprobadas (agente + MCP), con su justificación.
Muestra la evidencia: las últimas decisiones del gateway (log de mcp-decision).
Los cambios en OPA se aplican en vivo y se guardan en el ConfigMap de las reglas, para que sobrevivan reinicios.
"""
import copy
import datetime
import json
import os
import ssl
import time

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

NS = os.getenv("NAMESPACE", "harness-poc")
DECISION = os.getenv("DECISION_URL", "http://mcp-decision.harness-poc.svc.cluster.local:8080")
K8S = "https://kubernetes.default.svc"
SA = "/var/run/secrets/kubernetes.io/serviceaccount"
SIDECAR = "bloqueo-internet-agentes"

# Agentes sin identidad en OPA (no usan MCPs): se muestran igual en la consola.
AGENTES_SIN_MCP = [{"nombre": "internet-prueba_aiagent", "titulo": "Agente con internet", "client_id": None,
                    "nota": "Sale a internet desde su código, sin MCPs: lo controla la red"}]

app = FastAPI(title="Consola harness externo")
TOKEN = os.getenv("CONSOLA_TOKEN", "")


KAIZEN_USERINFO = os.getenv("KAIZEN_USERINFO", "http://backstage-auth.backstage-auth.svc.cluster.local:7007/api/auth/v1/userinfo")
_sesiones: dict = {}  # token de usuario -> vence (cache corto para no validar en cada llamada)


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
            from fastapi.responses import JSONResponse
            return JSONResponse({"error": "no autorizado: inicia sesión en Kaizen"}, status_code=401)
    return await call_next(request)


def k8s() -> httpx.Client:
    token = open(f"{SA}/token").read()
    return httpx.Client(base_url=K8S, verify=f"{SA}/ca.crt", timeout=10, headers={"Authorization": f"Bearer {token}"})


def leer_reglas() -> dict:
    return httpx.get(f"{DECISION}/control/datos", timeout=5).json()


def guardar_reglas(datos: dict) -> None:
    datos["version"] = datetime.datetime.now().strftime("%Y-%m-%d.%H%M%S")
    r = httpx.put(f"{DECISION}/control/datos", json=datos, timeout=5)
    r.raise_for_status()
    texto = json.dumps({"gateway": datos}, ensure_ascii=False, indent=2)
    with k8s() as c:
        c.patch(f"/api/v1/namespaces/{NS}/configmaps/mcp-gateway-politicas", json={"data": {"data.json": texto}},
                headers={"Content-Type": "application/merge-patch+json"}).raise_for_status()


def red_bloqueada() -> bool:
    with k8s() as c:
        return c.get(f"/apis/networking.istio.io/v1/namespaces/{NS}/sidecars/{SIDECAR}").status_code == 200


def bloquear_red(bloquear: bool) -> None:
    with k8s() as c:
        url = f"/apis/networking.istio.io/v1/namespaces/{NS}/sidecars"
        if bloquear:
            cuerpo = {"apiVersion": "networking.istio.io/v1", "kind": "Sidecar",
                      "metadata": {"name": SIDECAR, "namespace": NS, "labels": {"harness.poc/control": "consola"}},
                      "spec": {"workloadSelector": {"labels": {"harness.poc/tipo": "agent"}},
                               "outboundTrafficPolicy": {"mode": "REGISTRY_ONLY"},
                               "egress": [{"hosts": ["./*", "istio-system/*"]}]}}
            r = c.post(url, json=cuerpo)
            if r.status_code not in (200, 201, 409):
                r.raise_for_status()
        else:
            r = c.delete(f"{url}/{SIDECAR}")
            if r.status_code not in (200, 202, 404):
                r.raise_for_status()


def decisiones(limite: int = 25) -> list:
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
                           "resultado": d.get("resultado"), "motivos": d.get("motivos", []), "version": d.get("version")})
        elif d.get("traza") == "cambio_reglas":
            salida.append({"cambio": True, "internet": d.get("internet"), "excepciones": d.get("excepciones_internet"),
                           "version": d.get("version")})
    return salida[-limite:][::-1]


@app.get("/health")
def health():
    return {"estado": "ok"}


@app.get("/api/estado")
def estado():
    reglas = leer_reglas()
    agentes = [{"client_id": cid, **a} for cid, a in reglas.get("agentes", {}).items()] + AGENTES_SIN_MCP
    mcps = [{"nombre": n, "scope": m["scope"], "usa_internet": bool(m.get("usa_internet"))} for n, m in reglas["mcps"].items()]
    return {"internet": reglas.get("internet", "permitido"), "red_bloqueada": red_bloqueada(),
            "excepciones": reglas.get("excepciones_internet", []), "agentes": agentes, "mcps": mcps,
            "version": reglas.get("version")}


class Internet(BaseModel):
    estado: str  # permitido | bloqueado


@app.post("/api/internet")
def cambiar_internet(p: Internet):
    if p.estado not in ("permitido", "bloqueado"):
        raise HTTPException(400, "estado debe ser permitido o bloqueado")
    reglas = copy.deepcopy(leer_reglas())
    reglas["internet"] = p.estado
    guardar_reglas(reglas)
    bloquear_red(p.estado == "bloqueado")
    return estado()


class Excepcion(BaseModel):
    agente: str  # client_id
    mcp: str
    accion: str  # agregar | quitar
    motivo: str = ""


@app.post("/api/excepciones")
def cambiar_excepcion(p: Excepcion):
    reglas = copy.deepcopy(leer_reglas())
    actuales = [e for e in reglas.get("excepciones_internet", []) if not (e["agente"] == p.agente and e["mcp"] == p.mcp)]
    if p.accion == "agregar":
        actuales.append({"agente": p.agente, "mcp": p.mcp, "motivo": p.motivo,
                         "aprobada": datetime.datetime.now().isoformat(timespec="seconds")})
    reglas["excepciones_internet"] = actuales
    guardar_reglas(reglas)
    return estado()


@app.get("/api/decisiones")
def ver_decisiones():
    return decisiones()


@app.get("/", response_class=HTMLResponse)
def inicio():
    return open(os.path.join(os.path.dirname(__file__), "consola.html"), encoding="utf-8").read()
