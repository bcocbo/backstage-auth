# Prueba de punta a punta del caso real desde dentro del pod del agente: una pregunta real al agente.
# El control de acceso (permitido / negado por el gateway y OPA) se prueba en harness/gateway/.
$ns = 'harness-poc'
function T($t) { Write-Output "`n=== $t ===" }
T 'pods'; kubectl get pods -n $ns
T 'modelo descargado'; kubectl exec deploy/llm-gateway-poc -n $ns -c ollama -- ollama list
$py = @'
import httpx, json
r = httpx.post("http://localhost:8080/preguntar", json={"pregunta": "Que tarjetas de credito tienen y cual no cobra cuota de manejo?"}, timeout=300)
print(r.status_code, json.dumps(r.json(), ensure_ascii=False, indent=1))
'@
# PowerShell 5.1 pierde las comillas al pasar argumentos a programas nativos: el script viaja en base64.
$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($py))
$run = "import base64;exec(base64.b64decode('$b64'))"
T 'pregunta al agente'; kubectl exec deploy/atencion-prueba-aiagent -n $ns -c agente -- python -c $run
T 'trazas del agente'; kubectl logs deploy/atencion-prueba-aiagent -n $ns -c agente --tail=15
