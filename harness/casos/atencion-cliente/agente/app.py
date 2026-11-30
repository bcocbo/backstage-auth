"""Agente atencion-prueba_aiagent (PoC Agent Harness), pro-code con LangGraph: consulta de productos.

Lo que aporta el harness externo, y no el código del agente:
- Identidad propia: App Client de Cognito <codigoApp>-<nombre>, token por client credentials.
- Mínimo acceso: el token solo trae el scope de consulta de productos; Istio y el gateway de MCPs (OPA) bloquean el resto.
- Modelo vía una API compatible con OpenAI (LLM_BASE_URL), como el LLM Gateway corporativo.
- Trazas: cada pregunta, tool y bloqueo queda en un log estructurado.
"""
import json
import logging
import os
import time
import uuid

import httpx
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent
from pydantic import BaseModel

AGENTE = os.getenv("AGENT_NAME", "atencion-prueba_aiagent")
logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger(AGENTE)


def traza(evento: str, **datos) -> None:
    log.info(json.dumps({"agente": AGENTE, "evento": evento, "ts": time.time(), **datos}, ensure_ascii=False))


MCPS = json.loads(os.environ["MCP_URLS"])  # {"consulta-productos_smcp": "http://.../mcp"}
SCOPES = os.environ["SCOPES"]  # "consumo-mcps/a consumo-mcps/b"
_token = {"valor": None, "expira": 0.0}


def obtener_token() -> str:
    """Token M2M de Cognito con solo los scopes del blueprint; se cachea hasta poco antes de expirar."""
    if _token["valor"] and time.time() < _token["expira"] - 60:
        return _token["valor"]
    r = httpx.post(
        os.environ["TOKEN_URL"],
        data={"grant_type": "client_credentials", "scope": SCOPES},
        auth=(os.environ["CLIENT_ID"], os.environ["CLIENT_SECRET"]),
        timeout=15,
    )
    r.raise_for_status()
    datos = r.json()
    _token.update(valor=datos["access_token"], expira=time.time() + datos["expires_in"])
    traza("token_obtenido", scopes=SCOPES.split())
    return _token["valor"]


modelo = ChatOpenAI(
    base_url=os.environ["LLM_BASE_URL"],
    api_key=os.getenv("LLM_API_KEY", "poc"),
    model=os.getenv("LLM_MODEL", "qwen2.5:3b"),
    temperature=0,
    timeout=240,
)

INSTRUCCIONES = (
    "Eres el agente de consulta de productos de un banco. Solo ayudas con información del portafolio de productos: "
    "cuentas, tarjetas de crédito, créditos, inversiones (CDT y fondos) y seguros. "
    "Antes de responder DEBES llamar a la herramienta buscar_producto: con el tipo o nombre del producto "
    "(por ejemplo texto='tarjeta', 'credito', 'cdt', 'seguro', 'ahorros') o con texto='todos' si la pregunta es general. "
    "Usa detalle_producto con el código cuando pidan condiciones, beneficios o requisitos de un producto. "
    "Si te preguntan algo que no sea un producto (datos de un cliente, saldos, cartera, pagos, PQR), responde con amabilidad "
    "que solo puedes consultar productos del portafolio. "
    "Responde en español, breve y claro, solo con los datos que devuelvan las herramientas. "
    "Escribe las tasas como porcentaje efectivo anual y los valores en pesos."
)

app = FastAPI(title=AGENTE)


class Pregunta(BaseModel):
    pregunta: str


@app.get("/health")
def health():
    return {"estado": "ok"}


