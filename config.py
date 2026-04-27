"""Configuracoes e constantes do Renomeador de Documentos."""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv


def _get_base_dir() -> Path:
    """Retorna o diretorio base (funciona no .exe e no .py)."""
    if getattr(sys, "frozen", False):
        # Rodando como .exe (PyInstaller)
        return Path(sys.executable).parent
    else:
        # Rodando como script Python
        return Path(__file__).parent


_base_dir = _get_base_dir()

# Carrega .env do diretorio do executavel/script
load_dotenv(_base_dir / ".env")

# API MiniMax
API_KEY = os.getenv("MINIMAX_API_KEY", "")
API_BASE_URL = "https://api.minimax.io/v1"
MODEL_NAME = "MiniMax-M2.7"

# Limites
MAX_CONTENT_CHARS = 12000  # Mais contexto para IA entender melhor
MAX_FILENAME_LENGTH = 150

# Extensoes suportadas
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".pptx", ".xlsx", ".xls"}

# Caracteres proibidos no Windows
WINDOWS_FORBIDDEN_CHARS = '<>:"/\\|?*'

# Titulo da aplicacao
APP_TITLE = "Renomeador de Documentos com IA"
