import os

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from auth.verify import cached_user_id

CHAT_LIMIT = "15/minute"
EXECUTE_LIMIT = "30/minute"

# Solo las peticiones que llegan desde estas direcciones (el agente de ngrok, en la misma máquina) pueden
# decir la IP real del cliente con X-Forwarded-For. Desde cualquier otra se ignora esa cabecera.
TRUSTED_PROXIES = {ip.strip() for ip in os.getenv("TRUSTED_PROXIES", "127.0.0.1,::1").split(",") if ip.strip()}


def get_student_identifier(request: Request) -> str:
    """Identificador para el limitador, que el cliente no puede falsear.

    - Con un token que Supabase ya ha validado (get_optional_user lo deja en caché), un cubo por usuario.
    - Sin él, un cubo por IP. Si la petición llega desde un proxy de confianza (ngrok, en local) se toma el ULTIMO
      valor de X-Forwarded-For, el que añade ese proxy; los anteriores los puede escribir el cliente. Si llega
      de cualquier otra dirección, se usa la dirección de la conexión y se ignora la cabecera.
    Un token inventado o caducado ya no da cubo propio: cae en el de su IP.
    """
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        usuario = cached_user_id(auth_header[len("Bearer "):].strip())
        if usuario:
            return f"user:{usuario}"

    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for and get_remote_address(request) in TRUSTED_PROXIES:
        ultimo = forwarded_for.split(",")[-1].strip()
        if ultimo:
            return f"ip:{ultimo}"

    return f"client:{get_remote_address(request)}"


# Instancia única compartida por todos los routers (main.py la registra en app.state)
limiter = Limiter(key_func=get_student_identifier)
