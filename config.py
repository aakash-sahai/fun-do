from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "math_truth_or_dare.db"
SCHEMA_PATH = ROOT / "database" / "schema.sql"
HOST = "127.0.0.1"
PORT = 5006
