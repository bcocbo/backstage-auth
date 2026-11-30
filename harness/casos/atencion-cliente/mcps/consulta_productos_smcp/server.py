"""MCP consulta-productos_smcp (PoC Agent Harness).

Tools de solo lectura sobre un portafolio de productos ficticio. No valida tokens: en la arquitectura
del harness eso lo hacen Istio y el gateway de MCPs (OPA) antes de que la petición llegue al contenedor.
"""
import logging
import os
import unicodedata

from mcp.server.fastmcp import FastMCP

logging.basicConfig(level=logging.INFO, format='{"nivel":"%(levelname)s","mcp":"consulta-productos_smcp","msg":"%(message)s"}')
log = logging.getLogger(__name__)

# Portafolio ficticio de la PoC. Valores en pesos colombianos; tasas efectivas anuales (EA).
PRODUCTOS = {
    "CA-001": {"nombre": "Cuenta de ahorros digital", "tipo": "cuenta", "cuota_manejo": 0, "tasa_ea": 1.5,
               "descripcion": "Cuenta 100 % digital, se abre desde la app sin ir a una sucursal.",
               "beneficios": ["Sin cuota de manejo", "Transferencias gratis a otros bancos", "Tarjeta débito virtual"],
               "requisitos": ["Cédula", "Ser mayor de edad"]},
    "CA-002": {"nombre": "Cuenta de ahorros tradicional", "tipo": "cuenta", "cuota_manejo": 12500, "tasa_ea": 0.8,
               "descripcion": "Cuenta con tarjeta débito física y atención en sucursal.",
               "beneficios": ["Tarjeta débito física", "Retiros sin costo en cajeros propios"],
               "requisitos": ["Cédula", "Ser mayor de edad"]},
    "CA-003": {"nombre": "Cuenta de ahorros para jóvenes", "tipo": "cuenta", "cuota_manejo": 0, "tasa_ea": 2.0,
               "descripcion": "Cuenta para personas de 14 a 25 años.",
               "beneficios": ["Sin cuota de manejo", "Metas de ahorro en la app"],
               "requisitos": ["Tarjeta de identidad o cédula", "Tener entre 14 y 25 años"]},
    "CC-001": {"nombre": "Cuenta corriente personas", "tipo": "cuenta", "cuota_manejo": 18900, "tasa_ea": 0.0,
               "descripcion": "Cuenta con chequera y sobregiro aprobado.",
               "beneficios": ["Chequera", "Cupo de sobregiro"],
               "requisitos": ["Cédula", "Ingresos mínimos de 2 SMMLV"]},
    "TC-010": {"nombre": "Tarjeta de crédito clásica", "tipo": "tarjeta", "cuota_manejo": 21900, "tasa_ea": 28.5,
               "descripcion": "Tarjeta de crédito para compras del día a día.",
               "beneficios": ["Compras a cuotas", "Avances en cajero"],
               "requisitos": ["Ingresos mínimos de 1 SMMLV", "Buen historial crediticio"]},
    "TC-020": {"nombre": "Tarjeta de crédito sin cuota de manejo", "tipo": "tarjeta", "cuota_manejo": 0, "tasa_ea": 29.1,
               "descripcion": "Tarjeta de crédito que no cobra cuota de manejo si se usa al menos una vez al mes.",
               "beneficios": ["Sin cuota de manejo", "Compras en línea seguras con tarjeta virtual"],
               "requisitos": ["Ingresos mínimos de 1,5 SMMLV", "Buen historial crediticio"]},
    "TC-030": {"nombre": "Tarjeta de crédito oro", "tipo": "tarjeta", "cuota_manejo": 34900, "tasa_ea": 27.9,
               "descripcion": "Tarjeta con mayor cupo y beneficios de viaje.",
               "beneficios": ["Acceso a salas VIP", "Seguro de viaje", "Programa de puntos"],
               "requisitos": ["Ingresos mínimos de 4 SMMLV", "Buen historial crediticio"]},
    "TC-040": {"nombre": "Tarjeta de crédito millas", "tipo": "tarjeta", "cuota_manejo": 39900, "tasa_ea": 28.2,
               "descripcion": "Cada compra acumula millas para tiquetes aéreos.",
               "beneficios": ["1 milla por cada 3.000 pesos", "Seguro de viaje"],
               "requisitos": ["Ingresos mínimos de 3 SMMLV", "Buen historial crediticio"]},
    "CL-100": {"nombre": "Crédito de libre inversión", "tipo": "credito", "cuota_manejo": 0, "tasa_ea": 18.9,
               "descripcion": "Préstamo para cualquier propósito, de 12 a 72 meses.",
               "beneficios": ["Desembolso en 24 horas", "Cuota fija"],
               "requisitos": ["Ingresos mínimos de 1 SMMLV", "Buen historial crediticio"]},
    "CL-200": {"nombre": "Crédito de vehículo", "tipo": "credito", "cuota_manejo": 0, "tasa_ea": 15.4,
               "descripcion": "Financia hasta el 90 % de un vehículo nuevo o usado, hasta 84 meses.",
               "beneficios": ["Financiación hasta el 90 %", "Seguro del vehículo incluido el primer año"],
               "requisitos": ["Ingresos mínimos de 2 SMMLV", "Cuota inicial del 10 %"]},
    "CL-300": {"nombre": "Crédito hipotecario", "tipo": "credito", "cuota_manejo": 0, "tasa_ea": 12.7,
               "descripcion": "Financia hasta el 70 % de la vivienda, a 5, 10, 15 o 20 años.",
               "beneficios": ["Plazo hasta 20 años", "Abonos a capital sin penalidad"],
               "requisitos": ["Ingresos mínimos de 3 SMMLV", "Cuota inicial del 30 %"]},
    "CL-400": {"nombre": "Crédito educativo", "tipo": "credito", "cuota_manejo": 0, "tasa_ea": 14.2,
               "descripcion": "Paga el semestre de pregrado o posgrado y lo devuelves en cuotas.",
               "beneficios": ["Giro directo a la universidad", "Periodo de gracia de 6 meses"],
               "requisitos": ["Admisión en una institución aprobada", "Codeudor"]},
    "CDT-90": {"nombre": "CDT a 90 días", "tipo": "inversion", "cuota_manejo": 0, "tasa_ea": 9.2,
               "descripcion": "Certificado de depósito a término fijo de 90 días.",
               "beneficios": ["Tasa fija", "Monto mínimo de 500.000 pesos"],
               "requisitos": ["Tener una cuenta en el banco"]},
    "CDT-180": {"nombre": "CDT a 180 días", "tipo": "inversion", "cuota_manejo": 0, "tasa_ea": 9.8,
                "descripcion": "Certificado de depósito a término fijo de 180 días.",
                "beneficios": ["Tasa fija", "Monto mínimo de 500.000 pesos"],
                "requisitos": ["Tener una cuenta en el banco"]},
    "CDT-360": {"nombre": "CDT a 360 días", "tipo": "inversion", "cuota_manejo": 0, "tasa_ea": 10.4,
                "descripcion": "Certificado de depósito a término fijo de un año.",
                "beneficios": ["Tasa fija", "Monto mínimo de 1.000.000 de pesos"],
                "requisitos": ["Tener una cuenta en el banco"]},
    "FI-001": {"nombre": "Fondo de inversión conservador", "tipo": "inversion", "cuota_manejo": 0, "tasa_ea": 8.1,
               "descripcion": "Fondo de bajo riesgo; la rentabilidad mostrada es la de los últimos 12 meses y no está garantizada.",
               "beneficios": ["Retiros en cualquier momento", "Desde 200.000 pesos"],
               "requisitos": ["Perfil de riesgo conservador o superior"]},
    "SG-001": {"nombre": "Seguro de vida", "tipo": "seguro", "cuota_manejo": 0, "tasa_ea": 0.0,
               "descripcion": "Seguro de vida con prima mensual desde 25.000 pesos.",
               "beneficios": ["Cobertura por muerte e incapacidad", "Pago a beneficiarios en 10 días"],
               "requisitos": ["Tener entre 18 y 65 años"]},
    "SG-002": {"nombre": "Seguro de desempleo", "tipo": "seguro", "cuota_manejo": 0, "tasa_ea": 0.0,
               "descripcion": "Cubre hasta 6 cuotas de tus créditos si pierdes el empleo.",
               "beneficios": ["Cubre hasta 6 cuotas", "Se suma a cualquier crédito"],
               "requisitos": ["Tener contrato laboral a término indefinido"]},
}

