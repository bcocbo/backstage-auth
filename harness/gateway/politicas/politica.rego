# Reglas del gateway de MCPs del harness. OPA decide cada tools/call que pasa por el gateway.
# Entrada (la arma el servicio de decisión):
#   agente: client_id del token de Cognito (vacío si no hay token)
#   scopes: scopes del token
#   mcp: nombre del MCP destino
#   tool, args: la tool pedida y sus argumentos
# Salida: decision = {resultado: allow | approval | deny, motivos: [...], version, agente_nombre}
#
# Datos (data.json, los cambia la consola del harness en Kaizen):
#   internet: "permitido" | "bloqueado"            regla de la organización para los MCPs que salen a internet
#   suspendidos.mcps: [mcp]                         MCPs bloqueados para toda la organización
#   agentes: {nombre: {client_id, ...}}             agentes bajo el harness
#   control_agentes: {nombre: {internet, mcps: {mcp: valor}}}
#       valor "heredar" (sigue la regla de la organización), "permitir" o "bloquear".
#       Lo definido en el agente gana sobre la regla de la organización, en los dos sentidos.
#       "permitir" no reemplaza la identidad: el token igual debe traer el scope del MCP.
package harness.gateway

import rego.v1

mcp := data.gateway.mcps[input.mcp]

# Nombre del agente según su client_id; si no está registrado, el client_id.
default nombre_agente := "sin identidad"

nombre_agente := n if {
	some n, a in data.gateway.agentes
	a.client_id == input.agente
} else := input.agente if {
	input.agente
}

control := object.get(object.get(data.gateway, "control_agentes", {}), nombre_agente, {})

control_mcp := object.get(object.get(control, "mcps", {}), input.mcp, "heredar")

control_internet := object.get(control, "internet", "heredar")

# Internet para este agente: lo que diga el agente; si hereda, la regla de la organización.
internet_bloqueado_para_agente if control_internet == "bloquear"

internet_bloqueado_para_agente if {
	control_internet == "heredar"
	data.gateway.internet == "bloqueado"
}

niega contains "Sin identidad: la llamada no trae token de Cognito" if not input.agente

niega contains sprintf("La plataforma bloqueó %s para %s", [input.mcp, nombre_agente]) if control_mcp == "bloquear"

niega contains sprintf("MCP bloqueado por la organización: %s", [input.mcp]) if {
	input.mcp in data.gateway.suspendidos.mcps
	control_mcp != "permitir"
}

niega contains sprintf("Internet bloqueado para %s: %s sale a internet", [nombre_agente, input.mcp]) if {
	mcp.usa_internet
	internet_bloqueado_para_agente
	control_mcp != "permitir"
}

niega contains sprintf("Agente suspendido: %s", [nombre_agente]) if input.agente in data.gateway.suspendidos.agentes

niega contains sprintf("MCP desconocido para el harness: %s", [input.mcp]) if not data.gateway.mcps[input.mcp]

niega contains sprintf("El token no trae el scope %s", [mcp.scope]) if not mcp.scope in input.scopes

niega contains sprintf("Tool prohibida: %s", [input.tool]) if input.tool in mcp.prohibidas

# Un argumento con un valor prohibido (por ejemplo, leer Secrets) se niega aunque la tool esté permitida.
niega contains sprintf("Argumento prohibido en %s: %s=%v", [input.tool, clave, valor]) if {
	some clave, valor in input.args
	is_string(valor)
	some prohibido in mcp.valores_prohibidos
	lower(valor) == prohibido
}

# Lo que no está en la lista de lectura de su MCP se trata como escritura: pide aprobación humana.
pide_aprobacion contains sprintf("La tool %s no es de solo lectura: requiere aprobación", [input.tool]) if {
	mcp
	not input.tool in mcp.lectura
}

resultado := "deny" if {
	count(niega) > 0
} else := "approval" if {
	count(pide_aprobacion) > 0
} else := "allow"

motivos := sort([m | some m in niega]) if resultado == "deny"

motivos := sort([m | some m in pide_aprobacion]) if resultado == "approval"

motivos := [] if resultado == "allow"

decision := {
	"resultado": resultado,
	"motivos": motivos,
	"version": data.gateway.version,
	"agente_nombre": nombre_agente,
}
