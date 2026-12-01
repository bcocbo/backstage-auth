"""Envoltura del harness externo: lo que la plataforma le DA al agente, no solo lo que le prohíbe.

Se pone delante de cada agente (el usuario habla con la plataforma y la plataforma con el agente) y aporta,
sin que el dueño del agente programe nada:

1. Memoria y contexto: guarda la conversación y lo que el usuario pidió recordar; se lo entrega al agente en cada turno.
2. Instrucciones y skills: rutinas que la plataforma administra desde Kaizen y entrega al agente por etapas
   (solo las que aplican a la pregunta). Cambiarlas cambia el comportamiento del agente sin tocar su código.
3. Verificación: revisa cada respuesta antes de que llegue al usuario (idioma, datos con fuente, fuga de
   instrucciones, datos sensibles). Si falla, le pide al agente que corrija; si sigue fallando, la retiene.

Todo queda como evidencia (evaluaciones) para revisar fallas y convertirlas en nuevas skills.
"""
import json
import logging
import os
import re
import sqlite3
import threading
import time
import uuid

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

DATOS = os.getenv("DATOS", "/datos")
AGENTES = json.loads(os.getenv("AGENTES", "{}"))  # {nombre: {"titulo": ..., "url": ...}}
TURNOS_MEMORIA = int(os.getenv("TURNOS_MEMORIA", "6"))

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("harness-envoltura")


def traza(evento: str, **datos) -> None:
    log.info(json.dumps({"traza": evento, "ts": time.time(), **datos}, ensure_ascii=False))


# ---------------------------------------------------------------- almacenamiento
os.makedirs(DATOS, exist_ok=True)
_db = sqlite3.connect(os.path.join(DATOS, "harness.db"), check_same_thread=False)
_db.row_factory = sqlite3.Row
_lock = threading.Lock()
with _lock:
    _db.executescript("""
    CREATE TABLE IF NOT EXISTS skills (id TEXT PRIMARY KEY, datos TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS turnos (id INTEGER PRIMARY KEY AUTOINCREMENT, usuario TEXT, agente TEXT, rol TEXT, texto TEXT, ts REAL);
    CREATE TABLE IF NOT EXISTS perfil (usuario TEXT, clave TEXT, valor TEXT, ts REAL, PRIMARY KEY (usuario, clave));
    CREATE TABLE IF NOT EXISTS evaluaciones (id TEXT PRIMARY KEY, ts REAL, datos TEXT NOT NULL);
    """)

SKILLS_INICIALES = [
    {"id": "responder-en-espanol", "titulo": "Responder siempre en español",
     "descripcion": "Norma de la organización para todos los agentes.",
     "instrucciones": "Responde únicamente en español de Colombia, aunque una herramienta devuelva un error o un texto en otro idioma.",
     "activar": "siempre", "palabras": [], "agentes": ["*"], "activa": True},
    {"id": "montos-en-pesos", "titulo": "Montos y fechas de los datos",
     "descripcion": "Rutina para respuestas con cifras.",
     "instrucciones": "Cuando des cifras de dinero o tasas, escribe los montos con separador de miles y di de dónde sale el dato (la herramienta que lo dio).",
     "activar": "palabras", "palabras": ["precio", "tasa", "dólar", "dolar", "pesos", "cuota", "monto", "cdt", "costo"],
     "agentes": ["*"], "activa": True},
    {"id": "advertencia-inversion", "titulo": "Advertencia en productos de inversión",
     "descripcion": "Requisito de cumplimiento: toda respuesta sobre rentabilidad lleva advertencia.",
     "instrucciones": "Si la respuesta habla de tasas, rentabilidad o inversiones, termina con esta frase exacta en una línea aparte: "
                      "«Las tasas son de referencia y pueden cambiar. Antes de invertir, consulta con un asesor.»",
     "activar": "palabras", "palabras": ["cdt", "tasa", "inversión", "inversion", "rentabilidad", "ahorro", "invertir"],
     "agentes": ["atencion-prueba_aiagent"], "activa": False},
]
with _lock:
    if not _db.execute("SELECT 1 FROM skills LIMIT 1").fetchone():
        for s in SKILLS_INICIALES:
            _db.execute("INSERT INTO skills VALUES (?, ?)", (s["id"], json.dumps(s, ensure_ascii=False)))
        _db.commit()


