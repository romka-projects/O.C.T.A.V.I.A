"""
Test suite per actions/whatsapp_links.py e integrazione con file_processor / action_loader.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from actions.file_processor import file_processor
from actions.whatsapp_links import (
    archivia_link,
    classifica_link,
    classifica_tutti,
    estrai_link_con_contesto,
    is_whatsapp_export,
    leggi_archivio_link,
    leggi_chat,
    processa_chat_whatsapp,
    whatsapp_link_archiver,
)
from core.action_loader import discover_actions


def _make_zip(path: Path, files: dict[str, bytes | str]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data.encode("utf-8") if isinstance(data, str) else data)
    return path


def test_action_loader_discovers_whatsapp_link_archiver():
    actions_dir = Path(__file__).resolve().parent.parent / "actions"
    registry = discover_actions(actions_dir=actions_dir, logger=lambda _: None)
    assert registry.has("whatsapp_link_archiver")


def test_error_handling_corrupted_empty_and_invalid_files(tmp_path: Path):
    # File mancante
    with pytest.raises(FileNotFoundError):
        leggi_chat(tmp_path / "non_esiste.zip")

    # ZIP corrotto
    bad_zip = tmp_path / "corrotto.zip"
    bad_zip.write_bytes(b"questo non e uno zip valido")
    with pytest.raises(ValueError, match="corrotto"):
        leggi_chat(bad_zip)
    assert is_whatsapp_export(bad_zip) is False

    # ZIP vuoto (0 byte)
    empty_zip = tmp_path / "vuoto.zip"
    empty_zip.write_bytes(b"")
    with pytest.raises(ValueError, match="vuoto"):
        leggi_chat(empty_zip)

    # ZIP senza file .txt
    no_txt_zip = _make_zip(tmp_path / "no_txt.zip", {"foto.jpg": b"\xff\xd8\xff"})
    with pytest.raises(ValueError, match="Nessun file .txt"):
        leggi_chat(no_txt_zip)

    # TXT vuoto
    empty_txt = tmp_path / "vuoto.txt"
    empty_txt.write_text("   \n\t  ", encoding="utf-8")
    with pytest.raises(ValueError, match="vuoto"):
        leggi_chat(empty_txt)

    # Estensione non supportata
    pdf_file = tmp_path / "doc.pdf"
    pdf_file.write_text("dummy", encoding="utf-8")
    with pytest.raises(ValueError, match="non supportato"):
        leggi_chat(pdf_file)

    # Handler non deve mai sollevare eccezioni su file corrotto
    msg = whatsapp_link_archiver({"file_path": str(bad_zip), "use_ai": False})
    assert "corrotto" in msg.lower() or "impossibile" in msg.lower()


def test_domain_matching_avoids_false_positives_and_handles_www():
    # "x.com" NON deve fare match su "box.com" o "netflix.com"
    box_item = classifica_link(
        {"url": "https://box.com/file/1", "dominio": "box.com", "contesto_messaggio": "test"}
    )
    assert box_item["categoria"] != "Social"

    netflix_item = classifica_link(
        {"url": "https://www.netflix.com/title/123", "dominio": "netflix.com", "contesto_messaggio": "test"}
    )
    assert netflix_item["categoria"] != "Social"

    # Match valido per x.com e sottodomini
    x_item = classifica_link(
        {"url": "https://mobile.x.com/user/status/1", "dominio": "mobile.x.com", "contesto_messaggio": "test"}
    )
    assert x_item["categoria"] == "Social"

    # www. senza schema
    estratti = estrai_link_con_contesto("12/12/26, 10:00 - Luca: guarda www.github.com/octavia/core!")
    assert len(estratti) == 1
    assert estratti[0]["url"] == "https://www.github.com/octavia/core"
    assert estratti[0]["dominio"] == "github.com"


def test_end_to_end_whatsapp_zip_extraction_classification_and_dedup(tmp_path: Path):
    chat_content = (
        "12/12/26, 09:00 - I messaggi e le chiamate sono crittografati end-to-end.\n"
        "12/12/26, 09:05 - Marco: Ciao! Come va? Tutto bene... (forse), [spero]; ok: 100%!\n"
        "12/12/26, 09:10 - Marco: Guarda questo video epico: https://www.youtube.com/watch?v=dQw4w9WgXcQ.\n"
        "12/12/26, 09:12 - Anna: Ottima guida (https://docs.python.org/3/library/zipfile.html!),\n"
        "e anche questo articolo interessante https://esempio-blog-tech.org/guida-ai;\n"
        "12/12/26, 09:15 - Marco: Te lo rimando https://www.youtube.com/watch?v=dQw4w9WgXcQ\n"
    )
    zip_path = _make_zip(tmp_path / "test_whatsapp.zip", {"chat.txt": chat_content})
    archive_path = tmp_path / "links" / "archivio_link.json"

    assert is_whatsapp_export(zip_path) is True

    # Callback AI mockato per domini sconosciuti
    ai_calls: list[str] = []

    def fake_llm(prompt: str) -> str:
        ai_calls.append(prompt)
        return "Articolo & News"

    res = processa_chat_whatsapp(
        zip_path,
        file_output=archive_path,
        llm_callback=fake_llm,
        use_ai=True,
        write_markdown=True,
    )

    assert res["ok"] is True
    assert res["totale_trovati"] == 4
    assert res["unici_nella_chat"] == 3
    assert res["nuovi_archiviati"] == 3
    assert res["duplicati_saltati"] == 1
    assert len(ai_calls) == 1  # Solo il dominio generico sconosciuto chiama l'AI

    saved = json.loads(archive_path.read_text(encoding="utf-8"))
    assert "Video" in saved
    assert "Documentazione & Studio" in saved
    assert "Articolo & News" in saved

    # Verifica pulizia punteggiatura finale
    video_urls = [x["url"] for x in saved["Video"]]
    doc_urls = [x["url"] for x in saved["Documentazione & Studio"]]
    art_urls = [x["url"] for x in saved["Articolo & News"]]
    assert video_urls == ["https://www.youtube.com/watch?v=dQw4w9WgXcQ"]
    assert doc_urls == ["https://docs.python.org/3/library/zipfile.html"]
    assert art_urls == ["https://esempio-blog-tech.org/guida-ai"]

    # Verifica file Markdown generati per il Vault
    assert (tmp_path / "links" / "video.md").exists()
    assert (tmp_path / "links" / "documentazione_studio.md").exists()

    # Seconda esecuzione identica: zero nuovi link, tutti duplicati saltati
    res2 = processa_chat_whatsapp(
        zip_path,
        file_output=archive_path,
        llm_callback=fake_llm,
        use_ai=True,
    )
    assert res2["nuovi_archiviati"] == 0
    assert res2["totale_archivio"] == 3

    # Verifica lettura/ricerca archivio
    list_out = leggi_archivio_link(file_output=archive_path)
    assert "Video" in list_out
    search_out = leggi_archivio_link(query="zipfile", file_output=archive_path)
    assert "docs.python.org" in search_out

    # Verifica integrazione con file_processor (action=extract_links)
    fp_out = file_processor(
        {"file_path": str(zip_path), "action": "extract_links", "output_path": str(archive_path), "use_ai": False}
    )
    assert "Smistamento completato" in fp_out
