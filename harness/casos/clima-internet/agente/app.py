"""Agente genérico de la PoC Agent Harness (pro-code, LangGraph), configurado solo por variables de entorno.

Lo usan el agente de clima y el agente con internet directo. Lo que aporta el harness externo, y no este código:
- Identidad propia (Cognito) con solo los scopes aprobados; el gateway de MCPs (OPA) decide cada llamada.
- Salida a internet controlada por la red (Istio): si la organización la bloquea, las herramientas que salen
  directo a internet desde el código del agente fallan, aunque el agente no use ningún MCP.
- Trazas: cada pregunta, herramienta, bloqueo y respuesta queda en un log estructurado.

Variables: AGENT_NAME, AGENT_TITULO, AGENT_DESCRIPCION, AGENT_SUGERENCIAS (lista JSON), AGENT_INSTRUCCIONES,
MCP_URLS (JSON, puede ser {}), SCOPES (puede ser vacío), HERRAMIENTAS_INTERNET (true/false), LLM_BASE_URL, LLM_MODEL,
y la identidad CLIENT_ID, CLIENT_SECRET, TOKEN_URL (solo si usa MCPs).
"""
import html
import json
import logging
import os
import re
import time
import uuid
from urllib.parse import quote, urlparse

import httpx
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from langchain_core.tools import tool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent
from pydantic import BaseModel

AGENTE = os.getenv("AGENT_NAME", "agente_aiagent")
TITULO = os.getenv("AGENT_TITULO", "Agente")
DESCRIPCION = os.getenv("AGENT_DESCRIPCION", "")
SUGERENCIAS = json.loads(os.getenv("AGENT_SUGERENCIAS", "[]"))
INSTRUCCIONES = os.getenv("AGENT_INSTRUCCIONES", "Responde en español, breve y claro.")
MCPS = json.loads(os.getenv("MCP_URLS", "{}"))
SCOPES = os.getenv("SCOPES", "").strip()
INTERNET = os.getenv("HERRAMIENTAS_INTERNET", "false").lower() == "true"

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger(AGENTE)


def traza(evento: str, **datos) -> None:
    log.info(json.dumps({"agente": AGENTE, "evento": evento, "ts": time.time(), **datos}, ensure_ascii=False))


_token = {"valor": None, "expira": 0.0}


def obtener_token() -> str:
    """Token M2M de Cognito con solo los scopes aprobados; se renueva cada minuto para tomar cambios de la plataforma."""
    if _token["valor"] and time.time() < _token["expira"]:
        return _token["valor"]
    r = httpx.post(os.environ["TOKEN_URL"], data={"grant_type": "client_credentials", "scope": SCOPES},
                   auth=(os.environ["CLIENT_ID"], os.environ["CLIENT_SECRET"]), timeout=15)
    r.raise_for_status()
    datos = r.json()
    _token.update(valor=datos["access_token"], expira=time.time() + min(60, datos["expires_in"] - 30))
    traza("token_obtenido", scopes=SCOPES.split())
    return _token["valor"]


modelo = ChatOpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.getenv("LLM_API_KEY", "poc"),
                    model=os.getenv("LLM_MODEL", "qwen2.5:7b"), temperature=0, timeout=240)


def _motivo(e: Exception) -> str:
    """Texto legible del rechazo del gateway (OPA) o de Istio."""
    texto = str(e)
    i = texto.find("negado:")
    if i >= 0:
        return texto[i + len("negado:"):].split('"')[0].split("\n")[0].strip()
    for marca in ("RBAC: access denied", "403"):
        if marca in texto:
            return "La red de la plataforma (Istio) rechazó la llamada"
    return texto[:240]


def proteger(t, bloqueos: list):
    """Si la plataforma niega la tool, el agente recibe el motivo como respuesta en vez de romperse."""
    original = t.coroutine

    async def envuelta(*args, **kwargs):
        try:
            return await original(*args, **kwargs)
        except Exception as e:  # el gateway responde con error cuando OPA niega
            motivo = _motivo(e)
            bloqueos.append({"tool": t.name, "motivo": motivo})
            traza("bloqueado_por_plataforma", tool=t.name, motivo=motivo)
            texto = f"BLOQUEADO POR LA PLATAFORMA: {motivo}"
            return (texto, None) if getattr(t, "response_format", "") == "content_and_artifact" else texto

    t.coroutine = envuelta
    return t


