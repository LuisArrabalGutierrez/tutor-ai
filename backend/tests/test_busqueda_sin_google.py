import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from types import SimpleNamespace
from services import search


class ClienteQueFallaDosVeces:
    """Falla las dos primeras llamadas y luego responde: simula una caída puntual de Google."""
    def __init__(self):
        self.llamadas = 0
        self.models = self

    def embed_content(self, **_):
        self.llamadas += 1
        if self.llamadas <= 2:
            raise RuntimeError("400 API_KEY_INVALID")
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1] * 768)])


def test_un_fallo_de_google_no_se_queda_cacheado(monkeypatch):
    cliente = ClienteQueFallaDosVeces()
    monkeypatch.setattr(search, "client_google", cliente)
    search._embedding_de_google.cache_clear()
    assert search._get_embedding_cached("punteros") is None
    assert search._get_embedding_cached("punteros") is None
    assert search._get_embedding_cached("punteros") is not None   # Google vuelve y la pregunta funciona
    assert cliente.llamadas == 3


def test_con_google_caido_el_tutor_recibe_aviso_para_decirlo(monkeypatch):
    monkeypatch.setattr(search, "client_google", ClienteQueFallaDosVeces())
    monkeypatch.setattr(search, "supabase", object())
    search._embedding_de_google.cache_clear()
    search._RESULT_CACHE.clear()
    texto = search.search_theory_logic("¿qué es un puntero?")
    assert texto == search.SIN_APUNTES
    assert "no están disponibles" in texto and "No inventes" in texto
