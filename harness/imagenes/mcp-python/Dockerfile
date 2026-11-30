# Imagen base de los MCPs propios de la PoC (FastMCP). Trae las librerías instaladas para que el pod no necesite
# internet al arrancar. El código del MCP se monta aparte desde un ConfigMap en /app.
FROM python:3.12-slim
RUN pip install --no-cache-dir 'mcp>=1.12,<2' uvicorn httpx boto3
WORKDIR /app
EXPOSE 8080
CMD ["python", "/app/server.py"]