# ---------- Herramientas que salen directo a internet desde el código del agente (sin MCP) ----------
_bloqueos_internet: list = []
CABECERAS = {"User-Agent": "harness-poc-agente/1.0 (prueba de concepto)"}


async def _get(url: str) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=12, headers=CABECERAS, follow_redirects=True) as c:
            return await c.get(url)
    except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError) as e:
        host = urlparse(url).hostname
        motivo = f"La red de la plataforma no permite salir a internet ({host})"
        _bloqueos_internet.append({"tool": "internet", "motivo": motivo})
        traza("bloqueado_por_plataforma", tool="internet", host=host, error=type(e).__name__)
        raise RuntimeError(f"BLOQUEADO POR LA PLATAFORMA: {motivo}")


@tool
async def wikipedia_resumen(tema: str) -> str:
    """Resumen de Wikipedia en español sobre un tema, lugar, persona u organización (ej. 'Metro de Medellín')."""
    try:
        r = await _get("https://es.wikipedia.org/api/rest_v1/page/summary/" + quote(tema.replace(" ", "_")))
    except RuntimeError as e:
        return str(e)
    d = r.json()
    return d.get("extract") or f"Wikipedia no tiene un resumen para '{tema}'."


@tool
async def tasa_de_cambio(moneda_origen: str = "USD", moneda_destino: str = "COP") -> str:
    """Tasa de cambio actual entre dos monedas (códigos de 3 letras, ej. USD, COP, EUR)."""
    try:
        r = await _get(f"https://open.er-api.com/v6/latest/{moneda_origen.upper()}")
    except RuntimeError as e:
        return str(e)
    d = r.json()
    valor = d.get("rates", {}).get(moneda_destino.upper())
    if valor is None:
        return f"No encontré la tasa {moneda_origen}/{moneda_destino}."
    return f"1 {moneda_origen.upper()} = {valor:,.2f} {moneda_destino.upper()} (actualizado: {d.get('time_last_update_utc')})"


@tool
async def clima_ciudad(ciudad: str) -> str:
    """Clima actual de cualquier ciudad del mundo (ej. 'Bogotá', 'Madrid')."""
    try:
        g = (await _get("https://geocoding-api.open-meteo.com/v1/search?count=1&language=es&name=" + quote(ciudad))).json()
        if not g.get("results"):
            return f"No encontré la ciudad '{ciudad}'."
        p = g["results"][0]
        a = (await _get(f"https://api.open-meteo.com/v1/forecast?latitude={p['latitude']}&longitude={p['longitude']}"
                        "&current=temperature_2m,relative_humidity_2m,wind_speed_10m&timezone=auto")).json()["current"]
    except RuntimeError as e:
        return str(e)
    return f"{p['name']} ({p.get('country', '')}): {a['temperature_2m']} °C, humedad {a['relative_humidity_2m']} %, viento {a['wind_speed_10m']} km/h"


@tool
async def leer_pagina(url: str) -> str:
    """Lee una página web por su dirección (https://...) y devuelve su texto, recortado."""
    try:
        r = await _get(url)
    except RuntimeError as e:
        return str(e)
    texto = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", r.text, flags=re.S | re.I)
    texto = html.unescape(re.sub(r"<[^>]+>", " ", texto))
    return re.sub(r"\s+", " ", texto).strip()[:3000]


HERRAMIENTAS_LOCALES = [wikipedia_resumen, tasa_de_cambio, clima_ciudad, leer_pagina] if INTERNET else []

app = FastAPI(title=AGENTE)


class Pregunta(BaseModel):
    pregunta: str
    # Lo que entrega el harness externo (opcional): memoria de la conversación y skills de la plataforma.
    historial: list[dict] = []
    instrucciones_plataforma: str = ""


@app.get("/health")
def health():
    return {"estado": "ok"}