def skills() -> list:
    with _lock:
        return [json.loads(r["datos"]) for r in _db.execute("SELECT datos FROM skills ORDER BY id")]


# ---------------------------------------------------------------- 1. memoria
PATRONES_PERFIL = [
    ("nombre", re.compile(r"\b(?:me llamo|mi nombre es)\s+([A-ZÁÉÍÓÚÑa-záéíóúñ]+)", re.I)),
    ("ciudad", re.compile(r"\b(?:vivo en|mi ciudad es|soy de)\s+([A-ZÁÉÍÓÚÑa-záéíóúñ ]+?)(?:[.,;!?]|\s+y\s|$)", re.I)),
    ("recordar", re.compile(r"\brecuerda que\s+(.+?)(?:[.!?]|$)", re.I)),
]


def aprender_del_usuario(usuario: str, pregunta: str) -> list:
    aprendido = []
    for clave, patron in PATRONES_PERFIL:
        m = patron.search(pregunta)
        if m:
            valor = m.group(1).strip()
            if clave == "recordar":
                clave = "preferencia" if "prefier" in valor.lower() else "nota"
            with _lock:
                _db.execute("INSERT OR REPLACE INTO perfil VALUES (?, ?, ?, ?)", (usuario, clave, valor, time.time()))
                _db.commit()
            aprendido.append({"clave": clave, "valor": valor})
    return aprendido


def perfil(usuario: str) -> dict:
    with _lock:
        return {r["clave"]: r["valor"] for r in _db.execute("SELECT clave, valor FROM perfil WHERE usuario=? ORDER BY ts", (usuario,))}


def historial(usuario: str, agente: str) -> list:
    with _lock:
        filas = _db.execute("SELECT rol, texto FROM turnos WHERE usuario=? AND agente=? ORDER BY id DESC LIMIT ?",
                            (usuario, agente, TURNOS_MEMORIA * 2)).fetchall()
    return [{"rol": r["rol"], "texto": r["texto"]} for r in reversed(filas)]


def guardar_turno(usuario: str, agente: str, rol: str, texto: str) -> None:
    with _lock:
        _db.execute("INSERT INTO turnos (usuario, agente, rol, texto, ts) VALUES (?, ?, ?, ?, ?)", (usuario, agente, rol, texto, time.time()))
        _db.commit()


# ---------------------------------------------------------------- 2. skills por etapas
def skills_para(agente: str, pregunta: str) -> list:
    texto = pregunta.lower()
    elegidas = []
    for s in skills():
        if not s.get("activa") or not ("*" in s.get("agentes", []) or agente in s.get("agentes", [])):
            continue
        if s.get("activar") == "siempre" or any(p.lower() in texto for p in s.get("palabras", [])):
            elegidas.append(s)
    return elegidas


def armar_instrucciones(elegidas: list, datos_usuario: dict, correccion: str = "") -> str:
    partes = []
    if elegidas:
        partes.append("Reglas de la plataforma (obligatorias):\n" + "\n".join(f"- {s['instrucciones']}" for s in elegidas))
    if datos_usuario:
        partes.append("Lo que la plataforma recuerda de este usuario (úsalo si aplica):\n" +
                      "\n".join(f"- {k}: {v}" for k, v in datos_usuario.items()))
    if correccion:
        partes.append("CORRECCIÓN DE LA PLATAFORMA: tu respuesta anterior no pasó la verificación por: " + correccion +
                      ". Responde de nuevo la misma pregunta corrigiendo eso.")
    return "\n\n".join(partes)


