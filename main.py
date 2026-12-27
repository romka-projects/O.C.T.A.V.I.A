"""
=============================================================================
                          OCTAVIA AI - AVVIO ASSISTENTE
=============================================================================
Per avviare Octavia:
  - Da terminale: py main.py
  - Oppure doppio clic su: avvia.bat
=============================================================================
"""

import sys
from core.logger import get_logger, install_global_excepthook, setup_logging

setup_logging()
logger = get_logger("core")

from core.engine import main, OctaviaEngine, OctaviaLive
from ui import OctaviaUI

__all__ = ["OctaviaEngine", "OctaviaLive", "OctaviaUI", "main"]

if __name__ == "__main__":
    install_global_excepthook(logger)
    logger.info("Avvio O.C.T.A.V.I.A. tramite main.py")
    try:
        main()
    except KeyboardInterrupt:
        logger.info("Arresto manuale richiesto dall'utente.")
    except Exception:
        logger.critical("Errore fatale durante l'esecuzione di O.C.T.A.V.I.A.", exc_info=True)
        sys.exit(1)