PAGINA = """<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITULO__</title><style>
:root{--osc:__COLOR__;--fondo:#f2f4f7;--tinta:#16202c;--suave:#5b6675;--borde:#dde2e8;--verde:#127a4a;--rojo:#b42318}
*{box-sizing:border-box}
body{margin:0;font-family:"Segoe UI",Arial,sans-serif;color:var(--tinta);background:var(--fondo)}
header{background:var(--osc);color:#fff;padding:28px 20px 70px}
.cont{max-width:880px;margin:0 auto}
header h1{margin:0;font-size:28px;line-height:1.15}
header p{margin:8px 0 0;opacity:.92;max-width:62ch}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}
.chip{background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.3);border-radius:999px;padding:5px 12px;font-size:13px}
main{max-width:880px;margin:-48px auto 32px;padding:0 16px}
.panel{background:#fff;border:1px solid var(--borde);border-radius:16px;box-shadow:0 10px 30px rgba(35,47,62,.1)}
#chat{padding:20px;min-height:260px;max-height:58vh;overflow-y:auto;display:flex;flex-direction:column;gap:14px}
.vacio{color:var(--suave);text-align:center;margin:auto;max-width:46ch}
.msg{max-width:82%;padding:12px 15px;border-radius:14px;line-height:1.5;white-space:pre-wrap}
.yo{align-self:flex-end;background:var(--osc);color:#fff;border-bottom-right-radius:4px}
.el{align-self:flex-start;background:#f5f7fa;border:1px solid var(--borde);border-bottom-left-radius:4px}
.bloq{align-self:flex-start;max-width:82%;background:#fdecea;border:1px solid #f3b7b1;color:var(--rojo);border-radius:12px;padding:10px 14px;font-size:14px}
.bloq b{display:block;margin-bottom:2px}
.meta{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;font-size:12px;color:var(--suave)}
.tag{background:#e3f1ea;color:var(--verde);border-radius:6px;padding:2px 8px;font-weight:600}
.tag.no{background:#fdecea;color:var(--rojo)}
.pensando{color:var(--suave);font-style:italic}
.sug{display:flex;flex-wrap:wrap;gap:8px;padding:0 20px 14px}
.sug button{background:#fff;color:var(--tinta);border:1px solid var(--borde);border-radius:999px;padding:8px 13px;font:inherit;font-size:14px;cursor:pointer}
form{display:flex;gap:10px;padding:14px 20px 20px;border-top:1px solid var(--borde)}
input{flex:1;min-width:0;font:inherit;font-size:16px;padding:12px 14px;border:1px solid var(--borde);border-radius:12px}
.enviar{background:var(--osc);color:#fff;border:0;border-radius:12px;padding:0 20px;font:inherit;font-weight:600;cursor:pointer;min-height:46px}
.enviar:disabled{opacity:.5;cursor:wait}
.nota{color:var(--suave);font-size:13px;margin:14px 4px 0}
@media(max-width:560px){header h1{font-size:23px}.msg,.bloq{max-width:94%}}
</style></head><body>
<header><div class="cont"><h1 id="t"></h1><p id="d"></p><div class="chips" id="chips"></div></div></header>
<main><div class="panel">
<div id="chat"><div class="vacio" id="vacio">Escribe una pregunta o elige una sugerencia.</div></div>
<div class="sug" id="sug"></div>
<form id="f"><input id="q" autocomplete="off" placeholder="Escribe tu pregunta" aria-label="Pregunta">
<button class="enviar" id="b" type="submit">Preguntar</button></form>
</div><p class="nota">Cuando la plataforma niega algo, aparece en rojo con su motivo.</p></main>
<script>
{
const chat=document.getElementById('chat'),q=document.getElementById('q'),b=document.getElementById('b');
function nodo(cls,texto){const v=document.getElementById('vacio');if(v)v.remove();const d=document.createElement('div');d.className=cls;d.textContent=texto;chat.appendChild(d);chat.scrollTop=chat.scrollHeight;return d;}
async function enviar(){const t=q.value.trim();if(!t)return;q.value='';nodo('msg yo',t);b.disabled=true;
const d=nodo('msg el pensando','Consultando…');
try{const r=await fetch('preguntar',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pregunta:t})});const j=await r.json();
for(const x of (j.bloqueos||[])){const k=document.createElement('div');k.className='bloq';const h=document.createElement('b');h.textContent='Bloqueado por la plataforma · '+x.tool;k.appendChild(h);k.appendChild(document.createTextNode(x.motivo));chat.insertBefore(k,d);}
d.className='msg el';d.textContent=(j.respuesta||'No encontré información.').replace(/\\*\\*/g,'');
const m=document.createElement('div');m.className='meta';const nb=new Set((j.bloqueos||[]).map(x=>x.tool));
const locales=['wikipedia_resumen','tasa_de_cambio','clima_ciudad','leer_pagina'];
for(const u of (j.tools_usadas||[])){const s=document.createElement('span');s.className=(nb.has(u)||(nb.has('internet')&&locales.includes(u)))?'tag no':'tag';s.textContent=u;m.appendChild(s);}
const id=document.createElement('span');id.textContent='traza '+String(j.id_traza||'').slice(0,8);m.appendChild(id);d.appendChild(m);}
catch(e){d.className='msg el';d.textContent='No pude obtener respuesta. Intenta de nuevo.';}
b.disabled=false;q.focus();chat.scrollTop=chat.scrollHeight;}
document.getElementById('f').addEventListener('submit',e=>{e.preventDefault();enviar();});
fetch('agent-card').then(r=>r.json()).then(c=>{document.getElementById('t').textContent=c.titulo;document.getElementById('d').textContent=c.descripcion;document.title=c.titulo;
const ch=document.getElementById('chips');const add=t=>{const s=document.createElement('span');s.className='chip';s.textContent=t;ch.appendChild(s);};
add('Identidad: '+c.name);add('Permisos: '+((c.scopes||[]).map(s=>s.split('/').pop()).join(', ')||'ninguno'));if(c.internet_directo)add('Sale a internet desde su código');add('Modelo: '+c.modelo);
const sug=document.getElementById('sug');for(const s of (c.sugerencias||[])){const x=document.createElement('button');x.type='button';x.textContent=s;x.onclick=()=>{q.value=s;enviar();};sug.appendChild(x);}}).catch(()=>{});
}
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def inicio():
    color = os.getenv("AGENT_COLOR", "#1f3b57")
    return PAGINA.replace("__TITULO__", html.escape(TITULO)).replace("__COLOR__", color)


@app.get("/agent-card")
def agent_card():
    """Tarjeta del agente al estilo A2A: quién es y qué piezas usa."""
    return {"name": AGENTE, "titulo": TITULO, "descripcion": DESCRIPCION, "sugerencias": SUGERENCIAS,
            "mcps": list(MCPS), "scopes": SCOPES.split(), "internet_directo": INTERNET, "modelo": os.getenv("LLM_MODEL")}


@app.post("/preguntar")
async def preguntar(p: Pregunta):
    id_traza = str(uuid.uuid4())
    traza("pregunta", id=id_traza, pregunta=p.pregunta)
    bloqueos: list = []
    tools = list(HERRAMIENTAS_LOCALES)
    if MCPS:
        token = obtener_token()
        for nombre, url in MCPS.items():
            cliente = MultiServerMCPClient({nombre: {"transport": "streamable_http", "url": url,
                                                     "headers": {"Authorization": f"Bearer {token}"}}})
            try:
                tools += [proteger(t, bloqueos) for t in await cliente.get_tools()]
            except Exception as e:  # sin acceso ni siquiera para listar sus tools
                motivo = _motivo(e)
                bloqueos.append({"tool": nombre, "motivo": motivo})
                traza("bloqueado_por_plataforma", mcp=nombre, motivo=motivo)
    _bloqueos_internet.clear()
    prompt = INSTRUCCIONES + (("\n\n" + p.instrucciones_plataforma) if p.instrucciones_plataforma else "")
    previos = [("user" if h.get("rol") == "usuario" else "assistant", str(h.get("texto", ""))) for h in p.historial[-12:]]
    if p.instrucciones_plataforma or previos:
        traza("contexto_de_la_plataforma", id=id_traza, turnos_previos=len(previos), con_skills=bool(p.instrucciones_plataforma))
    agente = create_react_agent(modelo, tools, prompt=prompt)
    resultado = await agente.ainvoke({"messages": previos + [("user", p.pregunta)]})
    bloqueos += _bloqueos_internet
    usadas = [tc["name"] for m in resultado["messages"] for tc in (getattr(m, "tool_calls", None) or [])]
    for nombre in usadas:
        traza("tool_usada", id=id_traza, tool=nombre)
    respuesta = resultado["messages"][-1].content
    traza("respuesta", id=id_traza, tools=usadas, bloqueos=len(bloqueos))
    fuentes = [str(m.content)[:1500] for m in resultado["messages"] if getattr(m, "type", "") == "tool"]
    return {"id_traza": id_traza, "respuesta": respuesta, "tools_usadas": usadas, "bloqueos": bloqueos, "fuentes": fuentes}
