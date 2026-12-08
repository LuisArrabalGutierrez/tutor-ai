import asyncio

from fastapi import APIRouter, Depends, Request, Response
from auth.verify import get_optional_user
from schemas.payload import ExecuteRequest
from services.compiler import compile_and_run_project
from services.rate_limit import limiter, EXECUTE_LIMIT

router = APIRouter()

SONDEO_DESCONEXION_S = 0.5
CLIENTE_CERRADO = 499


@router.post("/execute")
@limiter.limit(EXECUTE_LIMIT)
async def execute_endpoint(request: Request, body: ExecuteRequest, _user=Depends(get_optional_user)):
    """Si el cliente cierra la conexión se cancela la ejecución: el contenedor se recrea y queda libre al
    momento en vez de seguir ocupado hasta el timeout (F-6)."""
    tarea = asyncio.create_task(compile_and_run_project(body.archivos))
    try:
        while not tarea.done():
            await asyncio.wait({tarea}, timeout=SONDEO_DESCONEXION_S)
            if not tarea.done() and await request.is_disconnected():
                tarea.cancel()
                await asyncio.gather(tarea, return_exceptions=True)
                return Response(status_code=CLIENTE_CERRADO)
        return tarea.result()
    except asyncio.CancelledError:
        tarea.cancel()
        await asyncio.gather(tarea, return_exceptions=True)
        raise
