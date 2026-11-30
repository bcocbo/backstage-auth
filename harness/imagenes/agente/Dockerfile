# Imagen base de los agentes pro-code de la PoC (LangGraph). Trae las librerías instaladas para que el pod
# no necesite internet al arrancar. El código del agente (app.py) se monta aparte desde un ConfigMap en /app.
FROM python:3.12-slim
RUN pip install --no-cache-dir fastapi 'uvicorn[standard]' httpx 'langgraph>=1.0' 'langchain-openai>=0.3' 'langchain-mcp-adapters>=0.1.9'
WORKDIR /app
EXPOSE 8080
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
