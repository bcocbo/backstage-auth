# Abre los 4 agentes y la consola del harness en localhost, y los reconecta solos si un pod se reinicia.
# Uso: cargar las credenciales de AWS ($env:AWS_...) y correr:  powershell -ExecutionPolicy Bypass -File abrir-demo.ps1
# Para cerrar todo: Get-Process kubectl | Stop-Process
$ErrorActionPreference = 'Continue'
aws eks update-kubeconfig --name eks-cloud --region us-east-1 | Out-Null
Get-Process kubectl -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
$puertos = [ordered]@{ '8080' = 'atencion-prueba-aiagent'; '8081' = 'inventario-aws-aiagent'; '8082' = 'clima-prueba-aiagent'; '8083' = 'internet-prueba-aiagent'; '8090' = 'harness-consola' }
foreach ($p in $puertos.Keys) {
  $svc = $puertos[$p]
  # Cada port-forward corre en un bucle: si se cae, vuelve a abrirse a los 2 segundos.
  $bucle = "while (`$true) { kubectl port-forward -n harness-poc svc/$svc ${p}:80; Start-Sleep -Seconds 2 }"
  Start-Process powershell -ArgumentList '-NoProfile', '-WindowStyle', 'Hidden', '-Command', $bucle -WindowStyle Hidden
}
Start-Sleep -Seconds 8
foreach ($p in $puertos.Keys) {
  try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 10 "http://localhost:$p/health"; Write-Output "http://localhost:$p  $($puertos[$p])  OK" }
  catch { Write-Output "http://localhost:$p  $($puertos[$p])  aún no responde: $($_.Exception.Message)" }
}
