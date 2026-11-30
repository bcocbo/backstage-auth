# Aprovisiona el agente inventario-aws_aiagent a partir de su declaración (declaracion/, como la generó la plantilla).
# Son los pasos que la plantilla todavía no hace sola. Cada uno lleva la marca [plantilla] de lo que debería automatizar.
# No toca el agente atencion-prueba ni reinicia los gateways ni el servicio de decisión existentes.
# Uso: powershell -ExecutionPolicy Bypass -File desplegar.ps1   (con credenciales de AWS y kubeconfig de eks-cloud)
$ErrorActionPreference = 'Stop'
$d = $PSScriptRoot
$ns = 'harness-poc'
$region = 'us-east-1'
$cuenta = (aws sts get-caller-identity --query Account --output text)
$scope = 'plataforma-inventarioAws'
$clientName = 'POC0000112-inventario-aws'
$rol = 'harness-poc-inventario-aws-lectura'

# [plantilla] 1. Permiso del MCP en Cognito: agregar el scope al Resource Server, conservando los que ya existen.
$pool = (aws cognito-idp list-user-pools --max-results 60 --region $region --output json | ConvertFrom-Json).UserPools | Where-Object Name -eq 'consumo-mcps-harness-poc'
$rs = (aws cognito-idp describe-resource-server --user-pool-id $pool.Id --identifier consumo-mcps --region $region --output json | ConvertFrom-Json).ResourceServer
$scopes = @($rs.Scopes | ForEach-Object { "ScopeName=$($_.ScopeName),ScopeDescription=$($_.ScopeDescription)" })
if (-not ($rs.Scopes.ScopeName -contains $scope)) {
  $scopes += "ScopeName=$scope,ScopeDescription=Acceso al MCP $scope"
  aws cognito-idp update-resource-server --user-pool-id $pool.Id --identifier consumo-mcps --name consumo-mcps --scopes $scopes --region $region | Out-Null
  Write-Output "Scope agregado: consumo-mcps/$scope"
}

# [plantilla] 2. Identidad del agente: App Client <codigoApp>-<nombre> solo con los scopes aprobados en el blueprint.
$cl = (aws cognito-idp list-user-pool-clients --user-pool-id $pool.Id --max-results 60 --region $region --output json | ConvertFrom-Json).UserPoolClients | Where-Object ClientName -eq $clientName
if (-not $cl) {
  $cl = (aws cognito-idp create-user-pool-client --user-pool-id $pool.Id --client-name $clientName --generate-secret --allowed-o-auth-flows client_credentials --allowed-o-auth-flows-user-pool-client --allowed-o-auth-scopes "consumo-mcps/$scope" --region $region --output json | ConvertFrom-Json).UserPoolClient
  Write-Output "App Client creado: $clientName"
}
$cl = (aws cognito-idp describe-user-pool-client --user-pool-id $pool.Id --client-id $cl.ClientId --region $region --output json | ConvertFrom-Json).UserPoolClient
$dominio = (aws cognito-idp describe-user-pool --user-pool-id $pool.Id --region $region --output json | ConvertFrom-Json).UserPool.Domain
$tokenUrl = "https://$dominio.auth.$region.amazoncognito.com/oauth2/token"
kubectl delete secret inventario-aws-identidad -n $ns --ignore-not-found | Out-Null
kubectl create secret generic inventario-aws-identidad -n $ns "--from-literal=CLIENT_ID=$($cl.ClientId)" "--from-literal=CLIENT_SECRET=$($cl.ClientSecret)" "--from-literal=TOKEN_URL=$tokenUrl" | Out-Null
Write-Output "Secret inventario-aws-identidad listo (el secreto no se imprime)"

# [plantilla] 3. Rol de IAM de solo lectura para el MCP (IRSA): solo la cuenta de servicio del MCP puede usarlo.
$oidc = (aws eks describe-cluster --name eks-cloud --region $region --query "cluster.identity.oidc.issuer" --output text) -replace '^https://', ''
$confianza = @{ Version = '2012-10-17'; Statement = @(@{ Effect = 'Allow'; Principal = @{ Federated = "arn:aws:iam::${cuenta}:oidc-provider/$oidc" }; Action = 'sts:AssumeRoleWithWebIdentity'
    Condition = @{ StringEquals = @{ "${oidc}:sub" = "system:serviceaccount:${ns}:mcp-inventario-aws"; "${oidc}:aud" = 'sts.amazonaws.com' } } }) } | ConvertTo-Json -Depth 8
$fConf = Join-Path $env:TEMP 'inventario-aws-confianza.json'
[IO.File]::WriteAllText($fConf, $confianza)
# En PowerShell 5.1 el error de un comando nativo corta el script con 'Stop': se revisa el código de salida.
$ErrorActionPreference = 'Continue'
aws iam get-role --role-name $rol --output json 2>$null | Out-Null
$noExiste = $LASTEXITCODE -ne 0
$ErrorActionPreference = 'Stop'
if ($noExiste) { aws iam create-role --role-name $rol --assume-role-policy-document "file://$fConf" --description 'PoC harness: MCP inventario-aws solo lectura' | Out-Null; Write-Output "Rol creado: $rol" }
aws iam put-role-policy --role-name $rol --policy-name inventario-solo-lectura --policy-document "file://$d\identidad\politica-lectura.json" | Out-Null
Remove-Item $fConf -ErrorAction SilentlyContinue

# [plantilla] 4. Regla del MCP en OPA: en el ConfigMap (para próximos reinicios) y en vivo, sin reiniciar el servicio de decisión.
$g = Join-Path $d '..\..\gateway\politicas'
# delete + create: en PowerShell 5.1 pasar el YAML por tubería (| kubectl apply -f -) daña los acentos.
kubectl delete configmap mcp-gateway-politicas -n $ns --ignore-not-found | Out-Null
kubectl create configmap mcp-gateway-politicas -n $ns "--from-file=$g\politica.rego" "--from-file=$g\data.json" "--from-file=$g\politica_test.rego" | Out-Null
# PowerShell agrega una marca BOM al pasar texto por tubería: se lee con utf-8-sig.
$py = "import json,sys,urllib.request;d=json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))['gateway'];r=urllib.request.Request('http://localhost:8181/v1/data/gateway',data=json.dumps(d).encode(),method='PUT',headers={'Content-Type':'application/json'});print('OPA',urllib.request.urlopen(r).status)"
Get-Content "$g\data.json" -Raw | kubectl exec -i deploy/mcp-decision -n $ns -c decision -- python -c $py

# 5. MCP, su gateway y el agente (código en ConfigMaps).
foreach ($cm in @(@('mcp-inventario-aws-codigo', "server.py=$d\mcp\server.py"), @('agente-inventario-aws-codigo', "app.py=$d\agente\app.py"))) {
  kubectl delete configmap $cm[0] -n $ns --ignore-not-found | Out-Null
  kubectl create configmap $cm[0] -n $ns "--from-file=$($cm[1])" | Out-Null
}
kubectl apply -f "$d\k8s\10-mcp.yaml" -f "$d\k8s\20-gateway.yaml" -f "$d\k8s\30-agente.yaml"
kubectl rollout status deployment/inventario-aws-smcp -n $ns --timeout=400s
kubectl rollout status deployment/gw-inventario-aws-smcp -n $ns --timeout=400s
kubectl rollout status deployment/inventario-aws-aiagent -n $ns --timeout=400s
Write-Output "Listo. Página del agente: kubectl port-forward -n $ns svc/inventario-aws-aiagent 8081:80  ->  http://localhost:8081"
