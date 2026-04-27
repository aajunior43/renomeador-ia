"""Ponto de entrada do Renomeador de Documentos com IA."""

import sys
from tkinter import messagebox

from gui import create_app


def main():
    try:
        root = create_app()
        root.mainloop()
    except Exception as e:
        messagebox.showerror(
            "Erro inesperado",
            f"Ocorreu um erro inesperado:\n\n{e}\n\n"
            "Verifique se todas as dependencias estao instaladas:\n"
            "pip install -r requirements.txt",
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
