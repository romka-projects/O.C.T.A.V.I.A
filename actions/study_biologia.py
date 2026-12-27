"""Action Studio Biologia per Octavia.
Integra StudyBiologiaManager con il ToolDispatcher e le capacità di interazione vocale e visiva di Octavia.
"""

from __future__ import annotations

from core.study_biologia import StudyBiologiaManager


def study_biologia_action(parameters: dict, player=None) -> str:
    azione = parameters.get("azione") or parameters.get("action", "")
    argomento = parameters.get("argomento") or parameters.get("topic", "")
    manager = StudyBiologiaManager(ui=player)
    return manager.process_command(azione=azione, argomento=argomento)


TOOL = {
    "name": "study_biologia",
    "description": (
        "Gestisce lo studio e il ripasso di biologia, biochimica e biologia molecolare. "
        "Consente di lanciare quiz interattivi a risposta multipla su schermo con grading automatico ('quiz'), "
        "aprire spiegazioni semplificate con la tecnica di Feynman nel pannello dell'assistente ('feynman'), "
        "oppure mostrare schemi logici e sinottici su componenti e fasi sequenziali ('schema'). "
        "Usa questo strumento quando Romano chiede un quiz, una spiegazione in stile Feynman o uno schema riassuntivo."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "azione": {
                "type": "STRING",
                "description": (
                    "L'azione didattica da eseguire: "
                    "'quiz' (avvia quiz interattivo a schermo), "
                    "'feynman' (mostra spiegazione semplificata secondo la tecnica di Feynman), "
                    "'schema' (mostra schema sinottico-strutturato nel pannello)."
                ),
            },
            "argomento": {
                "type": "STRING",
                "description": "L'argomento biologico o biochimico oggetto dello studio (es. 'Glicolisi', 'Replicazione DNA', 'Fosforilazione ossidativa', 'Ciclo cellulare').",
            },
        },
        "required": ["azione", "argomento"],
    },
    "handler": study_biologia_action,
}
