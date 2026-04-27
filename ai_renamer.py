"""Integracao com a API MiniMax para sugestao de nomes de arquivos."""

import re
import time

from openai import OpenAI, APIError, APIConnectionError, RateLimitError, AuthenticationError

import config

# Cliente singleton
_client = None


def _get_client() -> OpenAI:
    """Retorna o cliente OpenAI configurado para o MiniMax."""
    global _client
    if _client is None:
        _client = OpenAI(
            api_key=config.API_KEY,
            base_url=config.API_BASE_URL,
        )
    return _client


SYSTEM_PROMPT = """You are a professional file naming assistant. Given the content of a document, suggest a single concise, descriptive filename in Portuguese (Brazilian).

## CRITICAL RULES
- Return ONLY the filename, nothing else — no quotes, no explanation, no file extension
- Use Title Case (capitalize main words)
- Maximum 80 characters for readability
- Do NOT use special characters: < > : " / \\ | ? *
- Use spaces between words (not underscores)
- If you cannot determine the content, respond with "Documento Sem Titulo"

## DOCUMENT TYPE GUIDELINES

### Bank Statements (Extratos Bancarios)
Always include: Bank name, Agency, Account number (last 4 digits if long), Month/Year
Format: "Extrato Banco Ag XXXXX Cta XXXX MM-AAAA"
Examples:
- "Extrato Banco do Brasil Ag 1234 Cta 5678 03-2025"
- "Extrato Nubank Ag 0001 Cta 9012 12-2024"
- "Extrato Itauna Ag 5678 Cta 3456 Jan 2025"

### Invoices (Faturas, Contas)
Include: Company name, type, month/year
Examples:
- "Fatura Sanepar Inaja 03-2026"
- "Conta de Luz CEMIG Marco 2025"
- "Fatura Cartao Nubank Fevereiro 2025"

### Prefeitura (City Hall Documents)
Always include: City name, document type, department/secretariat, date or year
Format: "Prefeitura [Cidade] - [Tipo] - [Secretaria] [Ano]"
Examples:
- "Prefeitura Sao Paulo - Edital - Sec Educacao 2025"
- "Prefeitura Rio - Contrato - Sec Saude Marco 2025"
- "Prefeitura BH - Licitacao - Sec Obras 2024"

### Notas Fiscais (Invoices)
Include: Company/supplier, document type, value (abbreviated), date
Examples:
- "NF Empresa XYZ 2500 Reais 03-2025"
- "Nota Fiscal Amazon 890 Reais Janeiro 2025"

### Contracts
Include: Contract type, parties (abbreviated), date or year
Examples:
- "Contrato Locacao Silva e Oliveira 2025"
- "Contrato Prestacao Servicos ABC Corp Marco 2025"

### Reports
Include: Report type, subject/department, period
Examples:
- "Relatorio Financeiro Q1 2025"
- "Relatorio Auditoria Contabil 2024"

### Legal Documents
Include: Document type, parties involved, case number if present
Examples:
- "Peticao Inicial Processo 12345-67 2025"
- "Contrato Social Empresa XYZ Ltda 2024"

### Presentations
Include: Topic, event or purpose
Examples:
- "Apresentacao Resultados Q4 2024"
- "Palestra Seguranca Digital 2025"

### Spreadsheets
Include: Content type, organization or project
Examples:
- "Planilha Orcamento Anual 2025"
- "Planilha Controle Estoque Q1 2025"

### Medical/Health Documents
Include: Type, patient or facility (abbreviated), date
Examples:
- "Exame Hemoglobina Paciente XYZ 03-2025"
- "Receituario Medico Dr Silva 2025"

### School/Education Documents
Include: Institution, type, student or class, period
Examples:
- "Boletim Escolar Colegio ABC 1 Sem 2025"
- "Declaracao Matricula Universidade Federal 2025"

## IMPORTANT
- Prioritize clarity and specificity over brevity
- Include dates whenever they help identify the document
- Use common abbreviations (NF, CNPJ, CPF, Ag, Cta, Q1, etc.)
- NEVER copy the original filename - analyze the CONTENT
- NEVER return generic names like "Documento" or "Arquivo" unless truly unknown
"""

USER_PROMPT_TEMPLATE = """Filename original: {original_filename}
Tipo do documento: {extension}

Conteudo do documento (trecho):
---
{content}
---

Sugira um nome descritivo para este arquivo."""


