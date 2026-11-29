from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

DATA_DIR = PROJECT_ROOT / "data"

CHROMA_DB_PATH = DATA_DIR / "chroma_db"
SQLITE_DB_PATH = DATA_DIR / "keyword_search.db"
REPOSITORY_REGISTRY_PATH = DATA_DIR / "repository_registry.db"

REPOSITORIES_DIR = DATA_DIR / "repositories"

DATA_DIR.mkdir(parents=True, exist_ok=True)
REPOSITORIES_DIR.mkdir(parents=True, exist_ok=True)
