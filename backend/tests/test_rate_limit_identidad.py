import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from starlette.requests import Request

from auth import verify
from services.rate_limit import get_student_identifier


def _req(headers: dict, peer: str = "127.0.0.1") -> Request:
    cabeceras = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": cabeceras, "client": (peer, 1234), "method": "GET", "path": "/"})


def test_token_inventado_no_da_cubo_propio():
    a = get_student_identifier(_req({"Authorization": "Bearer " + "a" * 40, "X-Forwarded-For": "198.51.100.1"}))
    b = get_student_identifier(_req({"Authorization": "Bearer " + "b" * 40, "X-Forwarded-For": "198.51.100.1"}))
    assert a == b == "ip:198.51.100.1"


def test_rotar_el_primer_valor_de_x_forwarded_for_no_cambia_el_cubo():
    ids = {get_student_identifier(_req({"X-Forwarded-For": f"203.0.113.{i}, 198.51.100.7"})) for i in range(20)}
    assert ids == {"ip:198.51.100.7"}


def test_token_validado_usa_el_usuario():
    verify._TOKEN_CACHE["tok-valido-de-prueba-123456"] = ("uid-1", 9e18)
    try:
        assert get_student_identifier(_req({"Authorization": "Bearer tok-valido-de-prueba-123456"})) == "user:uid-1"
    finally:
        verify._TOKEN_CACHE.pop("tok-valido-de-prueba-123456", None)


def test_token_caducado_no_cuenta():
    verify._TOKEN_CACHE["tok-caducado-de-prueba-1234"] = ("uid-2", 0.0)
    try:
        assert get_student_identifier(_req({"Authorization": "Bearer tok-caducado-de-prueba-1234"})).startswith("client:")
    finally:
        verify._TOKEN_CACHE.pop("tok-caducado-de-prueba-1234", None)


def test_desde_una_direccion_no_confiable_se_ignora_x_forwarded_for():
    ids = {get_student_identifier(_req({"X-Forwarded-For": f"203.0.113.{i}"}, peer="192.0.2.50")) for i in range(20)}
    assert ids == {"client:192.0.2.50"}
