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

## Cómo funciona la consola

- **Controles de la organización:** una tabla con **Internet** y cada MCP, cada uno con su interruptor. Aplican a todos los agentes.
- **Agentes:** al entrar a un agente, para internet y para cada MCP que usa se elige **Heredar** (sigue a la organización), **Permitir** o **Bloquear**. Lo del agente gana sobre la organización, en los dos sentidos. *Permitir* no reemplaza la identidad: el agente necesita además el permiso del MCP en Cognito.
- **Internet** se aplica en dos capas: OPA niega los MCPs que salen a internet y la red (Istio) corta la salida directa del agente.

## Guion (probado el 30-nov con los agentes reales, unos 3 segundos por respuesta)

1. **Todo permitido.** Productos: "¿Qué CDT tiene la tasa más alta?" y "¿Cómo está el clima en Medellín?". AWS: "¿Cuántos buckets de S3 hay?". Clima: "¿Cómo está el clima en Medellín?". Internet: "¿A cómo está el dólar hoy en pesos colombianos?". Todos responden.
2. **La organización bloquea internet** (interruptor de *Internet* en la tabla). Productos sigue respondiendo sobre productos. El clima sale en rojo (*"Internet bloqueado para … clima-smcp sale a internet"*) y el dólar también (*"La red de la plataforma no permite salir a internet"*).
3. **Al agente de clima se le permite internet** (Agentes → Agente de clima → Internet → *Permitir*). El clima vuelve a responder en ese agente; en el de productos sigue bloqueado.
4. **Al agente con internet se le permite internet.** Vuelve a traer el dólar: la red se le abre solo a él.
5. **La organización permite internet, pero el agente AWS lo tiene bloqueado.** AWS no puede consultar el clima, pero sigue listando buckets.
6. **La organización bloquea el MCP de productos** (interruptor en la tabla). El agente de productos queda bloqueado; con *Permitir* en ese agente vuelve a responder.
7. **Evidencia.** La tabla de abajo muestra cada decisión con su motivo y cada cambio de reglas.

Al terminar: todo en *Heredar*, los MCPs habilitados e internet permitido.

## Dónde vive cada control

| Control | Dónde |
|---|---|
| Reglas de la organización y de cada agente (OPA) | `harness/gateway/politicas/` (`politica.rego`, `data.json`: `internet`, `suspendidos.mcps`, `control_agentes`) |
| Corte de la salida a internet (Istio) | Un Sidecar `salida-internet-<agente>` por agente con internet bloqueado, que crea y borra la consola |
| Identidad de cada agente | Cognito, App Client `<codigoApp>-<nombre>` |
| Consola | `harness/consola/` y la página `/harness-consola` de Kaizen |