# Palabras que significan "todo el portafolio".
TODO = {"", "todo", "todos", "productos", "portafolio", "catalogo", "lista"}


def _normal(texto: str) -> str:
    """Minúsculas y sin tildes, para que 'crédito' y 'credito' encuentren lo mismo."""
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn").strip()


mcp = FastMCP("consulta-productos_smcp", host="0.0.0.0", port=int(os.getenv("PORT", "8080")))


def _resumen(codigo: str, p: dict) -> dict:
    """Ficha corta: lo que hace falta para comparar. El detalle completo está en detalle_producto."""
    return {"codigo": codigo, "nombre": p["nombre"], "tipo": p["tipo"], "cuota_manejo": p["cuota_manejo"], "tasa_ea": p["tasa_ea"]}


@mcp.tool()
def buscar_producto(texto: str) -> list[dict]:
    """Busca productos del portafolio por nombre, tipo o descripción (ej. 'tarjeta', 'credito', 'cdt', 'seguro', 'ahorros').
    Tipos: cuenta, tarjeta, credito, inversion, seguro. Con texto 'todos' devuelve el portafolio completo.
    Devuelve una ficha corta (código, nombre, tipo, cuota de manejo, tasa); para requisitos y beneficios usa detalle_producto."""
    t = _normal(texto)
    if t in TODO:
        hallados = [_resumen(c, p) for c, p in PRODUCTOS.items()]
    else:
        palabras = [w for w in t.split() if len(w) > 2] or [t]
        hallados = [_resumen(c, p) for c, p in PRODUCTOS.items()
                    if any(w in _normal(f"{c} {p['nombre']} {p['tipo']} {p['descripcion']}") for w in palabras)]
    log.info("tool=buscar_producto texto=%s resultados=%d", texto, len(hallados))
    return hallados


@mcp.tool()
def detalle_producto(codigo: str) -> dict:
    """Devuelve las condiciones completas de un producto por su código (ej. 'TC-020')."""
    log.info("tool=detalle_producto codigo=%s", codigo)
    p = PRODUCTOS.get(codigo.upper().strip())
    return {"codigo": codigo.upper().strip(), **p} if p else {"error": f"No existe el producto {codigo}"}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
