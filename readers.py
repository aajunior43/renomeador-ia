"""Extracao de texto de documentos (PDF, DOCX, PPTX, XLSX)."""

from pathlib import Path

import config


class DocumentReadError(Exception):
    """Erro ao ler um documento."""

    def __init__(self, filename: str, reason: str):
        self.filename = filename
        self.reason = reason
        super().__init__(f"{filename}: {reason}")


def _smart_truncate(text: str, limit: int = config.MAX_CONTENT_CHARS) -> str:
    """Trunca o texto no limite, tentando cortar no fim de uma frase."""
    if len(text) <= limit:
        return text
    truncated = text[:limit]
    # Tenta estender ate o proximo ponto ou quebra de linha (ate 200 chars extras)
    extension_zone = text[limit : limit + 200]
    for i, char in enumerate(extension_zone):
        if char in (".", "\n"):
            return text[: limit + i + 1]
    return truncated


def _read_pdf(file_path: Path) -> str:
    """Extrai texto de um PDF usando pdfplumber, com fallback para OCR."""
    try:
        import pdfplumber
    except ImportError:
        raise DocumentReadError(file_path.name, "Biblioteca pdfplumber nao instalada")

    try:
        parts = []
        total_chars = 0
        with pdfplumber.open(str(file_path)) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    parts.append(page_text)
                    total_chars += len(page_text)
        text = "\n".join(parts)
        if text.strip() and len(text.strip()) >= 50:
            return _smart_truncate(text, config.MAX_CONTENT_CHARS)
    except DocumentReadError:
        raise
    except Exception as e:
        pass  # Cai no OCR

    # Sem texto extraivel ou texto insuficiente -> tenta OCR
    return _read_pdf_ocr(file_path)


def _read_pdf_ocr(file_path: Path) -> str:
    """Extrai texto de PDF escaneado usando OCR (pytesseract + pdf2image)."""
    # Configura caminho do Tesseract no Windows
    tesseract_path = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    try:
        import pytesseract
        from pdf2image import convert_from_path
        from PIL import Image
        import io
    except ImportError:
        raise DocumentReadError(
            file_path.name,
            "Bibliotecas pytesseract/pdf2image nao instaladas (necessario para OCR em PDF escaneado)",
        )

    # Verifica se o executavel do Tesseract existe
    if Path(tesseract_path).exists():
        pytesseract.pytesseract.tesseract_cmd = tesseract_path

    try:
        # Conta total de paginas
        from pdf2image.pdf2image import pdfinfo_from_path
        pdf_info = pdfinfo_from_path(str(file_path))
        total_pages = pdf_info["Pages"]

        # Processa TODAS as paginas (sem limite)
        # DPI 300 para boa qualidade
        images = convert_from_path(str(file_path), dpi=300)

        parts = []
        total_chars = 0

        for i, img in enumerate(images):
            # Preprocessa imagem para melhorar OCR
            # Converte para escala de cinza e aumenta contraste
            img = img.convert("L")  # Grayscale
            # Aumenta resolução para melhor OCR
            img = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)

            # OCR com configurações otimizadas para documentos
            custom_config = r"--oem 3 --psm 6 -l por+eng"
            page_text = pytesseract.image_to_string(img, config=custom_config)

            if page_text.strip():
                # Limpa texto OCR (remove caracteres estranhos de artefatos)
                lines = page_text.split("\n")
                cleaned_lines = []
                for line in lines:
                    line = line.strip()
                    # Mantem linhas com pelo menos 3 caracteres alfanuméricos
                    alnum_count = sum(1 for c in line if c.isalnum())
                    if alnum_count >= 3 and len(line) > 2:
                        cleaned_lines.append(line)
                cleaned_text = "\n".join(cleaned_lines)

                if cleaned_text.strip():
                    parts.append(cleaned_text)
                    total_chars += len(cleaned_text)

        text = "\n".join(parts)
        if not text.strip():
            raise DocumentReadError(
                file_path.name,
                "PDF escaneado sem texto reconhecido pelo OCR. Verifique se o documento e legivel.",
            )
        return _smart_truncate(text, config.MAX_CONTENT_CHARS)
    except DocumentReadError:
        raise
    except Exception as e:
        raise DocumentReadError(file_path.name, f"Erro ao processar OCR no PDF: {e}")


