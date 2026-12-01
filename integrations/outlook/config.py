from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class OutlookConfig:
    mailbox_name: str
    folder_name: str
    folder_parent: str
    email_limit: int = 20

    @classmethod
    def from_env(cls) -> "OutlookConfig":
        try:
            from dotenv import load_dotenv
        except ImportError as exc:
            raise RuntimeError("Instale as dependências com .venv\\Scripts\\python.exe -m pip install -r requirements.txt") from exc
        load_dotenv()
        return cls(
            mailbox_name=os.getenv("OUTLOOK_MAILBOX_NAME", "Caixa centralizadora").strip(),
            folder_name=os.getenv("OUTLOOK_FOLDER_NAME", "B2B").strip(),
            folder_parent=os.getenv("OUTLOOK_FOLDER_PARENT", "Inbox").strip(),
        )

