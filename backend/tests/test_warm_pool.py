import sys, os, asyncio
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import pytest
from services.warm_pool import WarmPoolManager, PoolBusyError, _docker


def _run(coro):
    return asyncio.run(coro)


async def _con_pool(prueba, size=2):
    pool = WarmPoolManager(pool_size=size, prefix="tutor_test_")
    await pool.start_pool()
    try:
        return await prueba(pool)
    finally:
        await pool.stop_pool()


def test_un_contenedor_reciclado_no_conserva_estado_del_alumno_anterior():
    async def prueba(pool):
        name = await pool.get_container()
        await _docker("exec", name, "bash", "-c", "echo secreto > /tmp/huella.txt; sleep 300 &")
        pool.release(name)

        # El pool devuelve contenedores limpios: buscamos el reciclado entre los siguientes
        vistos = []
        for _ in range(pool.pool_size):
            c = await pool.get_container(timeout=20)
            vistos.append(c)
            code, out = await _docker("exec", c, "bash", "-c", "ls /tmp/huella.txt 2>&1; pgrep -f \"[s]leep 300\" || echo sin-sleep")
            assert "No such file" in out  # el archivo del alumno anterior ya no existe
            assert "sin-sleep" in out
        assert name in vistos
    _run(_con_pool(prueba))


def test_si_todos_los_contenedores_estan_ocupados_se_lanza_PoolBusyError():
    async def prueba(pool):
        await pool.get_container()
        await pool.get_container()
        with pytest.raises(PoolBusyError):
            await pool.get_container(timeout=1)
    _run(_con_pool(prueba))


def test_un_contenedor_caido_se_detecta_y_se_recrea():
    async def prueba(pool):
        victima = pool.containers[0]
        await _docker("rm", "-f", victima)
        obtenidos = [await pool.get_container(timeout=20) for _ in range(2)]
        for c in obtenidos:
            code, out = await _docker("inspect", "-f", "{{.State.Running}}", c)
            assert out == "true"
        assert victima in obtenidos
    _run(_con_pool(prueba))


def test_disk_opts_monta_la_raiz_de_solo_lectura_y_limita_tmp(monkeypatch):
    from services.warm_pool import disk_opts
    monkeypatch.setenv("SANDBOX_TMP_SIZE", "32m")
    opts = disk_opts()
    assert "--read-only" in opts
    tmpfs = opts[opts.index("--tmpfs") + 1]
    assert tmpfs.startswith("/tmp:") and "size=32m" in tmpfs
    assert "exec" in tmpfs.split(",") and "nosuid" in tmpfs  # sin exec no arranca programa.out
    assert opts[opts.index("--shm-size") + 1] == "8m"


def test_runtime_opts_solo_actua_si_se_pide_un_runtime(monkeypatch):
    from services.warm_pool import runtime_opts
    monkeypatch.delenv("SANDBOX_RUNTIME", raising=False)
    assert runtime_opts() == []
    monkeypatch.setenv("SANDBOX_RUNTIME", " runsc ")
    assert runtime_opts() == ["--runtime", "runsc"]


def test_el_contenedor_del_pool_no_deja_escribir_fuera_de_tmp_ni_pasar_del_limite():
    async def prueba(pool):
        name = await pool.get_container()
        code, out = await _docker(
            "exec", name, "bash", "-c",
            "touch /home/alumno/x 2>&1; dd if=/dev/zero of=/tmp/relleno bs=1M count=200 2>&1",
        )
        assert "Read-only file system" in out
        assert "No space left on device" in out
        pool.release(name)
    _run(_con_pool(prueba, size=1))
