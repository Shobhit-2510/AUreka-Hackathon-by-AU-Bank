"""AUra backend FastAPI package."""

from pathlib import Path
import sys

INGESTION_DIR = Path(__file__).resolve().parents[1] / "ingestion"
if str(INGESTION_DIR) not in sys.path:
    sys.path.insert(0, str(INGESTION_DIR))
