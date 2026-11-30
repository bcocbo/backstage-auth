# Despliega el caso clima-internet y la consola del harness externo en harness-poc.
# Antes: identidad.ps1 (Cognito). Necesita credenciales de AWS y kubeconfig de eks-cloud.
# delete + create de ConfigMaps: en PowerShell 5.1 pasar YAML por tubería (| kubectl apply -f -) daña los acentos.
$ErrorActionPreference = 'Continue'
$ns = 'harness-poc'
$h = Resolve-Path (Join-Path $PSScriptRoot '..\..')
function CM($nombre, [string[]]$archivos) {
  kubectl delete configmap $nombre -n $ns --ignore-not-found | Out-Null
  kubectl create configmap $nombre -n $ns @($archivos | ForEach-Object { "--from-file=$_" }) | Out-Null
  Write-Output "ConfigMap $nombre"
}
CM 'mcp-clima-codigo' @("server.py=$h\casos\clima-internet\mcp-clima\server.py")
CM 'agente-generico-codigo' @("app.py=$h\casos\clima-internet\agente\app.py")
CM 'harness-consola-codigo' @("app.py=$h\consola\app.py", "consola.html=$h\consola\consola.html")
CM 'agente-atencion-prueba-codigo' @("app.py=$h\casos\atencion-cliente\agente\app.py")
CM 'agente-inventario-aws-codigo' @("app.py=$h\casos\inventario-aws\agente\app.py")
CM 'mcp-decision-codigo' @("decision.py=$h\gateway\decision\decision.py", "ext_mcp.proto=$h\gateway\decision\ext_mcp.proto")
CM 'mcp-gateway-politicas' @("politica.rego=$h\gateway\politicas\politica.rego", "data.json=$h\gateway\politicas\data.json", "politica_test.rego=$h\gateway\politicas\politica_test.rego")

kubectl apply -f "$h\casos\clima-internet\k8s\10-mcp-clima.yaml" -f "$h\casos\clima-internet\k8s\20-agentes.yaml" -f "$h\consola\k8s.yaml"
kubectl apply -f "$h\casos\atencion-cliente\k8s\20-agente.yaml" -f "$h\casos\inventario-aws\k8s\30-agente.yaml"

# Código y reglas nuevas: reiniciar lo que los lee al arrancar.
kubectl rollout restart deployment/mcp-decision deployment/atencion-prueba-aiagent deployment/inventario-aws-aiagent -n $ns | Out-Null
foreach ($d in 'mcp-decision', 'clima-smcp', 'gw-clima-smcp', 'clima-prueba-aiagent', 'internet-prueba-aiagent', 'harness-consola', 'atencion-prueba-aiagent', 'inventario-aws-aiagent') {
  $r = kubectl rollout status deployment/$d -n $ns --timeout=300s 2>&1 | Select-Object -Last 1
  Write-Output "$d : $r"
}
Write-Output "--- pruebas de las reglas (OPA)"
kubectl exec deploy/mcp-decision -n $ns -c opa -- opa test /politicas/ 2>&1 | Select-Object -Last 3
