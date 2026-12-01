# Despliega la envoltura del harness (memoria, skills, verificación) y el código nuevo de agentes y consola.
# No toca las reglas de OPA. Necesita credenciales de AWS (variables de entorno) y kubeconfig de eks-cloud.
$ErrorActionPreference = 'Continue'
$ns = 'harness-poc'
$h = Resolve-Path (Join-Path $PSScriptRoot '..')
function CM($nombre, [string[]]$archivos) {
  kubectl delete configmap $nombre -n $ns --ignore-not-found | Out-Null
  kubectl create configmap $nombre -n $ns @($archivos | ForEach-Object { "--from-file=$_" }) | Out-Null
  Write-Output "ConfigMap $nombre"
}
CM 'harness-envoltura-codigo' @("app.py=$h\envoltura\app.py")
CM 'harness-consola-codigo' @("app.py=$h\consola\app.py", "consola.html=$h\consola\consola.html")
CM 'agente-generico-codigo' @("app.py=$h\casos\clima-internet\agente\app.py")
CM 'agente-atencion-prueba-codigo' @("app.py=$h\casos\atencion-cliente\agente\app.py")
CM 'agente-inventario-aws-codigo' @("app.py=$h\casos\inventario-aws\agente\app.py")
kubectl apply -f "$h\envoltura\k8s.yaml"
$d = 'harness-envoltura', 'harness-consola', 'atencion-prueba-aiagent', 'inventario-aws-aiagent', 'clima-prueba-aiagent', 'internet-prueba-aiagent'
foreach ($x in $d[1..5]) { kubectl rollout restart deployment/$x -n $ns | Out-Null }
foreach ($x in $d) { kubectl rollout status deployment/$x -n $ns --timeout=400s }
