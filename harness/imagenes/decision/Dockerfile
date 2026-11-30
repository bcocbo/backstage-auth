# Imagen del servicio de decisión del gateway de MCPs (gRPC + OPA al lado). Trae grpcio instalado para que el pod
# no necesite internet al arrancar. decision.py y ext_mcp.proto se montan aparte desde un ConfigMap en /app.
FROM python:3.12-slim
RUN pip install --no-cache-dir grpcio==1.74.0 grpcio-tools==1.74.0
WORKDIR /app
EXPOSE 9001 8080
CMD ["sh", "-c", "mkdir -p /tmp/gen && python -m grpc_tools.protoc -I/app --python_out=/tmp/gen --grpc_python_out=/tmp/gen /app/ext_mcp.proto && python -u /app/decision.py"]