def _read_docx(file_path: Path) -> str:
    """Extrai texto de um DOCX usando python-docx."""
    try:
        from docx import Document
    except ImportError:
        raise DocumentReadError(file_path.name, "Biblioteca python-docx nao instalada")

    try:
        doc = Document(str(file_path))
        parts = []

        # Metadados (titulo e assunto)
        props = doc.core_properties
        if props.title:
            parts.append(f"Titulo: {props.title}")
        if props.subject:
            parts.append(f"Assunto: {props.subject}")

        # Paragrafos
        for para in doc.paragraphs:
            if para.text.strip():
                parts.append(para.text)

        text = "\n".join(parts)
        if not text.strip():
            raise DocumentReadError(file_path.name, "Documento DOCX sem conteudo de texto")
        return _smart_truncate(text)
    except DocumentReadError:
        raise
    except Exception as e:
        raise DocumentReadError(file_path.name, f"Erro ao ler DOCX: {e}")


def _read_pptx(file_path: Path) -> str:
    """Extrai texto de um PPTX usando python-pptx."""
    try:
        from pptx import Presentation
    except ImportError:
        raise DocumentReadError(file_path.name, "Biblioteca python-pptx nao instalada")

    try:
        prs = Presentation(str(file_path))
        parts = []

        for i, slide in enumerate(prs.slides, 1):
            slide_texts = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    for paragraph in shape.text_frame.paragraphs:
                        if paragraph.text.strip():
                            slide_texts.append(paragraph.text)
            if slide_texts:
                parts.append(f"--- Slide {i} ---")
                parts.extend(slide_texts)

        text = "\n".join(parts)
        if not text.strip():
            raise DocumentReadError(file_path.name, "Apresentacao PPTX sem conteudo de texto")
        return _smart_truncate(text)
    except DocumentReadError:
        raise
    except Exception as e:
        raise DocumentReadError(file_path.name, f"Erro ao ler PPTX: {e}")


def _read_excel(file_path: Path) -> str:
    """Extrai texto de um XLSX/XLS usando openpyxl."""
    try:
        import openpyxl
    except ImportError:
        raise DocumentReadError(file_path.name, "Biblioteca openpyxl nao instalada")

    try:
        wb = openpyxl.load_workbook(str(file_path), read_only=True, data_only=True)
        parts = []
        sheets_to_read = list(wb.sheetnames)[:3]

        for sheet_name in sheets_to_read:
            ws = wb[sheet_name]
            parts.append(f"--- Planilha: {sheet_name} ---")
            row_count = 0
            for row in ws.iter_rows(max_row=50, values_only=True):
                cells = [str(c) if c is not None else "" for c in row]
                line = ", ".join(c for c in cells if c)
                if line:
                    parts.append(line)
                row_count += 1

        wb.close()
        text = "\n".join(parts)
        if not text.strip():
            raise DocumentReadError(file_path.name, "Planilha sem conteudo de texto")
        return _smart_truncate(text)
    except DocumentReadError:
        raise
    except Exception as e:
        # Fallback para .xls (openpyxl nao suporta formato legado)
        if file_path.suffix.lower() == ".xls":
            raise DocumentReadError(
                file_path.name,
                "Formato .xls legado nao suportado. Converta para .xlsx.",
            )
        raise DocumentReadError(file_path.name, f"Erro ao ler Excel: {e}")


# Mapa de leitores por extensao
_READERS = {
    ".pdf": _read_pdf,
    ".docx": _read_docx,
    ".pptx": _read_pptx,
    ".xlsx": _read_excel,
    ".xls": _read_excel,
}


def extract_text(file_path: Path) -> str:
    """Extrai texto de um documento suportado.

    Args:
        file_path: Caminho do arquivo.

    Returns:
        Texto extraido e truncado.

    Raises:
        DocumentReadError: Se o arquivo nao puder ser lido.
    """
    file_path = Path(file_path)

    if not file_path.exists():
        raise DocumentReadError(file_path.name, "Arquivo nao encontrado")

    ext = file_path.suffix.lower()
    reader = _READERS.get(ext)

    if reader is None:
        raise DocumentReadError(
            file_path.name, f"Formato '{ext}' nao suportado"
        )

    return reader(file_path)
