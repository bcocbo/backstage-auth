"""MCP inventario-aws-smcp (PoC Agent Harness).

Consulta recursos sencillos de la cuenta de AWS, solo lectura. No guarda credenciales: el pod usa un rol de IAM
propio (IRSA) que solo puede listar y describir EC2, VPC, S3, RDS y Lambda. A propósito NO consulta EKS ni lo que
corre dentro del clúster: eso es otra capa, con su propio MCP y su propio permiso.
No valida tokens: Istio y el gateway de MCPs (OPA) deciden antes de que la petición llegue aquí.
"""
import logging
import os

import boto3
from mcp.server.fastmcp import FastMCP

logging.basicConfig(level=logging.INFO, format='{"nivel":"%(levelname)s","mcp":"inventario-aws-smcp","msg":"%(message)s"}')
log = logging.getLogger(__name__)

REGION = os.getenv("AWS_REGION", "us-east-1")
MAX = 25  # tope de elementos por respuesta, para que el modelo los lea rápido

mcp = FastMCP("inventario-aws-smcp", host="0.0.0.0", port=int(os.getenv("PORT", "8080")))


def _nombre(tags) -> str:
    return next((t["Value"] for t in (tags or []) if t.get("Key") == "Name"), "")


@mcp.tool()
def listar_instancias_ec2(solo_encendidas: bool = True) -> dict:
    """Lista las instancias EC2 de la cuenta: id, nombre, tipo y estado. Por defecto solo las encendidas."""
    filtros = [{"Name": "instance-state-name", "Values": ["running"]}] if solo_encendidas else []
    r = boto3.client("ec2", region_name=REGION).describe_instances(Filters=filtros)
    inst = [{"id": i["InstanceId"], "nombre": _nombre(i.get("Tags")), "tipo": i["InstanceType"], "estado": i["State"]["Name"]}
            for res in r["Reservations"] for i in res["Instances"]]
    log.info("tool=listar_instancias_ec2 total=%d", len(inst))
    return {"region": REGION, "total": len(inst), "instancias": inst[:MAX]}


@mcp.tool()
def listar_buckets_s3() -> dict:
    """Lista los nombres de los buckets de S3 de la cuenta y su fecha de creación. No lee su contenido."""
    b = boto3.client("s3", region_name=REGION).list_buckets()["Buckets"]
    log.info("tool=listar_buckets_s3 total=%d", len(b))
    return {"total": len(b), "buckets": [{"nombre": x["Name"], "creado": x["CreationDate"].date().isoformat()} for x in b][:MAX]}


@mcp.tool()
def listar_bases_rds() -> dict:
    """Lista las bases de datos RDS de la cuenta: nombre, motor, versión, tamaño y estado."""
    d = boto3.client("rds", region_name=REGION).describe_db_instances()["DBInstances"]
    log.info("tool=listar_bases_rds total=%d", len(d))
    return {"region": REGION, "total": len(d), "bases": [
        {"nombre": x["DBInstanceIdentifier"], "motor": x["Engine"], "version": x.get("EngineVersion"),
         "tamano": x["DBInstanceClass"], "estado": x["DBInstanceStatus"]} for x in d][:MAX]}


@mcp.tool()
def listar_funciones_lambda() -> dict:
    """Lista las funciones Lambda de la cuenta: nombre, lenguaje y fecha de último cambio."""
    f = boto3.client("lambda", region_name=REGION).list_functions(MaxItems=50)["Functions"]
    log.info("tool=listar_funciones_lambda total=%d", len(f))
    return {"region": REGION, "total": len(f), "funciones": [
        {"nombre": x["FunctionName"], "lenguaje": x.get("Runtime", "imagen"), "modificada": x["LastModified"][:10]} for x in f][:MAX]}


@mcp.tool()
def listar_vpcs() -> dict:
    """Lista las redes VPC de la cuenta: id, nombre, rango de IPs y si es la VPC por defecto."""
    v = boto3.client("ec2", region_name=REGION).describe_vpcs()["Vpcs"]
    log.info("tool=listar_vpcs total=%d", len(v))
    return {"region": REGION, "total": len(v), "vpcs": [
        {"id": x["VpcId"], "nombre": _nombre(x.get("Tags")), "rango": x["CidrBlock"], "por_defecto": x["IsDefault"]} for x in v][:MAX]}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
