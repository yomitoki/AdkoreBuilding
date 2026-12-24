"""Persistent locations for recordings and other large generated files."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Optional

from .repository import default_user_dir, read_json, write_json_atomic


OUTPUT_SUBDIRECTORIES = {
    "command": "command_recordings",
    "video": "video_recordings",
    "capture": "captures",
}


def format_size(value: int) -> str:
    amount = float(max(0, value))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if amount < 1024.0 or unit == "TB":
            return "{:.1f} {}".format(amount, unit) if unit in ("GB", "TB") else "{:.0f} {}".format(amount, unit)
        amount /= 1024.0
    return "{} B".format(value)


class RecordingStorageSettings:
    """Store only a small path setting locally; large files stay elsewhere."""

    def __init__(self, user_dir: Optional[Path] = None) -> None:
        self.user_dir = Path(user_dir) if user_dir else default_user_dir()
        self.path = self.user_dir / "settings.json"
        self.payload: dict = {}
        self.reload()

    def reload(self) -> None:
        self.payload = read_json(
            self.path,
            {"schema_version": 1, "recording_storage_root": None},
        )

    @property
    def root(self) -> Optional[Path]:
        value = str(self.payload.get("recording_storage_root") or "").strip()
        return Path(value) if value else None

    def set_root(self, value: object) -> Path:
        text = os.path.expandvars(str(value or "").strip())
        if not text:
            raise ValueError("録画保存先フォルダを指定してください。")
        root = Path(text).expanduser()
        if not root.is_absolute():
            raise ValueError("録画保存先はドライブ名を含む絶対パスで指定してください。")
        root.mkdir(parents=True, exist_ok=True)
        if not root.is_dir():
            raise ValueError("指定先はフォルダではありません。")
        if not os.access(str(root), os.W_OK):
            raise ValueError("指定先へ書き込む権限がありません。")
        self.payload = dict(self.payload)
        self.payload["schema_version"] = 1
        self.payload["recording_storage_root"] = str(root)
        write_json_atomic(self.path, self.payload)
        self.reload()
        return root

    def output_directory(self, category: str = "command", create: bool = True) -> Path:
        root = self.root
        if root is None:
            raise ValueError("録画保存先が未設定です。データ管理タブで指定してください。")
        key = str(category or "command").strip().lower()
        if key not in OUTPUT_SUBDIRECTORIES:
            raise ValueError("未対応の録画種別です: {}".format(category))
        destination = root / OUTPUT_SUBDIRECTORIES[key]
        if create:
            destination.mkdir(parents=True, exist_ok=True)
        return destination

    def free_bytes(self) -> Optional[int]:
        root = self.root
        if root is None:
            return None
        try:
            if not root.exists():
                return None
            return int(shutil.disk_usage(str(root)).free)
        except OSError:
            return None

    def status_text(self) -> str:
        root = self.root
        if root is None:
            return "未設定：録画開始前に別ドライブ等の保存先を指定してください。"
        free = self.free_bytes()
        free_text = format_size(free) if free is not None else "取得不可"
        return "保存先: {} / 空き容量: {} / コマンド録画: {}".format(
            root,
            free_text,
            root / OUTPUT_SUBDIRECTORIES["command"],
        )