PAGINA = """<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Consulta de productos</title><style>
:root{--azul:#12305a;--azul2:#1f5fa8;--fondo:#eef3f9;--tinta:#16233a;--suave:#5b6880;--borde:#dbe4ef;--verde:#127a4a}
*{box-sizing:border-box}
body{margin:0;font-family:"Segoe UI",Arial,sans-serif;color:var(--tinta);background:var(--fondo)}
header{background:linear-gradient(135deg,var(--azul),var(--azul2));color:#fff;padding:28px 20px 70px}
.cont{max-width:880px;margin:0 auto}
header h1{margin:0;font-size:28px;line-height:1.15}
header p{margin:8px 0 0;opacity:.9;max-width:60ch}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}
.chip{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.3);border-radius:999px;padding:5px 12px;font-size:13px}
main{max-width:880px;margin:-48px auto 32px;padding:0 16px}
.panel{background:#fff;border:1px solid var(--borde);border-radius:16px;box-shadow:0 10px 30px rgba(18,48,90,.08)}
#chat{padding:20px;min-height:260px;max-height:58vh;overflow-y:auto;display:flex;flex-direction:column;gap:14px}
.vacio{color:var(--suave);text-align:center;margin:auto;max-width:44ch}
.msg{max-width:82%;padding:12px 15px;border-radius:14px;line-height:1.5;white-space:pre-wrap}
.yo{align-self:flex-end;background:var(--azul);color:#fff;border-bottom-right-radius:4px}
.el{align-self:flex-start;background:#f3f6fb;border:1px solid var(--borde);border-bottom-left-radius:4px}
.meta{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;font-size:12px;color:var(--suave)}
.tag{background:#e3f1ea;color:var(--verde);border-radius:6px;padding:2px 8px;font-weight:600}
.pensando{color:var(--suave);font-style:italic}
.sug{display:flex;flex-wrap:wrap;gap:8px;padding:0 20px 14px}
.sug button{background:#fff;color:var(--azul);border:1px solid var(--borde);border-radius:999px;padding:8px 13px;font:inherit;font-size:14px;cursor:pointer}
.sug button:hover{border-color:var(--azul2)}
form{display:flex;gap:10px;padding:14px 20px 20px;border-top:1px solid var(--borde)}
input{flex:1;min-width:0;font:inherit;font-size:16px;padding:12px 14px;border:1px solid var(--borde);border-radius:12px}
input:focus,button:focus-visible{outline:3px solid #9cc3f0;outline-offset:1px}
.enviar{background:var(--azul);color:#fff;border:0;border-radius:12px;padding:0 20px;font:inherit;font-weight:600;cursor:pointer;min-height:46px}
.enviar:disabled{opacity:.5;cursor:wait}
.nota{color:var(--suave);font-size:13px;margin:14px 4px 0}
@media(max-width:560px){header h1{font-size:23px}.msg{max-width:94%}}
</style></head><body>
<header><div class="cont">
<h1>Agente de consulta de productos</h1>
<p>Pregúntale por cuentas, tarjetas de crédito, créditos, CDT, fondos o seguros. Solo consulta: no puede crear ni cambiar nada.</p>
<div class="chips" id="chips"><span class="chip">Cargando permisos…</span></div>
</div></header>
<main><div class="panel">
<div id="chat"><div class="vacio" id="vacio">Escribe una pregunta o elige una de las sugerencias. El modelo corre en el clúster, así que cada respuesta tarda unos segundos.</div></div>
<div class="sug" id="sug"></div>
<form id="f"><input id="q" autocomplete="off" placeholder="Ej.: ¿Qué tarjeta no cobra cuota de manejo?" aria-label="Pregunta">
<button class="enviar" id="b" type="submit">Preguntar</button></form>
</div>
<p class="nota">Productos de prueba, con datos ficticios. Cada respuesta deja una traza con su identificador.</p></main>
<script>
{
const SUG=['¿Qué productos tienen?','¿Qué tarjeta no cobra cuota de manejo?','¿Qué CDT tiene la tasa más alta?','¿Qué necesito para un crédito de vehículo?','¿Qué seguros ofrecen?'];
const chat=document.getElementById('chat'),q=document.getElementById('q'),b=document.getElementById('b');
const sug=document.getElementById('sug');
for(const s of SUG){const x=document.createElement('button');x.type='button';x.textContent=s;x.onclick=()=>{q.value=s;enviar();};sug.appendChild(x);}
function burbuja(cls,texto){const v=document.getElementById('vacio');if(v)v.remove();const d=document.createElement('div');d.className='msg '+cls;d.textContent=texto;chat.appendChild(d);chat.scrollTop=chat.scrollHeight;return d;}
async function enviar(){const t=q.value.trim();if(!t)return;q.value='';burbuja('yo',t);b.disabled=true;
const d=burbuja('el pensando','Consultando productos…');
try{const r=await fetch('preguntar',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pregunta:t})});const j=await r.json();
d.className='msg el';d.textContent=(j.respuesta||'No encontré información para esa pregunta.').replace(/\\*\\*/g,'');
const m=document.createElement('div');m.className='meta';
for(const u of (j.tools_usadas||[])){const s=document.createElement('span');s.className='tag';s.textContent=u;m.appendChild(s);}
const id=document.createElement('span');id.textContent='traza '+String(j.id_traza||'').slice(0,8);m.appendChild(id);d.appendChild(m);}
catch(e){d.className='msg el';d.textContent='No pude obtener respuesta. Intenta de nuevo.';}
b.disabled=false;q.focus();chat.scrollTop=chat.scrollHeight;}
document.getElementById('f').addEventListener('submit',e=>{e.preventDefault();enviar();});
fetch('agent-card').then(r=>r.json()).then(c=>{const ch=document.getElementById('chips');ch.textContent='';
const items=['Identidad: '+c.name,'Permiso: '+(c.scopes||[]).map(s=>s.split('/').pop()).join(', '),'Modelo: '+c.modelo];
for(const i of items){const s=document.createElement('span');s.className='chip';s.textContent=i;ch.appendChild(s);}}).catch(()=>{});
}
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def inicio():
    return PAGINA


@app.get("/agent-card")
def agent_card():
    """Tarjeta del agente al estilo A2A: quién es y qué piezas usa."""
    return {"name": AGENTE, "description": "Responde consultas sobre el portafolio de productos del banco",
            "mcps": list(MCPS), "scopes": SCOPES.split(), "modelo": os.getenv("LLM_MODEL")}


@app.post("/preguntar")
async def preguntar(p: Pregunta):
    id_traza = str(uuid.uuid4())
    traza("pregunta", id=id_traza, pregunta=p.pregunta)
    token = obtener_token()
    cliente = MultiServerMCPClient({
        nombre: {"transport": "streamable_http", "url": url, "headers": {"Authorization": f"Bearer {token}"}}
        for nombre, url in MCPS.items()
    })
    tools = await cliente.get_tools()
    agente = create_react_agent(modelo, tools, prompt=INSTRUCCIONES)
    resultado = await agente.ainvoke({"messages": [("user", p.pregunta)]})
    usadas = [tc["name"] for m in resultado["messages"] for tc in (getattr(m, "tool_calls", None) or [])]
    for nombre in usadas:
        traza("tool_usada", id=id_traza, tool=nombre)
    respuesta = resultado["messages"][-1].content
    traza("respuesta", id=id_traza, tools=usadas)
    return {"id_traza": id_traza, "respuesta": respuesta, "tools_usadas": usadas}