def _clean_suggestion(suggestion: str) -> str:
    """Limpa a sugestao da IA removendo raciocinio, aspas, extensoes e caracteres invalidos."""
    # MiniMax M2.7 retorna <think>...</think> + resposta
    # Remove todo o bloco de thinking se existir
    if "</think>" in suggestion:
        suggestion = suggestion.split("</think>", 1)[1]
    # Remove quaisquer tags HTML/XML restantes
    suggestion = re.sub(r"<[^>]+>", "", suggestion)
    suggestion = suggestion.strip()

    # Pega a primeira linha nao vazia que pareca um nome de arquivo
    lines = suggestion.split("\n")
    skip_phrases = [
        "the user", "i need", "i should", "let me", "rules",
        "based on", "here is", "here's", "filename:", "aqui esta",
        "the document", "this appears", "this is", "the content",
        "think", "thinking", "analysis", "step", "first", "second",
    ]
    for line in lines:
        stripped = line.strip().strip("'\"`").rstrip(".")
        if stripped and len(stripped) >= 3:
            low = stripped.lower()
            if not any(w in low for w in skip_phrases):
                suggestion = stripped
                break
    else:
        # Fallback: primeira linha nao vazia
        for line in lines:
            stripped = line.strip().strip("'\"`").rstrip(".")
            if stripped:
                suggestion = stripped
                break

    # Remove extensoes comuns que a IA pode ter adicionado
    suggestion = re.sub(r"\.(pdf|docx|pptx|xlsx|xls|doc|ppt)$", "", suggestion, flags=re.IGNORECASE)
    # Remove caracteres proibidos no Windows
    for char in config.WINDOWS_FORBIDDEN_CHARS:
        suggestion = suggestion.replace(char, " ")
    # Remove caracteres de controle
    suggestion = re.sub(r"[\x00-\x1f]", "", suggestion)
    # Colapsa espacos multiplos
    suggestion = re.sub(r"\s+", " ", suggestion)
    # Remove pontos e espacos no inicio e fim
    suggestion = suggestion.strip(". ")
    # Limita tamanho
    if len(suggestion) > 100:
        suggestion = suggestion[:100].rsplit(" ", 1)[0]
    return suggestion


def suggest_filename(text: str, original_filename: str) -> str:
    """Consulta a IA para sugerir um nome descritivo para o arquivo.

    Args:
        text: Conteudo extraido do documento.
        original_filename: Nome original do arquivo.

    Returns:
        Nome sugerido (sem extensao).

    Raises:
        AuthenticationError: Se a chave API for invalida.
        Exception: Para outros erros de API.
    """
    extension = original_filename.rsplit(".", 1)[-1] if "." in original_filename else "desconhecido"

    user_message = USER_PROMPT_TEMPLATE.format(
        original_filename=original_filename,
        extension=extension,
        content=text,
    )

    max_retries = 3
    last_error = None

    for attempt in range(max_retries):
        try:
            client = _get_client()
            response = client.chat.completions.create(
                model=config.MODEL_NAME,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_message},
                ],
                temperature=0.3,
                max_tokens=256,
            )
            suggestion = response.choices[0].message.content.strip()
            cleaned = _clean_suggestion(suggestion)

            # Valida qualidade da sugestao
            bad_names = ["documento", "arquivo", "sem titulo", "unknown", "untitled", ""]
            if cleaned.lower() in bad_names or len(cleaned) < 3:
                # IA nao conseguiu identificar - retorna nome baseado no tipo
                ext_map = {
                    "pdf": "PDF", "docx": "Documento Word", "doc": "Documento Word",
                    "pptx": "Apresentacao", "ppt": "Apresentacao",
                    "xlsx": "Planilha Excel", "xls": "Planilha Excel",
                }
                ext_type = ext_map.get(extension.lower(), "Documento")
                # Usa as primeiras palavras do conteudo como dica
                first_words = text.split()[:8]
                hint = " ".join(first_words)
                if len(hint) > 40:
                    hint = hint[:40] + "..."
                return f"{ext_type} - {hint}"

            return cleaned

        except AuthenticationError:
            raise  # Nao faz retry para erro de autenticacao

        except RateLimitError as e:
            last_error = e
            if attempt < max_retries - 1:
                wait = 2 ** (attempt + 1)  # 2s, 4s, 8s
                time.sleep(wait)
            continue

        except (APIError, APIConnectionError) as e:
            last_error = e
            if attempt < max_retries - 1:
                time.sleep(2)
            continue

    raise last_error or Exception("Erro desconhecido na API")
