"""偏好隐私协议正文的读取。"""

from __future__ import annotations

from pathlib import Path

#: 协议版本必须在正文与接口回显中逐字一致。
PROTOCOL_VERSION = "1.0"


class FilePrivacyProtocolStore:
    """从 Markdown 正文读取当前协议版本与内容。"""

    def __init__(self, path: str | Path, *, version: str = PROTOCOL_VERSION) -> None:
        self.path = Path(path)
        self.version = version

    def detail(self) -> dict:
        doc_md = None
        doc_error = ""
        try:
            doc_md = self.path.read_text(encoding="utf-8")
        except OSError as e:
            doc_error = f"{type(e).__name__}: {e}"
        return {
            "protocol_id": "preference-privacy",
            "version": self.version,
            "doc_path": str(self.path),
            "doc_md": doc_md,
            "doc_error": doc_error,
        }
