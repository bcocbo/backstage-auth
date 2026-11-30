"""MCP clima-smcp (PoC Agent Harness).

Una sola herramienta: el clima actual de Medellín, consultado en Open-Meteo (servicio público, sin clave).
No recibe direcciones ni texto libre: aunque sale a internet, solo puede hacer esa consulta.
Este MCP está marcado en OPA como "usa internet": si la organización bloquea internet, solo lo pueden usar
los agentes con excepción aprobada. No valida tokens: Istio y el gateway de MCPs (OPA) deciden antes.
"""
import logging
import os

import httpx
from mcp.server.fastmcp import FastMCP

logging.basicConfig(level=logging.INFO, format='{"nivel":"%(levelname)s","mcp":"clima-smcp","msg":"%(message)s"}')
log = logging.getLogger(__name__)

URL = ("https://api.open-meteo.com/v1/forecast?latitude=6.2442&longitude=-75.5812"
       "&current=temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m,precipitation"
       "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max&forecast_days=1"
       "&timezone=America%2FBogota")

ESTADOS = {0: "despejado", 1: "mayormente despejado", 2: "parcialmente nublado", 3: "nublado", 45: "niebla",
           48: "niebla", 51: "llovizna ligera", 53: "llovizna", 55: "llovizna fuerte", 61: "lluvia ligera",
           63: "lluvia", 65: "lluvia fuerte", 80: "chubascos ligeros", 81: "chubascos", 82: "chubascos fuertes",
           95: "tormenta", 96: "tormenta con granizo", 99: "tormenta con granizo"}

mcp = FastMCP("clima-smcp", host="0.0.0.0", port=int(os.getenv("PORT", "8080")))


@mcp.tool()
def clima_medellin() -> dict:
    """Devuelve el clima actual de Medellín: temperatura, humedad, viento, estado del cielo y pronóstico del día."""
    d = httpx.get(URL, timeout=10).json()
    a, dia = d["current"], d["daily"]
    log.info("tool=clima_medellin temperatura=%s", a["temperature_2m"])
    return {
        "ciudad": "Medellín",
        "hora_local": a["time"],
        "temperatura_c": a["temperature_2m"],
        "humedad_pct": a["relative_humidity_2m"],
        "viento_kmh": a["wind_speed_10m"],
        "precipitacion_mm": a["precipitation"],
        "estado": ESTADOS.get(a["weather_code"], f"código {a['weather_code']}"),
        "maxima_hoy_c": dia["temperature_2m_max"][0],
        "minima_hoy_c": dia["temperature_2m_min"][0],
        "probabilidad_lluvia_pct": dia["precipitation_probability_max"][0],
        "fuente": "Open-Meteo",
    }


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
