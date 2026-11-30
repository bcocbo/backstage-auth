# Pruebas de las reglas del gateway. Correr: opa test politica.rego politica_test.rego data.json
package harness.gateway_test

import rego.v1

import data.harness.gateway

base := {
	"agente": "cliente-agente-prueba",
	"scopes": ["consumo-mcps/productos-consultaProductos", "consumo-mcps/plataforma-kubernetes"],
	"mcp": "consulta-productos-smcp",
	"tool": "buscar_producto",
	"args": {"texto": "tarjeta"},
}

test_lectura_con_scope_pasa if {
	gateway.decision.resultado == "allow" with input as base
}

test_sin_token_se_niega if {
	d := gateway.decision with input as object.remove(base, ["agente"])
	d.resultado == "deny"
}

test_mcp_sin_scope_se_niega if {
	d := gateway.decision with input as object.union(base, {"mcp": "cartera-smcp", "tool": "consultar_obligaciones"})
	d.resultado == "deny"
	some m in d.motivos
	contains(m, "consumo-mcps/cartera-gestionCartera")
}

test_mcp_desconocido_se_niega if {
	gateway.decision.resultado == "deny" with input as object.union(base, {"mcp": "otro-mcp"})
}

test_argumento_prohibido_se_niega if {
	entrada := object.union(base, {"mcp": "kubernetes-smcp", "tool": "kubernetes_list_pods", "args": {"kind": "Secret"}})
	gateway.decision.resultado == "deny" with input as entrada
}

test_escritura_pide_aprobacion if {
	entrada := object.union(base, {"mcp": "kubernetes-smcp", "tool": "kubernetes_scale_deployment", "args": {"replicas": 0}})
	gateway.decision.resultado == "approval" with input as entrada
}

test_agente_suspendido_se_niega if {
	gateway.decision.resultado == "deny" with input as base
		with data.gateway.suspendidos.agentes as ["cliente-agente-prueba"]
}

clima := object.union(base, {"mcp": "clima-smcp", "tool": "clima_medellin", "args": {}, "scopes": ["consumo-mcps/externo-consultaClima"]})

test_clima_con_internet_permitido_pasa if {
	gateway.decision.resultado == "allow" with input as clima with data.gateway.internet as "permitido"
}

test_clima_con_internet_bloqueado_se_niega if {
	d := gateway.decision with input as clima with data.gateway.internet as "bloqueado"
	d.resultado == "deny"
	some m in d.motivos
	contains(m, "Internet bloqueado")
}

test_agente_con_mcp_permitido_pasa_aunque_internet_este_bloqueado if {
	gateway.decision.resultado == "allow" with input as clima
		with data.gateway.internet as "bloqueado"
		with data.gateway.control_agentes as {"cliente-agente-prueba": {"mcps": {"clima-smcp": "permitir"}}}
}

test_agente_con_internet_permitido_pasa_aunque_la_organizacion_lo_bloquee if {
	gateway.decision.resultado == "allow" with input as clima
		with data.gateway.internet as "bloqueado"
		with data.gateway.control_agentes as {"cliente-agente-prueba": {"internet": "permitir"}}
}

test_permiso_de_otro_agente_no_sirve if {
	gateway.decision.resultado == "deny" with input as clima
		with data.gateway.internet as "bloqueado"
		with data.gateway.control_agentes as {"otro-agente": {"internet": "permitir"}}
}

test_agente_con_internet_bloqueado_se_niega_aunque_la_organizacion_lo_permita if {
	gateway.decision.resultado == "deny" with input as clima
		with data.gateway.internet as "permitido"
		with data.gateway.control_agentes as {"cliente-agente-prueba": {"internet": "bloquear"}}
}

test_mcp_bloqueado_por_la_organizacion_se_niega if {
	d := gateway.decision with input as base with data.gateway.suspendidos.mcps as ["consulta-productos-smcp"]
	d.resultado == "deny"
	some m in d.motivos
	contains(m, "bloqueado por la organización")
}

test_mcp_bloqueado_por_la_organizacion_pasa_si_el_agente_lo_tiene_permitido if {
	gateway.decision.resultado == "allow" with input as base
		with data.gateway.suspendidos.mcps as ["consulta-productos-smcp"]
		with data.gateway.control_agentes as {"cliente-agente-prueba": {"mcps": {"consulta-productos-smcp": "permitir"}}}
}

test_mcp_bloqueado_solo_para_el_agente_se_niega if {
	d := gateway.decision with input as base
		with data.gateway.control_agentes as {"cliente-agente-prueba": {"mcps": {"consulta-productos-smcp": "bloquear"}}}
	d.resultado == "deny"
	some m in d.motivos
	contains(m, "La plataforma bloqueó")
}

test_permitir_no_reemplaza_la_identidad if {
	gateway.decision.resultado == "deny" with input as object.union(clima, {"scopes": []})
		with data.gateway.control_agentes as {"cliente-agente-prueba": {"mcps": {"clima-smcp": "permitir"}}}
}

test_mcp_sin_internet_no_le_afecta_el_bloqueo if {
	gateway.decision.resultado == "allow" with input as base with data.gateway.internet as "bloqueado"
}
