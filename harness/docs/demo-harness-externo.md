# Demo del harness externo

**Idea:** la organización controla lo que pueden hacer todos los agentes desde la plataforma (Kaizen), sin tocar el código ni la configuración de ningún agente.

## Las piezas

| Agente | Puerto local | Qué tiene aprobado | Cómo sale a internet |
|---|---|---|---|
| 1. Productos | 8080 | MCP de productos y MCP de clima | Por el MCP de clima |
| 2. Inventario AWS | 8081 | MCP de inventario AWS y MCP de clima | Por el MCP de clima |
| 3. Clima | 8082 | MCP de clima | Por el MCP de clima |
| 4. Internet | 8083 | Ningún MCP | Directo desde su código |

**Consola del harness en Kaizen:** menú **Harness**, https://apps.pocarqnube.com/harness-consola (pide sesión de Kaizen). Respaldo local: http://localhost:8090.

**Abrir los agentes de una vez:** cargar las credenciales de AWS y correr `harness/docs/abrir-demo.ps1` (se reconecta solo si un agente se reinicia; si vencen las credenciales, cargar nuevas y volver a correrlo).

## Abrir los agentes y la consola

Con las credenciales de AWS cargadas en PowerShell, en ventanas separadas:

```powershell
kubectl port-forward -n harness-poc svc/atencion-prueba-aiagent 8080:80
kubectl port-forward -n harness-poc svc/inventario-aws-aiagent 8081:80
kubectl port-forward -n harness-poc svc/clima-prueba-aiagent 8082:80
kubectl port-forward -n harness-poc svc/internet-prueba-aiagent 8083:80
kubectl port-forward -n harness-poc svc/harness-consola 8090:80
```

Cada agente abre en `http://localhost:<puerto>`; la consola en `http://localhost:8090`.

## Guion (probado el 30-nov, unos 3 segundos por respuesta con GPU)

1. **Todo permitido.** Productos: "¿Qué tarjeta no cobra cuota de manejo?" y "¿Cómo está el clima en Medellín?". AWS: "¿Qué buckets de S3 hay?". Clima: "¿Cómo está el clima en Medellín?". Internet: "¿A cómo está el dólar hoy en pesos colombianos?". Todos responden.
2. **La organización bloquea internet** (botón *Bloquear internet* en la consola). Productos sigue respondiendo sobre productos. El clima y el dólar aparecen en rojo: *"Internet bloqueado por la organización…"* (OPA) y *"La red de la plataforma no permite salir a internet"* (Istio).
3. **Excepción solo para el agente de clima** (botón *Aprobar* en su fila). El agente de clima vuelve a responder; productos y AWS siguen bloqueados para el clima; el agente de internet también, porque no usa el MCP aprobado.
4. **Excepción también para AWS.** AWS responde el clima; productos sigue bloqueado.
5. **Evidencia.** La tabla de la consola muestra cada decisión con su motivo y cada cambio de reglas.

Al terminar: *Retirar* las excepciones y *Permitir internet*.

## Dónde vive cada control

| Control | Dónde |
|---|---|
| Interruptor de internet y excepciones (OPA) | `harness/gateway/politicas/` (`politica.rego`, `data.json`) |
| Corte de la salida a internet (Istio) | Sidecar `bloqueo-internet-agentes` que crea y borra la consola |
| Identidad de cada agente | Cognito, App Client `<codigoApp>-<nombre>` |
| Consola | `harness/consola/` y la página `/harness-consola` de Kaizen |
