import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import asyncio
import pytest
from routers import execute
from schemas.payload import ExecuteRequest


class PeticionFalsa:
    def __init__(self, desconecta_tras_s=None):
        self.desconecta_tras_s = desconecta_tras_s
        self._t0 = None

    async def is_disconnected(self):
        loop = asyncio.get_running_loop()
        self._t0 = self._t0 or loop.time()
        return self.desconecta_tras_s is not None and loop.time() - self._t0 >= self.desconecta_tras_s


def _llamar(request, body):
    # Se salta el limitador: aquí se prueba solo la lógica de desconexión
    return execute.execute_endpoint.__wrapped__(request, body) if hasattr(execute.execute_endpoint, "__wrapped__") \
        else execute.execute_endpoint(request, body)


def test_desconexion_cancela_la_compilacion(monkeypatch):
    estado = {"cancelada": False}

    async def lenta(_archivos):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            estado["cancelada"] = True
            raise

    monkeypatch.setattr(execute, "compile_and_run_project", lenta)
    monkeypatch.setattr(execute, "SONDEO_DESCONEXION_S", 0.05)
    cuerpo = ExecuteRequest(archivos={"main.cpp": "int main(){}"})
    r = asyncio.run(asyncio.wait_for(_llamar(PeticionFalsa(desconecta_tras_s=0.1), cuerpo), timeout=5))
    assert estado["cancelada"] is True
    assert r.status_code == execute.CLIENTE_CERRADO


def test_sin_desconexion_devuelve_el_resultado(monkeypatch):
    async def rapida(_archivos):
        await asyncio.sleep(0.12)
        return {"output": "hola", "isError": False}

    monkeypatch.setattr(execute, "compile_and_run_project", rapida)
    monkeypatch.setattr(execute, "SONDEO_DESCONEXION_S", 0.05)
    cuerpo = ExecuteRequest(archivos={"main.cpp": "int main(){}"})
    r = asyncio.run(_llamar(PeticionFalsa(), cuerpo))
    assert r == {"output": "hola", "isError": False}
