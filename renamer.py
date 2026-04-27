"""Logica de renomeacao de arquivos com sanitizacao para Windows."""

import re
import uuid
from pathlib import Path

import config


def _sanitize_filename(name: str) -> str:
    """Sanitiza um nome de arquivo para compatibilidade com Windows."""
    # Remove caracteres proibidos
    for char in config.WINDOWS_FORBIDDEN_CHARS:
        name = name.replace(char, " ")
    # Remove caracteres de controle (0-31)
    name = re.sub(r"[\x00-\x1f]", "", name)
    # Colapsa espacos e underscores multiplos
    name = re.sub(r"[\s_]+", " ", name)
    # Remove pontos e espacos no inicio e fim
    name = name.strip(". ")
    # Limita tamanho
    if len(name) > config.MAX_FILENAME_LENGTH:
        name = name[: config.MAX_FILENAME_LENGTH].rsplit(" ", 1)[0].strip(". ")
    return name


def _resolve_collision(target_path: Path) -> Path:
    """Resolve colisao de nomes adicionando sufixo numerico."""
    if not target_path.exists():
        return target_path

    stem = target_path.stem
    ext = target_path.suffix
    parent = target_path.parent

    for i in range(2, 100):
        candidate = parent / f"{stem} ({i}){ext}"
        if not candidate.exists():
            return candidate

    # Fallback: adiciona UUID curto
    short_id = uuid.uuid4().hex[:6]
    return parent / f"{stem} ({short_id}){ext}"


def rename_file(file_path: Path, suggested_name: str) -> Path:
    """Renomeia um arquivo com o nome sugerido, sanitizado e sem colisao.

    Args:
        file_path: Caminho completo do arquivo original.
        suggested_name: Nome sugerido pela IA (sem extensao).

    Returns:
        Novo caminho do arquivo apos renomeacao.

    Raises:
        PermissionError: Se o arquivo estiver em uso ou sem permissao.
        OSError: Para outros erros do sistema.
    """
    file_path = Path(file_path)
    original_ext = file_path.suffix.lower()

    # Sanitiza o nome sugerido
    clean_name = _sanitize_filename(suggested_name)
    if not clean_name:
        clean_name = file_path.stem  # Fallback para nome original

    # Monta o novo caminho
    new_filename = f"{clean_name}{original_ext}"
    new_path = file_path.parent / new_filename

    # Verifica se o nome eh o mesmo (nao precisa renomear)
    if new_path == file_path:
        return file_path

    # Resolve colisoes
    new_path = _resolve_collision(new_path)

    # Renomeia
    file_path.rename(new_path)
    return new_path
