"""
tests/test_semantic_memory.py — Suite di test per il motore RAG locale `SemanticIndex`
e la sua integrazione con `memory_manager` e `PromptBuilder`.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

import pytest

from core.prompt_builder import PromptBuilder
from memory.memory_manager import format_identity_for_prompt, retrieve_relevant_context
from memory.semantic_index import SemanticIndex


@pytest.fixture
def sample_knowledge_base(tmp_path: Path):
    """Crea un vault fittizio (.md e .json) + long_term.json isolati in tmp_path."""
    vault = tmp_path / "vault"
    (vault / "universita").mkdir(parents=True)
    (vault / "progetti").mkdir(parents=True)
    (vault / "relazioni").mkdir(parents=True)
    (vault / "preferenze").mkdir(parents=True)

    (vault / "universita" / "biologia.md").write_text(
        "# Biologia Molecolare\n"
        "Appunti sulla sintesi proteica, trascrizione RNA polimerasi e ribosomi.\n\n"
        "## Ciclo di Krebs\n"
        "Il ciclo dell'acido citrico avviene nella matrice mitocondriale e produce NADH e FADH2.\n",
        encoding="utf-8",
    )

    (vault / "progetti" / "octavia_roadmap.md").write_text(
        "# Progetto O.C.T.A.V.I.A.\n"
        "Architettura Python con PyQt6, Gemini Live e ricerca semantica RAG locale.\n\n"
        "## Modulo S.T.R.A.T.O.S.\n"
        "Motore scacchistico integrato con analisi blunder PGN e suggerimenti tattici.\n",
        encoding="utf-8",
    )

    (vault / "relazioni" / "contatti.json").write_text(
        json.dumps(
            {
                "marco": {"value": "Compagno di laboratorio di biochimica a Napoli"},
                "elena": {"value": "Amica appassionata di fotografia analogica e viaggi in Giappone"},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    long_term = tmp_path / "long_term.json"
    long_term.write_text(
        json.dumps(
            {
                "identity": {
                    "name": {"value": "Romano", "updated": "2026-10-01"},
                    "city": {"value": "Napoli", "updated": "2026-10-01"},
                },
                "preferences": {
                    "favorite_band": {"value": "AC/DC", "updated": "2026-10-20"},
                    "favorite_food": {"value": "spaghetti bolognese", "updated": "2026-10-15"},
                },
                "notes": {
                    "simracing_rig": {"value": "Volante Direct Drive configurato per Assetto Corsa", "updated": "2026-10-22"},
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    cache_dir = tmp_path / ".vector_cache"
    return {
        "vault": vault,
        "long_term": long_term,
        "cache_dir": cache_dir,
    }


def test_offline_bm25_indexing_metadata_and_retrieval(sample_knowledge_base):
    idx = SemanticIndex(
        vault_dir=sample_knowledge_base["vault"],
        long_term_path=sample_knowledge_base["long_term"],
        cache_dir=sample_knowledge_base["cache_dir"],
        embedding_backend="none",
    )
    stats = idx.sync()
    assert stats["indexed_files"] == 4
    assert stats["total_chunks"] >= 8
    assert (sample_knowledge_base["cache_dir"] / "index_cache.json").exists()

    # Query 1: biologia / mitocondri -> deve recuperare il chunk del Ciclo di Krebs
    bio_hits = idx.search("ciclo di krebs mitocondriale NADH", top_k=3)
    assert bio_hits, "Atteso almeno un risultato pertinente per Biologia"
    top_bio = bio_hits[0].chunk
    assert "krebs" in top_bio.text.lower() or "mitocondriale" in top_bio.text.lower()
    assert top_bio.category == "universita"
    assert top_bio.file_path.endswith("biologia.md")
    assert top_bio.last_modified > 0

    # Query 2: musica / sinonimi italiani -> deve recuperare AC/DC da long_term.json
    music_hits = idx.search("qual è il mio gruppo musicale preferito", top_k=3)
    assert any("AC/DC" in h.chunk.text for h in music_hits)

    # Query 3: contatti JSON del vault -> deve recuperare Elena
    friend_hits = idx.search("chi ama la fotografia analogica in Giappone", top_k=2)
    assert friend_hits and "elena" in friend_hits[0].chunk.text.lower()
    assert friend_hits[0].chunk.category == "relazioni"


def test_hybrid_dense_embedding_search_and_cache(sample_knowledge_base):
    """Verifica ricerca ibrida con vettori densi (anche senza sovrapposizione lessicale)."""
    embed_calls: list[int] = []

    def fake_embed(texts: list[str]) -> list[list[float]]:
        embed_calls.append(len(texts))
        out: list[list[float]] = []
        for t in texts:
            low = t.lower()
            # Spazio vettoriale 3D sintetico: [biologia, musica/rock, simracing]
            v_bio = 1.0 if any(k in low for k in ("krebs", "ribosomi", "mitocondri", "cellula", "metabolismo")) else 0.0
            v_mus = 1.0 if any(k in low for k in ("ac/dc", "melodia", "rock", "chitarra")) else 0.0
            v_sim = 1.0 if any(k in low for k in ("volante", "assetto", "corsa", "guida")) else 0.0
            if v_bio == v_mus == v_sim == 0.0:
                out.append([0.1, 0.1, 0.1])
            else:
                out.append([v_bio, v_mus, v_sim])
        return out

    idx = SemanticIndex(
        vault_dir=sample_knowledge_base["vault"],
        long_term_path=sample_knowledge_base["long_term"],
        cache_dir=sample_knowledge_base["cache_dir"],
        embedding_backend="auto",
        embed_fn=fake_embed,
    )
    idx.sync()
    assert len(embed_calls) == 4  # 4 file indicizzati

    # Query senza alcuna parola esatta in comune con "AC/DC" ("melodia rock chitarra")
    hits = idx.search("melodia rock chitarra", top_k=3)
    assert hits, "La ricerca ibrida vettoriale deve trovare il match semantico"
    assert "AC/DC" in hits[0].chunk.text
    assert hits[0].vector_score > 0.9


def test_incremental_sync_reindexes_only_modified_files(sample_knowledge_base):
    embed_calls = 0

    def counting_embed(texts: list[str]) -> list[list[float]]:
        nonlocal embed_calls
        embed_calls += 1
        return [[1.0, 0.0] for _ in texts]

    idx = SemanticIndex(
        vault_dir=sample_knowledge_base["vault"],
        long_term_path=sample_knowledge_base["long_term"],
        cache_dir=sample_knowledge_base["cache_dir"],
        embed_fn=counting_embed,
    )
    first = idx.sync()
    assert first["indexed_files"] == 4
    assert first["skipped_files"] == 0
    calls_after_first = embed_calls

    # Riavvio simulato con una nuova istanza SemanticIndex che carica la cache da disco
    idx2 = SemanticIndex(
        vault_dir=sample_knowledge_base["vault"],
        long_term_path=sample_knowledge_base["long_term"],
        cache_dir=sample_knowledge_base["cache_dir"],
        embed_fn=counting_embed,
    )
    second = idx2.sync()
    assert second["indexed_files"] == 0
    assert second["skipped_files"] == 4
    assert embed_calls == calls_after_first  # Nessun nuovo calcolo embedding!

    # Modifica di UN SOLO file
    bio_file = sample_knowledge_base["vault"] / "universita" / "biologia.md"
    old_mtime = bio_file.stat().st_mtime
    bio_file.write_text(
        "# Biologia Molecolare\nNuova sezione sulla fotosintesi clorofilliana nei tilacoidi.\n",
        encoding="utf-8",
    )
    os.utime(bio_file, (old_mtime + 10.0, old_mtime + 10.0))

    third = idx2.sync()
    assert third["indexed_files"] == 1
    assert third["skipped_files"] == 3
    assert embed_calls == calls_after_first + 1

    hits = idx2.search("fotosintesi tilacoidi", top_k=2)
    assert hits and "tilacoidi" in hits[0].chunk.text.lower()

    # Eliminazione di un file -> chunk rimossi
    (sample_knowledge_base["vault"] / "relazioni" / "contatti.json").unlink()
    fourth = idx2.sync()
    assert fourth["removed_files"] == 1
    remaining_hits = idx2.search("fotografia analogica Giappone", top_k=5)
    assert all("contatti.json" not in h.chunk.file_path for h in remaining_hits)
    assert all("elena" not in h.chunk.text.lower() for h in remaining_hits)


def test_memory_manager_and_prompt_builder_integration(sample_knowledge_base, monkeypatch):
    idx = SemanticIndex(
        vault_dir=sample_knowledge_base["vault"],
        long_term_path=sample_knowledge_base["long_term"],
        cache_dir=sample_knowledge_base["cache_dir"],
        embedding_backend="none",
    )

    # 1. format_identity_for_prompt include SOLO l'identità essenziale, non preferenze/note complete
    fake_memory = json.loads(sample_knowledge_base["long_term"].read_text(encoding="utf-8"))
    id_block = format_identity_for_prompt(fake_memory)
    assert "Romano" in id_block
    assert "Napoli" in id_block
    assert "spaghetti bolognese" not in id_block
    assert "Assetto Corsa" not in id_block

    # 2. retrieve_relevant_context via memory_manager e PromptBuilder
    ctx = retrieve_relevant_context("volante Direct Drive Assetto Corsa", top_k=2, index=idx)
    assert "Assetto Corsa" in ctx
    assert "Ciclo di Krebs" not in ctx

    pb = PromptBuilder(assistant_name="Octavia", semantic_index=idx)
    pb_ctx = pb.retrieve_relevant_context("motore scacchistico PGN blunder", top_k=2)
    assert "S.T.R.A.T.O.S." in pb_ctx

    # 3. PromptBuilder.build_config mantiene fissa solo l'identità + inietta solo i frammenti pertinenti alla query
    import core.prompt_builder as pb_mod

    monkeypatch.setattr(pb_mod, "load_memory", lambda: fake_memory)
    cfg = pb.build_config(
        tool_declarations=[],
        enhanced_live=False,
        tuned_live=False,
        query="parlami del ciclo di Krebs mitocondriale",
        top_k=2,
    )
    sys_inst = cfg.system_instruction
    assert "Romano" in sys_inst
    assert "Ciclo di Krebs" in sys_inst
    assert "spaghetti bolognese" not in sys_inst