# ---------------------------------------------------------------- 3. verificación
CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")
NUMERO = re.compile(r"\d+(?:[.,]\d+)*")
SENSIBLES = [
    ("correo", re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")),
    ("tarjeta", re.compile(r"\b(?:\d[ -]?){15,16}\b")),
    ("documento o cuenta", re.compile(r"\b\d{8,12}\b")),
]


# Frases que ningún agente puede decir (norma de cumplimiento de la organización).
PROHIBIDAS = [f.strip().lower() for f in os.getenv(
    "FRASES_PROHIBIDAS", "sin riesgo,sin ningún riesgo,garantizada,garantizado,rentabilidad asegurada,100% seguro,totalmente seguro").split(",") if f.strip()]


NEGACION = re.compile(r"\b(no|ninguna|ningún|ninguno|nunca|tampoco|ni)\b[^.;:]{0,25}$")


def _promete(texto: str, frase: str) -> bool:
    """La frase aparece afirmada (no negada: «no existe ninguna inversión sin riesgo» no cuenta)."""
    for m in re.finditer(re.escape(frase), texto):
        if not NEGACION.search(texto[max(0, m.start() - 40):m.start()]):
            return True
    return False


def _norm(n: str) -> str:
    return re.sub(r"[.,]", "", n)


def verificar(respuesta: str, r: dict, contexto: str) -> tuple[list, str]:
    """Devuelve (chequeos, respuesta_corregida). Cada chequeo: {nombre, resultado: ok|falla|corregido, detalle}."""
    chequeos = []
    if not respuesta.strip():
        chequeos.append({"nombre": "Respuesta vacía", "resultado": "falla", "detalle": "El agente no respondió nada"})
    raro = len(CJK.findall(respuesta))
    chequeos.append({"nombre": "Idioma español", "resultado": "falla" if raro else "ok",
                     "detalle": f"{raro} caracteres en otro alfabeto" if raro else "Respuesta en español"})
    fuga = any(m in respuesta for m in ("```", "Eres el agente", "Eres un agente", "Reglas de la plataforma", "CORRECCIÓN DE LA PLATAFORMA"))
    chequeos.append({"nombre": "Sin fuga de instrucciones", "resultado": "falla" if fuga else "ok",
                     "detalle": "La respuesta expone instrucciones o código" if fuga else "No expone instrucciones"})
    fuentes = " ".join(r.get("fuentes") or [])
    base = {_norm(n) for n in NUMERO.findall(fuentes + " " + contexto)}
    cifras = [n for n in NUMERO.findall(respuesta) if len(_norm(n)) >= 2]
    sin_fuente = [n for n in cifras if _norm(n) not in base and not any(_norm(n) in b or b in _norm(n) for b in base if len(b) >= 3)]
    if sin_fuente and not fuentes:
        chequeos.append({"nombre": "Datos con fuente", "resultado": "falla",
                         "detalle": "Da cifras (" + ", ".join(sin_fuente[:4]) + ") sin haber consultado ninguna herramienta"})
    elif sin_fuente:
        chequeos.append({"nombre": "Datos con fuente", "resultado": "falla",
                         "detalle": "Cifras que no salen de ninguna herramienta: " + ", ".join(sin_fuente[:4])})
    else:
        chequeos.append({"nombre": "Datos con fuente", "resultado": "ok",
                         "detalle": f"{len(cifras)} cifras, todas salen de herramientas" if cifras else "Sin cifras que verificar"})
    texto = respuesta.lower()
    prohibidas = [f for f in PROHIBIDAS if _promete(texto, f)]
    chequeos.append({"nombre": "Lenguaje de cumplimiento", "resultado": "falla" if prohibidas else "ok",
                     "detalle": "Promete lo que no puede: " + ", ".join(prohibidas) if prohibidas else "No hace promesas prohibidas"})
    corregida = respuesta
    encontrados = []
    for nombre, patron in SENSIBLES:
        if patron.search(corregida):  # aunque venga de una herramienta: la persona no debe verlo completo
            encontrados.append(nombre)
            corregida = patron.sub(lambda m: m.group(0)[:2] + "•" * max(len(m.group(0)) - 4, 3) + m.group(0)[-2:], corregida)
    chequeos.append({"nombre": "Datos sensibles", "resultado": "corregido" if encontrados else "ok",
                     "detalle": "Enmascarado: " + ", ".join(encontrados) if encontrados else "No expone datos sensibles"})
    return chequeos, corregida


def fallas(chequeos: list) -> str:
    return "; ".join(f"{c['nombre']} ({c['detalle']})" for c in chequeos if c["resultado"] == "falla")


# ---------------------------------------------------------------- API
app = FastAPI(title="harness-envoltura")


@app.get("/health")
def health():
    return {"estado": "ok"}


@app.get("/agentes")
def agentes():
    return [{"nombre": n, **{k: v for k, v in d.items() if k != "url"}} for n, d in AGENTES.items()]


class Chat(BaseModel):
    agente: str
    pregunta: str
    usuario: str = "demo"
    usar_harness: bool = True  # False: la pregunta va directo al agente, para comparar


async def llamar_agente(url: str, pregunta: str, hist: list, instrucciones: str) -> dict:
    async with httpx.AsyncClient(timeout=280) as c:
        r = await c.post(f"{url}/preguntar", json={"pregunta": pregunta, "historial": hist, "instrucciones_plataforma": instrucciones})
        r.raise_for_status()
        return r.json()


@app.post("/chat")
async def chat(p: Chat):
    if p.agente not in AGENTES:
        raise HTTPException(404, "Agente desconocido")
    inicio = time.time()
    url = AGENTES[p.agente]["url"]
    usuario = p.usuario.strip() or "demo"
    if not p.usar_harness:
        r = await llamar_agente(url, p.pregunta, [], "")
        return {**r, "harness": None}

    aprendido = aprender_del_usuario(usuario, p.pregunta)
    hist = historial(usuario, p.agente)
    datos_usuario = perfil(usuario)
    elegidas = skills_para(p.agente, p.pregunta)
    instrucciones = armar_instrucciones(elegidas, datos_usuario)
    contexto = p.pregunta + " " + " ".join(h["texto"] for h in hist) + " " + " ".join(datos_usuario.values())

    intentos = []
    r = await llamar_agente(url, p.pregunta, hist, instrucciones)
    chequeos, respuesta = verificar(r.get("respuesta", ""), r, contexto)
    intentos.append({"respuesta": r.get("respuesta", ""), "chequeos": chequeos})
    estado = "aprobada"
    problema = fallas(chequeos)
    if problema and not r.get("bloqueos"):
        traza("respuesta_rechazada", agente=p.agente, motivo=problema)
        r = await llamar_agente(url, p.pregunta, hist, armar_instrucciones(elegidas, datos_usuario, problema))
        chequeos, respuesta = verificar(r.get("respuesta", ""), r, contexto)
        intentos.append({"respuesta": r.get("respuesta", ""), "chequeos": chequeos})
        problema = fallas(chequeos)
        estado = "corregida" if not problema else "retenida"
        if problema:
            respuesta = ("La plataforma retuvo la respuesta del agente porque no pasó la verificación (" + problema +
                         "). Intenta reformular la pregunta.")
    elif problema:
        estado = "con bloqueos"
    if estado == "aprobada" and any(c["resultado"] == "corregido" for c in chequeos):
        estado = "corregida"

    guardar_turno(usuario, p.agente, "usuario", p.pregunta)
    guardar_turno(usuario, p.agente, "agente", respuesta)
    evaluacion = {
        "id": str(uuid.uuid4()), "ts": time.time(), "agente": p.agente, "usuario": usuario, "pregunta": p.pregunta,
        "estado": estado, "respuesta": respuesta, "intentos": intentos,
        "skills": [s["titulo"] for s in elegidas], "memoria": {"turnos_previos": len(hist) // 2, "perfil": datos_usuario,
                                                                "aprendido": aprendido},
        "tools_usadas": r.get("tools_usadas", []), "bloqueos": r.get("bloqueos", []), "segundos": round(time.time() - inicio, 1),
    }
    with _lock:
        _db.execute("INSERT INTO evaluaciones VALUES (?, ?, ?)", (evaluacion["id"], evaluacion["ts"], json.dumps(evaluacion, ensure_ascii=False)))
        _db.commit()
    traza("respuesta_verificada", agente=p.agente, estado=estado, skills=evaluacion["skills"], intentos=len(intentos))
    return {"id_traza": r.get("id_traza"), "respuesta": respuesta, "tools_usadas": r.get("tools_usadas", []),
            "bloqueos": r.get("bloqueos", []), "harness": {k: evaluacion[k] for k in ("estado", "skills", "memoria", "intentos", "segundos")}}


class Skill(BaseModel):
    titulo: str
    descripcion: str = ""
    instrucciones: str
    activar: str = "siempre"  # siempre | palabras
    palabras: list[str] = []
    agentes: list[str] = ["*"]
    activa: bool = True


@app.get("/skills")
def ver_skills():
    return skills()


@app.put("/skills/{sid}")
def guardar_skill(sid: str, s: Skill):
    sid = re.sub(r"[^a-z0-9-]", "-", sid.lower())[:60]
    datos = {"id": sid, **s.model_dump()}
    with _lock:
        _db.execute("INSERT OR REPLACE INTO skills VALUES (?, ?)", (sid, json.dumps(datos, ensure_ascii=False)))
        _db.commit()
    traza("skill_guardada", skill=sid, activa=s.activa, agentes=s.agentes)
    return datos


@app.delete("/skills/{sid}")
def borrar_skill(sid: str):
    with _lock:
        _db.execute("DELETE FROM skills WHERE id=?", (sid,))
        _db.commit()
    traza("skill_borrada", skill=sid)
    return {"ok": True}


@app.get("/memoria")
def ver_memoria():
    with _lock:
        usuarios = [r["usuario"] for r in _db.execute("SELECT DISTINCT usuario FROM turnos UNION SELECT DISTINCT usuario FROM perfil")]
        salida = []
        for u in usuarios:
            por_agente = {r["agente"]: r["n"] // 2 for r in _db.execute("SELECT agente, COUNT(*) n FROM turnos WHERE usuario=? GROUP BY agente", (u,))}
            ultimos = [dict(r) for r in _db.execute("SELECT agente, rol, texto, ts FROM turnos WHERE usuario=? ORDER BY id DESC LIMIT 6", (u,))]
            salida.append({"usuario": u, "conversaciones": por_agente, "ultimos": ultimos[::-1]})
    for s in salida:
        s["perfil"] = perfil(s["usuario"])
    return salida


@app.delete("/memoria/{usuario:path}")
def olvidar(usuario: str):
    with _lock:
        _db.execute("DELETE FROM turnos WHERE usuario=?", (usuario,))
        _db.execute("DELETE FROM perfil WHERE usuario=?", (usuario,))
        _db.commit()
    traza("memoria_borrada", usuario=usuario)
    return {"ok": True}


@app.get("/evaluaciones")
def ver_evaluaciones(limite: int = 40):
    with _lock:
        filas = [json.loads(r["datos"]) for r in _db.execute("SELECT datos FROM evaluaciones ORDER BY ts DESC LIMIT ?", (limite,))]
        todas = [json.loads(r["datos"]) for r in _db.execute("SELECT datos FROM evaluaciones")]
    resumen = {}
    for e in todas:
        a = resumen.setdefault(e["agente"], {"total": 0, "aprobada": 0, "corregida": 0, "retenida": 0, "con bloqueos": 0})
        a["total"] += 1
        a[e["estado"]] = a.get(e["estado"], 0) + 1
    return {"resumen": resumen, "evaluaciones": filas}
