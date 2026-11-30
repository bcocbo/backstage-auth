# [plantilla] Identidad y permisos para el caso clima-internet (lo que hará la plantilla al aprobar cada blueprint):
# - Scope consumo-mcps/externo-consultaClima (MCP de clima, que sale a internet).
# - Lo reciben los agentes de productos (POC0000111), inventario AWS (POC0000112) y clima (POC0000113).
# - El agente con internet directo (POC0000114) no usa MCPs: no necesita token; su control es la red (Istio).
# El secreto de cada App Client va directo a un Secret de Kubernetes; no se imprime.
$ErrorActionPreference = 'Stop'
$region = 'us-east-1'; $ns = 'harness-poc'; $scope = 'externo-consultaClima'
$pool = (aws cognito-idp list-user-pools --max-results 60 --region $region --output json | ConvertFrom-Json).UserPools | Where-Object Name -eq 'consumo-mcps-harness-poc'
$rs = (aws cognito-idp describe-resource-server --user-pool-id $pool.Id --identifier consumo-mcps --region $region --output json | ConvertFrom-Json).ResourceServer
if (-not ($rs.Scopes.ScopeName -contains $scope)) {
  $scopes = @($rs.Scopes | ForEach-Object { "ScopeName=$($_.ScopeName),ScopeDescription=$($_.ScopeDescription)" }) + "ScopeName=$scope,ScopeDescription=Acceso al MCP $scope"
  aws cognito-idp update-resource-server --user-pool-id $pool.Id --identifier consumo-mcps --name consumo-mcps --scopes $scopes --region $region | Out-Null
  Write-Output "Scope agregado: consumo-mcps/$scope"
}
$clientes = (aws cognito-idp list-user-pool-clients --user-pool-id $pool.Id --max-results 60 --region $region --output json | ConvertFrom-Json).UserPoolClients

function Dar-Scope($nombre) {
  $c = $clientes | Where-Object ClientName -eq $nombre
  $d = (aws cognito-idp describe-user-pool-client --user-pool-id $pool.Id --client-id $c.ClientId --region $region --output json | ConvertFrom-Json).UserPoolClient
  $nuevos = @($d.AllowedOAuthScopes) + "consumo-mcps/$scope" | Select-Object -Unique
  aws cognito-idp update-user-pool-client --user-pool-id $pool.Id --client-id $c.ClientId --client-name $nombre --refresh-token-validity 30 `
    --allowed-o-auth-flows client_credentials --allowed-o-auth-flows-user-pool-client --allowed-o-auth-scopes $nuevos --region $region | Out-Null
  Write-Output "$nombre : $($nuevos -join ', ')"
}
Dar-Scope 'POC0000111-atencion-prueba'
Dar-Scope 'POC0000112-inventario-aws'

$nombre = 'POC0000113-clima-prueba'
$c = $clientes | Where-Object ClientName -eq $nombre
if (-not $c) {
  $c = (aws cognito-idp create-user-pool-client --user-pool-id $pool.Id --client-name $nombre --generate-secret --allowed-o-auth-flows client_credentials `
        --allowed-o-auth-flows-user-pool-client --allowed-o-auth-scopes "consumo-mcps/$scope" --region $region --output json | ConvertFrom-Json).UserPoolClient
  Write-Output "App Client creado: $nombre"
}
$c = (aws cognito-idp describe-user-pool-client --user-pool-id $pool.Id --client-id $c.ClientId --region $region --output json | ConvertFrom-Json).UserPoolClient
$dominio = (aws cognito-idp describe-user-pool --user-pool-id $pool.Id --region $region --output json | ConvertFrom-Json).UserPool.Domain
kubectl delete secret clima-prueba-identidad -n $ns --ignore-not-found | Out-Null
kubectl create secret generic clima-prueba-identidad -n $ns "--from-literal=CLIENT_ID=$($c.ClientId)" "--from-literal=CLIENT_SECRET=$($c.ClientSecret)" "--from-literal=TOKEN_URL=https://$dominio.auth.$region.amazoncognito.com/oauth2/token" | Out-Null
Write-Output "clima-prueba client_id: $($c.ClientId)"
