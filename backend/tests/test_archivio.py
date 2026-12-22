"""Archivio dei file caricati: percorsi relativi nel DB, compatibilità con i percorsi assoluti vecchi."""

from pathlib import Path

from app.utils.archivio import esiste, relativo, risolvi, uploads_dir


def test_uploads_dir_da_env(monkeypatch, tmp_path):
    monkeypatch.setenv("HOTELOS_UPLOADS_DIR", str(tmp_path))
    assert uploads_dir() == tmp_path
    monkeypatch.delenv("HOTELOS_UPLOADS_DIR")
    assert uploads_dir().name == "uploads"


def test_relativo_e_risolvi(tmp_path):
    base = tmp_path / "tesoreria"
    f = base / "banca" / "2025" / "1_estratto.xml"
    f.parent.mkdir(parents=True)
    f.write_text("x")
    salvato = relativo(f, base)
    assert salvato == "banca/2025/1_estratto.xml"
    assert risolvi(salvato, base) == f
    assert esiste(salvato, base)


def test_percorso_assoluto_vecchio_ancora_valido(tmp_path):
    f = tmp_path / "vecchio.xml"
    f.write_text("x")
    assert risolvi(str(f), Path("/altra/base")) == f
    assert esiste(str(f), Path("/altra/base"))


def test_vuoto_e_mancante(tmp_path):
    assert risolvi(None, tmp_path) is None and risolvi("", tmp_path) is None
    assert not esiste(None, tmp_path)
    assert not esiste("non/esiste.pdf", tmp_path)
