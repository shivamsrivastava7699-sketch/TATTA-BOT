import ast
import asyncio
import importlib.metadata
import json
import logging
import os
import pwd
import re
import resource
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import psutil
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    FSInputFile,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

# ==============================================================================
# CONFIGURATION & PERSISTENT PATHS
# ==============================================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "9222711694:AAGMmJKwMdmAFIpN4DyvyzrpyS6NvK-gARU").strip()
OWNER_ID_RAW = os.getenv("OWNER_ID", "8919358658").strip()

if not BOT_TOKEN:
    raise RuntimeError("Missing required environment variable: BOT_TOKEN")
if not OWNER_ID_RAW or not OWNER_ID_RAW.isdigit():
    raise RuntimeError("Missing or invalid required environment variable: OWNER_ID")

OWNER_ID = int(OWNER_ID_RAW)

DATA_DIR = Path(os.getenv("DATA_DIR", "/app/data")).resolve()
DB_PATH = DATA_DIR / "aghori_hosting.db"
SCRIPTS_DIR = DATA_DIR / "scripts"
VENVS_DIR = DATA_DIR / "venvs"
PIP_CACHE_DIR = DATA_DIR / "pip_cache"
DOCKERFILES_DIR = DATA_DIR / "dockerfiles"
LOGS_DIR = DATA_DIR / "logs"
ASSETS_DIR = DATA_DIR / "assets"

MAX_SCRIPTS = int(os.getenv("MAX_SCRIPTS", "25"))
MAX_CONCURRENT_PROCESSES = int(os.getenv("MAX_CONCURRENT_PROCESSES", "15"))
MAX_FILE_BYTES = int(os.getenv("MAX_FILE_BYTES", str(5 * 1024 * 1024)))
CHILD_RAM_LIMIT_MB = int(os.getenv("CHILD_RAM_LIMIT_MB", "384"))
CHILD_CPU_SECONDS_SOFT = int(os.getenv("CHILD_CPU_SECONDS_SOFT", "86400"))
CHILD_MAX_PROCS = int(os.getenv("CHILD_MAX_PROCS", "32"))
CHILD_MAX_FILE_SIZE_MB = int(os.getenv("CHILD_MAX_FILE_SIZE_MB", "100"))
CHILD_RUN_USER = os.getenv("CHILD_RUN_USER", "sandboxuser").strip()

for directory in (
    DATA_DIR,
    SCRIPTS_DIR,
    VENVS_DIR,
    PIP_CACHE_DIR,
    DOCKERFILES_DIR,
    LOGS_DIR,
    ASSETS_DIR,
):
    directory.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOGS_DIR / "panel_system.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("AGHORI_HOSTING")

# ==============================================================================
# BOLD UNICODE REPLY KEYBOARD LABELS (2 BUTTONS PER ROW)
# ==============================================================================

BTN_UPLOAD_FILE = "📤 𝐔𝐩𝐥𝐨𝐚𝐝 𝐅𝐢𝐥𝐞"
BTN_UPLOAD_REQ = "📤 𝐔𝐩𝐥𝐨𝐚𝐝 𝐑𝐞𝐪𝐮𝐢𝐫𝐞𝐦𝐞𝐧𝐭𝐬"
BTN_ALL_REQ = "📁 𝐀𝐥𝐥 𝐑𝐞𝐪𝐮𝐢𝐫𝐞𝐦𝐞𝐧𝐭𝐬"
BTN_REMOVE_FILE = "♻️ 𝐑𝐞𝐦𝐨𝐯𝐞 𝐅𝐢𝐥𝐞"
BTN_UPLOAD_DOCKER = "🐳 𝐔𝐩𝐥𝐨𝐚𝐝 𝐃𝐨𝐜𝐤𝐞𝐫𝐟𝐢𝐥𝐞"
BTN_DOCKER_MODULES = "🐳 𝐃𝐨𝐜𝐤𝐞𝐫 𝐌𝐨𝐝𝐮𝐥𝐞𝐬"
BTN_BOT_STATUS = "📊 𝐁𝐨𝐭 𝐒𝐭𝐚𝐭𝐮𝐬"
BTN_SPEED_TEST = "⚡ 𝐁𝐨𝐭 𝐒𝐩𝐞𝐞𝐝 𝐓𝐞𝐬𝐭"
BTN_BOT_LOGS = "📜 𝐁𝐨𝐭 𝐋𝐨𝐠𝐬"
BTN_ALL_BOT_FILE = "📂 𝐀𝐥𝐥 𝐁𝐨𝐭 𝐅𝐢𝐥𝐞"
BTN_RUN_FILE = "🟢 𝐑𝐮𝐧 𝐅𝐢𝐥𝐞"
BTN_STOP_FILE = "🔴 𝐒𝐭𝐨𝐩 𝐅𝐢𝐥𝐞"
BTN_DELETE_ALL = "🧨 𝐃𝐞𝐥𝐞𝐭𝐞 𝐀𝐥𝐥 𝐅𝐢𝐥𝐞"
BTN_EDIT_PHOTO = "🖼️ 𝐄𝐝𝐢𝐭 𝐏𝐡𝐨𝐭𝐨"
BTN_ALL_ADMIN = "👥 𝐀𝐥𝐥 𝐀𝐝𝐦𝐢𝐧"
BTN_MAIN_MENU = "🏠 𝐌𝐚𝐢𝐧 𝐌𝐞𝐧𝐮"

# ==============================================================================
# IMPORT-TO-PACKAGE MAPPING & STDLIB FILTER
# ==============================================================================

IMPORT_TO_PYPI: Dict[str, str] = {
    "telegram": "python-telegram-bot",
    "aiogram": "aiogram",
    "pyrogram": "pyrogram",
    "telethon": "telethon",
    "pytgcalls": "py-tgcalls",
    "ntgcalls": "ntgcalls",
    "PIL": "Pillow",
    "cv2": "opencv-python-headless",
    "bs4": "beautifulsoup4",
    "dotenv": "python-dotenv",
    "yaml": "PyYAML",
    "Crypto": "pycryptodome",
    "cryptography": "cryptography",
    "sklearn": "scikit-learn",
    "skimage": "scikit-image",
    "dateutil": "python-dateutil",
    "jwt": "PyJWT",
    "jose": "python-jose",
    "magic": "python-magic",
    "socks": "PySocks",
    "tgcrypto": "TgCrypto",
    "uvloop": "uvloop",
    "aiohttp": "aiohttp",
    "httpx": "httpx",
    "requests": "requests",
    "flask": "Flask",
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "sqlalchemy": "SQLAlchemy",
    "pymongo": "pymongo",
    "motor": "motor",
    "redis": "redis",
    "psutil": "psutil",
    "numpy": "numpy",
    "pandas": "pandas",
    "matplotlib": "matplotlib",
    "scipy": "scipy",
    "yt_dlp": "yt-dlp",
    "youtube_dl": "youtube-dl",
    "pydub": "pydub",
    "imageio": "imageio",
    "moviepy": "moviepy",
    "openai": "openai",
    "google": "google-genai",
    "anthropic": "anthropic",
    "pydantic": "pydantic",
    "loguru": "loguru",
    "rich": "rich",
    "colorama": "colorama",
    "apscheduler": "APScheduler",
    "schedule": "schedule",
    "qrcode": "qrcode",
    "pyzbar": "pyzbar",
    "playwright": "playwright",
    "selenium": "selenium",
    "lxml": "lxml",
    "openpyxl": "openpyxl",
    "docx": "python-docx",
    "fitz": "PyMuPDF",
    "pypdf": "pypdf",
    "PyPDF2": "PyPDF2",
    "bcrypt": "bcrypt",
    "passlib": "passlib",
    "nacl": "PyNaCl",
    "discord": "discord.py",
    "tweepy": "tweepy",
    "praw": "praw",
    "instagrapi": "instagrapi",
    "pytz": "pytz",
    "tzlocal": "tzlocal",
    "aiofiles": "aiofiles",
    "aiosqlite": "aiosqlite",
    "asyncpg": "asyncpg",
    "psycopg2": "psycopg2-binary",
    "mysql": "mysql-connector-python",
    "pymysql": "PyMySQL",
    "tortoise": "tortoise-orm",
    "peewee": "peewee",
}

STDLIB_MODULES: Set[str] = set(getattr(sys, "stdlib_module_names", set())) | {
    "__future__",
    "builtins",
    "typing_extensions",
}

# ==============================================================================
# DATABASE LAYER (SQLITE PERSISTENT STORAGE)
# ==============================================================================


class Database:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS admins (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    full_name TEXT,
                    role TEXT NOT NULL DEFAULT 'admin',
                    can_upload INTEGER NOT NULL DEFAULT 1,
                    can_control INTEGER NOT NULL DEFAULT 1,
                    can_delete INTEGER NOT NULL DEFAULT 0,
                    added_by INTEGER NOT NULL,
                    added_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS files (
                    file_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    original_filename TEXT NOT NULL,
                    script_dir TEXT NOT NULL,
                    script_path TEXT NOT NULL,
                    requirements_path TEXT,
                    dockerfile_path TEXT,
                    venv_path TEXT NOT NULL,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    dep_status TEXT NOT NULL DEFAULT 'pending',
                    detected_packages TEXT NOT NULL DEFAULT '[]',
                    desired_state TEXT NOT NULL DEFAULT 'stopped',
                    restart_count INTEGER NOT NULL DEFAULT 0,
                    last_exit_code INTEGER,
                    last_error TEXT,
                    uploaded_by INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS restart_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    details TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (file_id) REFERENCES files(file_id) ON DELETE CASCADE
                );
                """
            )
            now = utc_now_iso()
            conn.execute(
                """
                INSERT OR IGNORE INTO admins
                (user_id, username, full_name, role, can_upload, can_control, can_delete, added_by, added_at)
                VALUES (?, ?, ?, 'owner', 1, 1, 1, ?, ?)
                """,
                (OWNER_ID, "Owner", "Panel Owner", OWNER_ID, now),
            )

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: Optional[str]) -> None:
        with self._connect() as conn:
            if value is None:
                conn.execute("DELETE FROM settings WHERE key = ?", (key,))
            else:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, value),
                )

    def get_admin(self, user_id: int) -> Optional[Dict[str, Any]]:
        if user_id == OWNER_ID:
            return {
                "user_id": OWNER_ID,
                "username": "Owner",
                "full_name": "Panel Owner",
                "role": "owner",
                "can_upload": 1,
                "can_control": 1,
                "can_delete": 1,
            }
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM admins WHERE user_id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def list_admins(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM admins ORDER BY CASE WHEN role='owner' THEN 0 ELSE 1 END, added_at ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def add_admin(
        self,
        user_id: int,
        added_by: int,
        username: str = "",
        full_name: str = "",
        can_upload: int = 1,
        can_control: int = 1,
        can_delete: int = 0,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO admins
                (user_id, username, full_name, role, can_upload, can_control, can_delete, added_by, added_at)
                VALUES (?, ?, ?, 'admin', ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    can_upload = excluded.can_upload,
                    can_control = excluded.can_control,
                    can_delete = excluded.can_delete,
                    added_by = excluded.added_by
                """,
                (user_id, username, full_name, can_upload, can_control, can_delete, added_by, utc_now_iso()),
            )

    def remove_admin(self, user_id: int) -> bool:
        if user_id == OWNER_ID:
            return False
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM admins WHERE user_id = ? AND role != 'owner'", (user_id,))
            return cur.rowcount > 0

    def create_file(self, record: Dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO files (
                    file_id, display_name, original_filename, script_dir, script_path,
                    requirements_path, dockerfile_path, venv_path, file_size, dep_status,
                    detected_packages, desired_state, restart_count, last_exit_code,
                    last_error, uploaded_by, created_at, updated_at
                ) VALUES (
                    :file_id, :display_name, :original_filename, :script_dir, :script_path,
                    :requirements_path, :dockerfile_path, :venv_path, :file_size, :dep_status,
                    :detected_packages, :desired_state, :restart_count, :last_exit_code,
                    :last_error, :uploaded_by, :created_at, :updated_at
                )
                """,
                record,
            )

    def update_file(self, file_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = utc_now_iso()
        cols = ", ".join(f"{k} = :{k}" for k in fields)
        fields["file_id"] = file_id
        with self._connect() as conn:
            conn.execute(f"UPDATE files SET {cols} WHERE file_id = :file_id", fields)

    def get_file(self, file_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM files WHERE file_id = ?", (file_id,)).fetchone()
            return dict(row) if row else None

    def get_file_by_original_name(self, original_filename: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM files WHERE LOWER(original_filename) = LOWER(?) ORDER BY updated_at DESC LIMIT 1",
                (original_filename,),
            ).fetchone()
            return dict(row) if row else None

    def list_files(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM files ORDER BY created_at ASC").fetchall()
            return [dict(r) for r in rows]

    def count_files(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM files").fetchone()
            return int(row["c"]) if row else 0

    def delete_file(self, file_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM files WHERE file_id = ?", (file_id,))

    def delete_all_files(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM files")
            conn.execute("DELETE FROM restart_history")

    def add_history(self, file_id: str, event_type: str, details: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO restart_history (file_id, event_type, details, created_at) VALUES (?, ?, ?, ?)",
                (file_id, event_type, details[:1000], utc_now_iso()),
            )

    def get_history(self, file_id: str, limit: int = 25) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM restart_history WHERE file_id = ? ORDER BY id DESC LIMIT ?",
                (file_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]


# ==============================================================================
# UTILITY FUNCTIONS
# ==============================================================================


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def format_bytes(size: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    idx = 0
    val = float(max(0.0, size))
    while val >= 1024 and idx < len(units) - 1:
        val /= 1024.0
        idx += 1
    return f"{val:.2f} {units[idx]}"


def format_duration(seconds: float) -> str:
    total = int(max(0, seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours or days:
        parts.append(f"{hours}h")
    if minutes or hours or days:
        parts.append(f"{minutes}m")
    parts.append(f"{secs}s")
    return " ".join(parts)


def sanitize_filename(name: str) -> str:
    base = Path(name).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return cleaned or f"bot_{uuid.uuid4().hex[:6]}.py"


def escape_html(text: Any) -> str:
    s = str(text)
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def append_log_file(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", errors="replace") as f:
        f.write(f"[{utc_now_iso()}] {line.rstrip()}\n")


def read_tail_lines(path: Path, max_lines: int = 400) -> List[str]:
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    return [ln.rstrip("\n") for ln in lines[-max_lines:]]


# ==============================================================================
# DEPENDENCY DETECTOR & VIRTUALENV PACKAGE MANAGER
# ==============================================================================


class DependencyManager:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._install_locks: Dict[str, asyncio.Lock] = {}

    def _get_lock(self, file_id: str) -> asyncio.Lock:
        if file_id not in self._install_locks:
            self._install_locks[file_id] = asyncio.Lock()
        return self._install_locks[file_id]

    def extract_imports_from_python(self, script_path: Path) -> List[str]:
        source = script_path.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(source, filename=str(script_path))
        except SyntaxError as exc:
            raise ValueError(f"SyntaxError in {script_path.name} at line {exc.lineno}: {exc.msg}") from exc

        top_modules: Set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0].strip()
                    if root:
                        top_modules.add(root)
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    root = node.module.split(".")[0].strip()
                    if root:
                        top_modules.add(root)

        script_dir = script_path.parent
        local_modules = {
            p.stem for p in script_dir.glob("*.py") if p.name != script_path.name
        } | {
            p.name for p in script_dir.iterdir() if p.is_dir() and (p / "__init__.py").exists()
        }

        packages: Set[str] = set()
        for mod in sorted(top_modules):
            if mod in STDLIB_MODULES or mod in local_modules or mod.startswith("_"):
                continue
            mapped = IMPORT_TO_PYPI.get(mod, mod)
            packages.add(mapped)

        return sorted(packages)

    def parse_requirements_file(self, req_path: Path) -> List[str]:
        if not req_path.exists():
            return []
        specs: List[str] = []
        for raw in req_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("-r") or line.startswith("--"):
                continue
            if " #" in line:
                line = line.split(" #", 1)[0].strip()
            if line:
                specs.append(line)
        return specs

    def parse_dockerfile_packages(self, dockerfile_path: Path) -> List[str]:
        if not dockerfile_path.exists():
            return []
        content = dockerfile_path.read_text(encoding="utf-8", errors="replace")
        packages: List[str] = []
        for match in re.finditer(r"pip3?\s+install\s+([^\n\\&;|]+)", content, flags=re.IGNORECASE):
            tokens = match.group(1).split()
            for tok in tokens:
                if tok.startswith("-") or tok in {"--no-cache-dir", "--upgrade", "-U"}:
                    continue
                packages.append(tok.strip("\"'"))
        return packages

    async def prepare_environment(
        self,
        file_id: str,
        explicit_requirements: Optional[List[str]] = None,
    ) -> Tuple[bool, str]:
        lock = self._get_lock(file_id)
        async with lock:
            record = self.db.get_file(file_id)
            if not record:
                return False, "File record not found."

            script_path = Path(record["script_path"])
            venv_path = Path(record["venv_path"])
            install_log = LOGS_DIR / f"{file_id}_install.log"
            req_path_str = record.get("requirements_path")
            req_path = Path(req_path_str) if req_path_str else None

            self.db.update_file(file_id, dep_status="installing", last_error=None)
            append_log_file(install_log, f"Starting dependency preparation for {record['original_filename']} ({file_id})")

            try:
                detected = self.extract_imports_from_python(script_path)
            except ValueError as err:
                msg = str(err)
                append_log_file(install_log, f"AST Validation Failed: {msg}")
                self.db.update_file(file_id, dep_status="failed", last_error=msg)
                return False, msg

            req_specs = self.parse_requirements_file(req_path) if req_path and req_path.exists() else []
            if explicit_requirements:
                req_specs.extend(explicit_requirements)

            merged: Dict[str, str] = {}
            for pkg in detected:
                norm = re.split(r"[=<>!~\[]", pkg, 1)[0].strip().lower()
                merged[norm] = pkg
            for spec in req_specs:
                norm = re.split(r"[=<>!~\[]", spec, 1)[0].strip().lower()
                if norm:
                    merged[norm] = spec

            final_packages = sorted(merged.values())
            self.db.update_file(file_id, detected_packages=json.dumps(final_packages))
            append_log_file(install_log, f"Resolved packages: {final_packages if final_packages else 'None (stdlib only)'}")

            venv_python = venv_path / "bin" / "python"
            if not venv_python.exists():
                append_log_file(install_log, f"Creating isolated virtual environment at {venv_path}")
                rc, out = await self._run_subprocess(
                    [sys.executable, "-m", "venv", str(venv_path)],
                    cwd=Path(record["script_dir"]),
                    log_path=install_log,
                )
                if rc != 0:
                    err = f"Virtualenv creation failed (exit {rc}): {out[-600:]}"
                    self.db.update_file(file_id, dep_status="failed", last_error=err)
                    return False, err

            if not final_packages:
                append_log_file(install_log, "No external third-party packages required.")
                self.db.update_file(file_id, dep_status="ready", last_error=None)
                return True, "Ready (standard library only, isolated venv prepared)."

            cmd = [
                str(venv_python),
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--cache-dir",
                str(PIP_CACHE_DIR),
                *final_packages,
            ]
            append_log_file(install_log, f"Running: {' '.join(cmd)}")
            rc, out = await self._run_subprocess(
                cmd,
                cwd=Path(record["script_dir"]),
                log_path=install_log,
                timeout=300,
            )
            if rc != 0:
                err_tail = "\n".join(out.splitlines()[-12:])
                err = f"pip install failed (exit {rc}):\n{err_tail}"
                self.db.update_file(file_id, dep_status="failed", last_error=err[:1000])
                return False, err

            verify_rc, verify_out = await self._run_subprocess(
                [str(venv_python), "-m", "pip", "list", "--format=freeze"],
                cwd=Path(record["script_dir"]),
                log_path=install_log,
                timeout=30,
            )
            installed_count = len([l for l in verify_out.splitlines() if "==" in l]) if verify_rc == 0 else len(final_packages)
            summary = f"Installed & verified {len(final_packages)} target package(s) ({installed_count} total in venv)."
            append_log_file(install_log, summary)
            self.db.update_file(file_id, dep_status="ready", last_error=None)
            return True, summary

    async def get_installed_venv_packages(self, file_id: str) -> List[str]:
        record = self.db.get_file(file_id)
        if not record:
            return []
        venv_python = Path(record["venv_path"]) / "bin" / "python"
        if not venv_python.exists():
            return []
        rc, out = await self._run_subprocess(
            [str(venv_python), "-m", "pip", "list", "--format=freeze"],
            cwd=Path(record["script_dir"]),
            timeout=20,
        )
        if rc != 0:
            return []
        return [line.strip() for line in out.splitlines() if line.strip()]

    async def _run_subprocess(
        self,
        cmd: List[str],
        cwd: Path,
        log_path: Optional[Path] = None,
        timeout: int = 180,
    ) -> Tuple[int, str]:
        safe_env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(DATA_DIR),
            "PIP_CACHE_DIR": str(PIP_CACHE_DIR),
            "PYTHONUNBUFFERED": "1",
            "LANG": "C.UTF-8",
        }
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(cwd),
            env=safe_env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        output_chunks: List[str] = []
        try:
            assert proc.stdout is not None

            async def _reader() -> None:
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    decoded = line.decode("utf-8", errors="replace").rstrip()
                    output_chunks.append(decoded)
                    if log_path:
                        append_log_file(log_path, decoded)

            await asyncio.wait_for(_reader(), timeout=timeout)
            rc = await asyncio.wait_for(proc.wait(), timeout=15)
            return rc, "\n".join(output_chunks)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            msg = f"Command timed out after {timeout}s"
            if log_path:
                append_log_file(log_path, msg)
            return -9, "\n".join(output_chunks + [msg])


# ==============================================================================
# SANDBOXED HOSTING PROCESS ENGINE
# ==============================================================================


@dataclass
class ManagedProcess:
    file_id: str
    process: asyncio.subprocess.Process
    started_at: float
    log_task: asyncio.Task
    watch_task: asyncio.Task
    manual_stop: bool = False


def _build_sandbox_preexec():
    ram_bytes = CHILD_RAM_LIMIT_MB * 1024 * 1024
    file_bytes = CHILD_MAX_FILE_SIZE_MB * 1024 * 1024

    target_uid: Optional[int] = None
    target_gid: Optional[int] = None
    if os.geteuid() == 0:
        try:
            pw = pwd.getpwnam(CHILD_RUN_USER)
            target_uid = pw.pw_uid
            target_gid = pw.pw_gid
        except KeyError:
            target_uid = 65534
            target_gid = 65534

    def _preexec() -> None:
        os.setsid()
        try:
            resource.setrlimit(resource.RLIMIT_AS, (ram_bytes, ram_bytes))
        except (ValueError, resource.error):
            pass
        try:
            resource.setrlimit(resource.RLIMIT_CPU, (CHILD_CPU_SECONDS_SOFT, CHILD_CPU_SECONDS_SOFT + 300))
        except (ValueError, resource.error):
            pass
        try:
            resource.setrlimit(resource.RLIMIT_FSIZE, (file_bytes, file_bytes))
        except (ValueError, resource.error):
            pass
        try:
            resource.setrlimit(resource.RLIMIT_NPROC, (CHILD_MAX_PROCS, CHILD_MAX_PROCS))
        except (ValueError, resource.error):
            pass
        if target_gid is not None and target_uid is not None:
            try:
                os.setgroups([])
            except PermissionError:
                pass
            os.setgid(target_gid)
            os.setuid(target_uid)

    return _preexec


class HostingEngine:
    def __init__(self, db: Database, dep_manager: DependencyManager) -> None:
        self.db = db
        self.dep_manager = dep_manager
        self.processes: Dict[str, ManagedProcess] = {}
        self._locks: Dict[str, asyncio.Lock] = {}
        self._shutting_down = False
        self._bot_ref: Optional[Bot] = None

    def set_bot(self, bot: Bot) -> None:
        self._bot_ref = bot

    def _get_lock(self, file_id: str) -> asyncio.Lock:
        if file_id not in self._locks:
            self._locks[file_id] = asyncio.Lock()
        return self._locks[file_id]

    def is_running(self, file_id: str) -> bool:
        mp = self.processes.get(file_id)
        return bool(mp and mp.process.returncode is None)

    def _prepare_sandbox_permissions(self, script_dir: Path, venv_path: Path, log_path: Path) -> None:
        if os.geteuid() != 0:
            return
        try:
            pw = pwd.getpwnam(CHILD_RUN_USER)
            uid, gid = pw.pw_uid, pw.pw_gid
        except KeyError:
            uid, gid = 65534, 65534

        for target in (script_dir, venv_path):
            if target.exists():
                os.chown(target, uid, gid)
                for root, dirs, files in os.walk(target):
                    for d in dirs:
                        try:
                            os.chown(os.path.join(root, d), uid, gid)
                        except OSError:
                            pass
                    for f in files:
                        try:
                            os.chown(os.path.join(root, f), uid, gid)
                        except OSError:
                            pass
        log_path.touch(exist_ok=True)
        try:
            os.chown(log_path, uid, gid)
        except OSError:
            pass

    async def start_script(self, file_id: str, is_auto_recovery: bool = False) -> Tuple[bool, str]:
        lock = self._get_lock(file_id)
        async with lock:
            if self.is_running(file_id):
                pid = self.processes[file_id].process.pid
                return False, f"Already running (PID: {pid})."

            if len([p for p in self.processes.values() if p.process.returncode is None]) >= MAX_CONCURRENT_PROCESSES:
                return False, f"Concurrency limit reached ({MAX_CONCURRENT_PROCESSES} active processes)."

            record = self.db.get_file(file_id)
            if not record:
                return False, "File not found in database."

            script_path = Path(record["script_path"])
            script_dir = Path(record["script_dir"])
            venv_path = Path(record["venv_path"])
            if not script_path.exists():
                return False, f"Script file missing on disk: {script_path.name}"

            if record["dep_status"] != "ready" or not (venv_path / "bin" / "python").exists():
                ok, dep_msg = await self.dep_manager.prepare_environment(file_id)
                if not ok:
                    return False, f"Dependency setup failed before launch:\n{dep_msg}"

            venv_python = venv_path / "bin" / "python"
            runtime_log = LOGS_DIR / f"{file_id}_runtime.log"
            startup_log = LOGS_DIR / f"{file_id}_startup.log"

            self._prepare_sandbox_permissions(script_dir, venv_path, runtime_log)

            child_env = {
                "PATH": f"{venv_path / 'bin'}:/usr/local/bin:/usr/bin:/bin",
                "VIRTUAL_ENV": str(venv_path),
                "HOME": str(script_dir),
                "TMPDIR": str(script_dir / "tmp"),
                "PYTHONUNBUFFERED": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
                "LANG": "C.UTF-8",
            }
            (script_dir / "tmp").mkdir(parents=True, exist_ok=True)

            try:
                proc = await asyncio.create_subprocess_exec(
                    str(venv_python),
                    "-u",
                    str(script_path),
                    cwd=str(script_dir),
                    env=child_env,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    preexec_fn=_build_sandbox_preexec(),
                )
            except Exception as exc:
                err = f"Failed to spawn process: {exc}"
                append_log_file(startup_log, err)
                self.db.update_file(file_id, desired_state="stopped", last_error=err)
                return False, err

            started_at = time.time()
            event_label = "AUTO_RECOVERY_START" if is_auto_recovery else "MANUAL_START"
            append_log_file(startup_log, f"{event_label} | PID={proc.pid} | Script={record['original_filename']}")
            append_log_file(runtime_log, f"=== PROCESS STARTED (PID {proc.pid}) ===")
            self.db.update_file(file_id, desired_state="running", last_error=None)
            self.db.add_history(file_id, event_label, f"Started with PID {proc.pid}")

            log_task = asyncio.create_task(self._stream_process_output(file_id, proc, runtime_log))
            watch_task = asyncio.create_task(self._supervise_process(file_id, proc, started_at))

            self.processes[file_id] = ManagedProcess(
                file_id=file_id,
                process=proc,
                started_at=started_at,
                log_task=log_task,
                watch_task=watch_task,
                manual_stop=False,
            )
            return True, f"Started <b>{escape_html(record['original_filename'])}</b> (PID: <code>{proc.pid}</code>)."

    async def stop_script(self, file_id: str, persist_stopped: bool = True) -> Tuple[bool, str]:
        lock = self._get_lock(file_id)
        async with lock:
            record = self.db.get_file(file_id)
            if persist_stopped and record:
                self.db.update_file(file_id, desired_state="stopped")

            mp = self.processes.get(file_id)
            if not mp or mp.process.returncode is not None:
                self.processes.pop(file_id, None)
                return False, "Process is not currently running."

            mp.manual_stop = True
            pid = mp.process.pid
            runtime_log = LOGS_DIR / f"{file_id}_runtime.log"
            append_log_file(runtime_log, f"=== STOPPING PROCESS GROUP (PID {pid}) ===")

            try:
                os.killpg(os.getpgid(pid), signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                try:
                    mp.process.terminate()
                except ProcessLookupError:
                    pass

            try:
                await asyncio.wait_for(mp.process.wait(), timeout=8.0)
            except asyncio.TimeoutError:
                try:
                    os.killpg(os.getpgid(pid), signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    try:
                        mp.process.kill()
                    except ProcessLookupError:
                        pass
                await mp.process.wait()

            if not mp.log_task.done():
                mp.log_task.cancel()
            if not mp.watch_task.done():
                mp.watch_task.cancel()

            self.processes.pop(file_id, None)
            self.db.add_history(file_id, "MANUAL_STOP", f"Stopped PID {pid}")
            append_log_file(runtime_log, f"=== PROCESS STOPPED (PID {pid}) ===")
            name = record["original_filename"] if record else file_id
            return True, f"Stopped <b>{escape_html(name)}</b> (PID: <code>{pid}</code>)."

    async def _stream_process_output(
        self,
        file_id: str,
        proc: asyncio.subprocess.Process,
        runtime_log: Path,
    ) -> None:
        assert proc.stdout is not None
        error_log = LOGS_DIR / f"{file_id}_error.log"
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").rstrip()
                append_log_file(runtime_log, text)
                if any(tok in text for tok in ("Traceback", "Error:", "Exception", "CRITICAL", "FATAL")):
                    append_log_file(error_log, text)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            append_log_file(error_log, f"Log streamer error: {exc}")

    async def _supervise_process(
        self,
        file_id: str,
        proc: asyncio.subprocess.Process,
        started_at: float,
    ) -> None:
        try:
            rc = await proc.wait()
        except asyncio.CancelledError:
            return

        mp = self.processes.get(file_id)
        if not mp or mp.process.pid != proc.pid:
            return

        was_manual = mp.manual_stop or self._shutting_down
        self.processes.pop(file_id, None)

        if was_manual:
            return

        runtime_secs = time.time() - started_at
        record = self.db.get_file(file_id)
        if not record:
            return

        crash_log = LOGS_DIR / f"{file_id}_crash.log"
        runtime_log = LOGS_DIR / f"{file_id}_runtime.log"
        new_restart_count = int(record.get("restart_count", 0)) + 1

        crash_msg = (
            f"Process crashed/exited unexpectedly | ExitCode={rc} | "
            f"Uptime={format_duration(runtime_secs)} | RestartCount={new_restart_count}"
        )
        append_log_file(crash_log, crash_msg)
        append_log_file(runtime_log, f"=== {crash_msg} ===")

        self.db.update_file(
            file_id,
            restart_count=new_restart_count,
            last_exit_code=rc,
            last_error=crash_msg,
        )
        self.db.add_history(file_id, "CRASH_DETECTED", crash_msg)

        if record.get("desired_state") != "running" or self._shutting_down:
            return

        backoff = min(60, 2 ** min(new_restart_count, 6))
        if runtime_secs > 120:
            backoff = 3

        append_log_file(runtime_log, f"Auto-restarting in {backoff}s (backoff)...")
        await asyncio.sleep(backoff)

        latest = self.db.get_file(file_id)
        if latest and latest.get("desired_state") == "running" and not self._shutting_down:
            ok, msg = await self.start_script(file_id, is_auto_recovery=True)
            if ok:
                self.db.add_history(file_id, "AUTO_RESTART", f"Restarted after {backoff}s backoff")
            else:
                self.db.add_history(file_id, "AUTO_RESTART_FAILED", msg)
                if self._bot_ref:
                    try:
                        await self._bot_ref.send_message(
                            OWNER_ID,
                            f"⚠️ <b>Auto-Restart Failed</b>\n"
                            f"File: <code>{escape_html(latest['original_filename'])}</code> (<code>{file_id}</code>)\n"
                            f"Reason: {escape_html(msg[:400])}",
                        )
                    except Exception:
                        pass

    def get_process_metrics(self, file_id: str) -> Dict[str, Any]:
        mp = self.processes.get(file_id)
        if not mp or mp.process.returncode is not None:
            return {
                "running": False,
                "pid": None,
                "uptime": "0s",
                "ram": "0.00 MB",
                "cpu": "0.0%",
            }
        pid = mp.process.pid
        uptime = format_duration(time.time() - mp.started_at)
        try:
            p = psutil.Process(pid)
            rss = p.memory_info().rss
            cpu = p.cpu_percent(interval=None)
            for child in p.children(recursive=True):
                try:
                    rss += child.memory_info().rss
                    cpu += child.cpu_percent(interval=None)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            return {
                "running": True,
                "pid": pid,
                "uptime": uptime,
                "ram": format_bytes(rss),
                "cpu": f"{cpu:.1f}%",
            }
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return {
                "running": False,
                "pid": None,
                "uptime": "0s",
                "ram": "0.00 MB",
                "cpu": "0.0%",
            }

    async def recover_enabled_processes(self) -> int:
        recovered = 0
        for rec in self.db.list_files():
            if rec.get("desired_state") == "running":
                ok, msg = await self.start_script(rec["file_id"], is_auto_recovery=True)
                logger.info("Recovery [%s]: ok=%s | %s", rec["file_id"], ok, msg)
                if ok:
                    recovered += 1
        return recovered

    async def shutdown_all(self) -> None:
        self._shutting_down = True
        active_ids = list(self.processes.keys())
        logger.info("Graceful shutdown: terminating %d child process(es)...", len(active_ids))
        for fid in active_ids:
            await self.stop_script(fid, persist_stopped=False)


# ==============================================================================
# FSM STATES
# ==============================================================================


class PanelStates(StatesGroup):
    waiting_py_file = State()
    waiting_req_target = State()
    waiting_req_file = State()
    waiting_remove_target = State()
    waiting_remove_confirm = State()
    waiting_dockerfile = State()
    waiting_docker_apply_target = State()
    waiting_file_inspect_target = State()
    waiting_run_target = State()
    waiting_stop_target = State()
    waiting_logs_target = State()
    waiting_delete_all_confirm = State()
    waiting_panel_photo = State()
    waiting_add_admin = State()
    waiting_admin_action = State()


# ==============================================================================
# REPLY KEYBOARD BUILDERS (2 BUTTONS PER ROW, BOLD UNICODE TEXT)
# ==============================================================================


def build_main_reply_keyboard() -> ReplyKeyboardMarkup:
    keyboard = [
        [KeyboardButton(text=BTN_UPLOAD_FILE), KeyboardButton(text=BTN_UPLOAD_REQ)],
        [KeyboardButton(text=BTN_ALL_REQ), KeyboardButton(text=BTN_REMOVE_FILE)],
        [KeyboardButton(text=BTN_UPLOAD_DOCKER), KeyboardButton(text=BTN_DOCKER_MODULES)],
        [KeyboardButton(text=BTN_BOT_STATUS), KeyboardButton(text=BTN_SPEED_TEST)],
        [KeyboardButton(text=BTN_BOT_LOGS), KeyboardButton(text=BTN_ALL_BOT_FILE)],
        [KeyboardButton(text=BTN_RUN_FILE), KeyboardButton(text=BTN_STOP_FILE)],
        [KeyboardButton(text=BTN_DELETE_ALL), KeyboardButton(text=BTN_EDIT_PHOTO)],
        [KeyboardButton(text=BTN_ALL_ADMIN), KeyboardButton(text=BTN_MAIN_MENU)],
    ]
    return ReplyKeyboardMarkup(
        keyboard=keyboard,
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="𝐀𝐆𝐇𝐎𝐑𝐈 𝐇𝐎𝐒𝐓𝐈𝐍𝐆 — 𝐒𝐞𝐥𝐞𝐜𝐭 𝐚𝐧 𝐨𝐩𝐭𝐢𝐨𝐧...",
    )


def build_selection_reply_keyboard(items: List[str]) -> ReplyKeyboardMarkup:
    rows: List[List[KeyboardButton]] = []
    for i in range(0, len(items), 2):
        pair = [KeyboardButton(text=items[i])]
        if i + 1 < len(items):
            pair.append(KeyboardButton(text=items[i + 1]))
        rows.append(pair)
    rows.append([KeyboardButton(text=BTN_MAIN_MENU), KeyboardButton(text=BTN_BOT_STATUS)])
    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="𝐓𝐚𝐩 𝐚 𝐛𝐨𝐭𝐭𝐨𝐧 𝐭𝐨 𝐬𝐞𝐥𝐞𝐜𝐭...",
    )


def build_confirm_reply_keyboard(confirm_label: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=confirm_label), KeyboardButton(text=BTN_MAIN_MENU)],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="𝐂𝐨𝐧𝐟𝐢𝐫𝐦 𝐨𝐫 𝐫𝐞𝐭𝐮𝐫𝐧 𝐭𝐨 𝐌𝐚𝐢𝐧 𝐌𝐞𝐧𝐮...",
    )


def build_main_dashboard_text(db: Database, engine: HostingEngine) -> str:
    files = db.list_files()
    total_files = len(files)
    running_count = sum(1 for f in files if engine.is_running(f["file_id"]))
    stopped_count = total_files - running_count
    mem = psutil.virtual_memory()
    cpu_pct = psutil.cpu_percent(interval=None)
    disk = psutil.disk_usage(str(DATA_DIR))

    return (
        "🔥 <b>AGHORI PREMIUM HOSTING BOARD</b> 🔥\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🖥️ <b>Hosted Bots:</b> <code>{total_files}/{MAX_SCRIPTS}</code>\n"
        f"🟢 <b>Running:</b> <code>{running_count}</code>  |  "
        f"🔴 <b>Stopped:</b> <code>{stopped_count}</code>\n"
        f"⚙️ <b>CPU Load:</b> <code>{cpu_pct:.1f}%</code>  |  "
        f"🧠 <b>RAM:</b> <code>{mem.percent:.1f}%</code>\n"
        f"💾 <b>Persistent Volume:</b> <code>{format_bytes(disk.used)} / {format_bytes(disk.total)}</code>\n"
        f"🛡️ <b>Sandbox:</b> <code>Isolated Venv + Non-Root + Resource Limits</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Use the bold reply keyboard below to manage bots:"
    )


def format_file_selector_label(rec: Dict[str, Any], engine: HostingEngine) -> str:
    icon = "🟢" if engine.is_running(rec["file_id"]) else "🔴"
    return f"{icon} {rec['original_filename']} [{rec['file_id']}]"


def extract_file_id_from_label(label: str, db: Database) -> Optional[Dict[str, Any]]:
    match = re.search(r"\[([0-9a-fA-F]{6,12})\]", label)
    if match:
        rec = db.get_file(match.group(1))
        if rec:
            return rec
    cleaned = label.strip()
    for f in db.list_files():
        if cleaned.endswith(f["original_filename"]) or cleaned == f["file_id"]:
            return f
    return None


# ==============================================================================
# APPLICATION INITIALIZATION & HANDLERS
# ==============================================================================

db = Database(DB_PATH)
dep_manager = DependencyManager(db)
engine = HostingEngine(db, dep_manager)
router = Router()


def get_authorized_user(user_id: int) -> Optional[Dict[str, Any]]:
    return db.get_admin(user_id)


def has_permission(user_id: int, perm: str) -> bool:
    if user_id == OWNER_ID:
        return True
    admin = db.get_admin(user_id)
    if not admin:
        return False
    if perm == "owner":
        return False
    return bool(admin.get(perm, 0))


async def send_dashboard(message: Message, bot: Bot, prefix_text: Optional[str] = None) -> None:
    caption = build_main_dashboard_text(db, engine)
    body = f"{prefix_text}\n\n{caption}" if prefix_text else caption
    kb = build_main_reply_keyboard()
    photo_id = db.get_setting("panel_photo_file_id")

    if photo_id:
        try:
            await bot.send_photo(
                chat_id=message.chat.id,
                photo=photo_id,
                caption=body[:1020],
                reply_markup=kb,
            )
            return
        except Exception as exc:
            logger.warning("Failed sending stored panel photo: %s", exc)

    await message.answer(text=body, reply_markup=kb)


# ------------------------------------------------------------------------------
# /start, /cancel & MAIN MENU BUTTON
# ------------------------------------------------------------------------------


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, bot: Bot) -> None:
    if not message.from_user or not get_authorized_user(message.from_user.id):
        await message.answer("⛔ <b>Access Denied.</b> You are not authorized to use AGHORI Hosting Board.")
        return
    await state.clear()
    await send_dashboard(message, bot)


@router.message(Command("cancel"))
@router.message(F.text == BTN_MAIN_MENU)
async def handle_main_menu_or_cancel(message: Message, state: FSMContext, bot: Bot) -> None:
    if not message.from_user or not get_authorized_user(message.from_user.id):
        return
    await state.clear()
    await send_dashboard(message, bot)


# ------------------------------------------------------------------------------
# 1. UPLOAD FILE
# ------------------------------------------------------------------------------


@router.message(F.text == BTN_UPLOAD_FILE)
async def btn_upload_file(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_upload"):
        await message.answer("⛔ Upload permission denied.", reply_markup=build_main_reply_keyboard())
        return
    await state.set_state(PanelStates.waiting_py_file)
    await message.answer(
        "📤 <b>𝐔𝐩𝐥𝐨𝐚𝐝 𝐅𝐢𝐥𝐞</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Send a valid <code>.py</code> file now.\n\n"
        "• Max file size: <code>5 MB</code>\n"
        "• Capacity: <code>10+ concurrent isolated bots</code>\n"
        "• Uploading an existing filename replaces &amp; updates it cleanly.\n"
        "• Dependencies are automatically detected and installed into a dedicated venv.",
        reply_markup=build_selection_reply_keyboard([]),
    )


@router.message(PanelStates.waiting_py_file)
async def handle_uploaded_py_file(message: Message, state: FSMContext, bot: Bot) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_upload"):
        await state.clear()
        return

    doc = message.document
    if not doc or not doc.file_name or not doc.file_name.lower().endswith(".py"):
        await message.answer(
            "⚠️ Please upload a Python file ending with <code>.py</code> or tap <b>🏠 𝐌𝐚𝐢𝐧 𝐌𝐞𝐧𝐮</b>.",
            reply_markup=build_selection_reply_keyboard([]),
        )
        return

    if doc.file_size and doc.file_size > MAX_FILE_BYTES:
        await message.answer(
            f"⚠️ File exceeds maximum size ({format_bytes(MAX_FILE_BYTES)}).",
            reply_markup=build_main_reply_keyboard(),
        )
        return

    safe_name = sanitize_filename(doc.file_name)
    existing = db.get_file_by_original_name(safe_name)

    if not existing and db.count_files() >= MAX_SCRIPTS:
        await state.clear()
        await message.answer(
            f"🚫 Maximum hosted script limit ({MAX_SCRIPTS}) reached.",
            reply_markup=build_main_reply_keyboard(),
        )
        return

    await state.clear()
    status_msg = await message.answer(f"⏳ Downloading <code>{escape_html(safe_name)}</code>...")

    was_running = False
    if existing:
        file_id = existing["file_id"]
        was_running = engine.is_running(file_id)
        if was_running:
            await engine.stop_script(file_id, persist_stopped=False)
        script_dir = Path(existing["script_dir"])
        venv_path = Path(existing["venv_path"])
    else:
        file_id = uuid.uuid4().hex[:8]
        script_dir = SCRIPTS_DIR / file_id
        venv_path = VENVS_DIR / file_id

    script_dir.mkdir(parents=True, exist_ok=True)
    script_path = script_dir / safe_name

    tg_file = await bot.get_file(doc.file_id)
    await bot.download_file(tg_file.file_path, destination=script_path)
    file_size = script_path.stat().st_size
    now = utc_now_iso()

    if existing:
        db.update_file(
            file_id,
            script_path=str(script_path),
            file_size=file_size,
            dep_status="pending",
            last_error=None,
        )
        db.add_history(file_id, "FILE_REPLACED", f"Replaced {safe_name} ({format_bytes(file_size)})")
    else:
        db.create_file(
            {
                "file_id": file_id,
                "display_name": Path(safe_name).stem,
                "original_filename": safe_name,
                "script_dir": str(script_dir),
                "script_path": str(script_path),
                "requirements_path": None,
                "dockerfile_path": None,
                "venv_path": str(venv_path),
                "file_size": file_size,
                "dep_status": "pending",
                "detected_packages": "[]",
                "desired_state": "stopped",
                "restart_count": 0,
                "last_exit_code": None,
                "last_error": None,
                "uploaded_by": message.from_user.id,
                "created_at": now,
                "updated_at": now,
            }
        )
        db.add_history(file_id, "FILE_UPLOADED", f"Uploaded {safe_name} ({format_bytes(file_size)})")

    await status_msg.edit_text(
        f"🔍 Detecting imports &amp; preparing isolated environment for <code>{escape_html(safe_name)}</code> "
        f"(ID: <code>{file_id}</code>)..."
    )

    ok, dep_summary = await dep_manager.prepare_environment(file_id)
    updated = db.get_file(file_id) or {}
    pkgs = json.loads(updated.get("detected_packages", "[]"))
    pkg_text = ", ".join(pkgs) if pkgs else "None (stdlib only)"

    if was_running and ok:
        await engine.start_script(file_id)

    state_badge = "✅ Ready" if ok else "❌ Dependency Error"
    await status_msg.edit_text(
        f"{'♻️ <b>FILE REPLACED &amp; UPDATED</b>' if existing else '✅ <b>PYTHON FILE UPLOADED</b>'}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📄 <b>File:</b> <code>{escape_html(safe_name)}</code>\n"
        f"🆔 <b>File ID:</b> <code>{file_id}</code>\n"
        f"📦 <b>Size:</b> <code>{format_bytes(file_size)}</code>\n"
        f"🧩 <b>Detected Packages:</b> <code>{escape_html(pkg_text)}</code>\n"
        f"⚙️ <b>Dependency Status:</b> {state_badge}\n"
        f"📝 <b>Details:</b> {escape_html(dep_summary[:500])}"
    )
    await message.answer(
        "Use <b>🟢 𝐑𝐮𝐧 𝐅𝐢𝐥𝐞</b> or <b>🔴 𝐒𝐭𝐨𝐩 𝐅𝐢𝐥𝐞</b> on the keyboard below to control this bot.",
        reply_markup=build_main_reply_keyboard(),
    )


# ------------------------------------------------------------------------------
# 2. UPLOAD REQUIREMENTS & ALL REQUIREMENTS
# ------------------------------------------------------------------------------


@router.message(F.text == BTN_UPLOAD_REQ)
async def btn_upload_req(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_upload"):
        await message.answer("⛔ Upload permission denied.", reply_markup=build_main_reply_keyboard())
        return
    files = db.list_files()
    if not files:
        await message.answer("⚠️ No Python files uploaded yet.", reply_markup=build_main_reply_keyboard())
        return
    labels = [format_file_selector_label(f, engine) for f in files]
    await state.set_state(PanelStates.waiting_req_target)
    await message.answer(
        "📤 <b>𝐔𝐩𝐥𝐨𝐚𝐝 𝐑𝐞𝐪𝐮𝐢𝐫𝐞𝐦𝐞𝐧𝐭𝐬</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Select the target Python bot from the keyboard below:",
        reply_markup=build_selection_reply_keyboard(labels),
    )


@router.message(PanelStates.waiting_req_target)
async def handle_req_target_selection(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_upload"):
        await state.clear()
        return
    rec = extract_file_id_from_label(message.text or "", db)
    if not rec:
        await message.answer("⚠️ Invalid selection. Choose a file button or tap <b>🏠 𝐌𝐚𝐢𝐧 𝐌𝐞𝐧𝐮</b>.")
        return
    await state.set_state(PanelStates.waiting_req_file)
    await state.update_data(target_file_id=rec["file_id"])
    await message.answer(
        f"📤 Target: <code>{escape_html(rec['original_filename'])}</code> (<code>{rec['file_id']}</code>)\n"
        "Upload a <code>requirements.txt</code> file or paste package names (one per line).",
        reply_markup=build_selection_reply_keyboard([]),
    )


@router.message(PanelStates.waiting_req_file)
async def handle_uploaded_requirements(message: Message, state: FSMContext, bot: Bot) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_upload"):
        await state.clear()
        return
    data = await state.get_data()
    file_id = data.get("target_file_id")
    rec = db.get_file(file_id) if file_id else None
    if not rec:
        await state.clear()
        await message.answer("⚠️ Target bot file no longer exists.", reply_markup=build_main_reply_keyboard())
        return

    req_path = Path(rec["script_dir"]) / "requirements.txt"
    if message.document:
        if not message.document.file_name or not message.document.file_name.lower().endswith(".txt"):
            await message.answer("⚠️ Send a <code>.txt</code> file or paste package names.")
            return
        tg_file = await bot.get_file(message.document.file_id)
        await bot.download_file(tg_file.file_path, destination=req_path)
    elif message.text and not message.text.startswith("/"):
        req_path.write_text(message.text.strip() + "\n", encoding="utf-8")
    else:
        await message.answer("⚠️ Send a <code>requirements.txt</code> file or paste package lines.")
        return

    await state.clear()
    db.update_file(file_id, requirements_path=str(req_path))
    db.add_history(file_id, "REQ_UPLOADED", "Updated requirements.txt")

    status_msg = await message.answer(
        f"⏳ Installing dependencies into isolated venv for <code>{escape_html(rec['original_filename'])}</code>..."
    )
    ok, result = await dep_manager.prepare_environment(file_id)
    await status_msg.edit_text(
        f"{'✅ <b>REQUIREMENTS INSTALLED</b>' if ok else '❌ <b>INSTALLATION FAILED</b>'}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📄 <b>Bot:</b> <code>{escape_html(rec['original_filename'])}</code> (<code>{file_id}</code>)\n"
        f"📝 <b>Details:</b>\n<code>{escape_html(result[:900])}</code>"
    )
    await message.answer("Done.", reply_markup=build_main_reply_keyboard())


@router.message(F.text == BTN_ALL_REQ)
async def btn_all_requirements(message: Message) -> None:
    if not message.from_user or not get_authorized_user(message.from_user.id):
        return
    files = db.list_files()
    if not files:
        await message.answer("📁 <b>𝐀𝐥𝐥 𝐑𝐞𝐪𝐮𝐢𝐫𝐞𝐦𝐞𝐧𝐭𝐬</b>\nNo hosted Python files found.", reply_markup=build_main_reply_keyboard())
        return

    lines = ["📁 <b>𝐀𝐥𝐥 𝐑𝐞𝐪𝐮𝐢𝐫𝐞𝐦𝐞𝐧𝐭𝐬</b>", "━━━━━━━━━━━━━━━━━━━━━━"]
    for f in files:
        pkgs = json.loads(f.get("detected_packages", "[]"))
        has_req = "✅" if f.get("requirements_path") and Path(f["requirements_path"]).exists() else "➖"
        lines.append(
            f"• <b>{escape_html(f['original_filename'])}</b> (<code>{f['file_id']}</code>)\n"
            f"  Status: <code>{f['dep_status']}</code> | req.txt: {has_req} | "
            f"Pkgs: <code>{escape_html(', '.join(pkgs) if pkgs else 'stdlib')}</code>"
        )
    await message.answer("\n".join(lines)[:3900], reply_markup=build_main_reply_keyboard())


# ------------------------------------------------------------------------------
# 3. UPLOAD DOCKERFILE & DOCKER MODULES
# ------------------------------------------------------------------------------


@router.message(F.text == BTN_UPLOAD_DOCKER)
async def btn_upload_docker(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_upload"):
        await message.answer("⛔ Upload permission denied.", reply_markup=build_main_reply_keyboard())
        return
    await state.set_state(PanelStates.waiting_dockerfile)
    await message.answer(
        "🐳 <b>𝐔𝐩𝐥𝐨𝐚𝐝 𝐃𝐨𝐜𝐤𝐞𝐫𝐟𝐢𝐥𝐞</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Send a Dockerfile document or paste Dockerfile contents.",
        reply_markup=build_selection_reply_keyboard([]),
    )


@router.message(PanelStates.waiting_dockerfile)
async def handle_uploaded_dockerfile(message: Message, state: FSMContext, bot: Bot) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_upload"):
        await state.clear()
        return
    docker_id = uuid.uuid4().hex[:8]
    if message.document:
        fname = sanitize_filename(message.document.file_name or f"Dockerfile_{docker_id}")
        dest = DOCKERFILES_DIR / f"{docker_id}_{fname}"
        tg_file = await bot.get_file(message.document.file_id)
        await bot.download_file(tg_file.file_path, destination=dest)
    elif message.text and not message.text.startswith("/"):
        dest = DOCKERFILES_DIR / f"{docker_id}_Dockerfile"
        dest.write_text(message.text.strip() + "\n", encoding="utf-8")
    else:
        await message.answer("⚠️ Send a Dockerfile document or text content.")
        return

    await state.clear()
    pkgs = dep_manager.parse_dockerfile_packages(dest)
    await message.answer(
        "🐳 <b>DOCKERFILE SAVED</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📄 <b>Stored As:</b> <code>{escape_html(dest.name)}</code>\n"
        f"🧩 <b>Parsed Pip Modules:</b> <code>{escape_html(', '.join(pkgs) if pkgs else 'None detected')}</code>",
        reply_markup=build_main_reply_keyboard(),
    )


@router.message(F.text == BTN_DOCKER_MODULES)
async def btn_docker_modules(message: Message, state: FSMContext) -> None:
    if not message.from_user or not get_authorized_user(message.from_user.id):
        return
    docker_files = sorted(DOCKERFILES_DIR.glob("*"))
    host_pkgs = sorted(
        f"{dist.metadata['Name']}=={dist.version}"
        for dist in importlib.metadata.distributions()
        if dist.metadata.get("Name")
    )
    lines = [
        "🐳 <b>𝐃𝐨𝐜𝐤𝐞𝐫 𝐌𝐨𝐝𝐮𝐥𝐞𝐬</b>",
        "━━━━━━━━━━━━━━━━━━━━━━",
        f"🐍 <b>Python:</b> <code>{sys.version.split()[0]}</code>",
        f"📦 <b>Host Image Packages:</b> <code>{len(host_pkgs)} installed</code>",
        f"🗂️ <b>Uploaded Dockerfiles:</b> <code>{len(docker_files)}</code>",
    ]
    applicable: List[str] = []
    for df in docker_files[:10]:
        pkgs = dep_manager.parse_dockerfile_packages(df)
        lines.append(
            f"• <code>{escape_html(df.name)}</code> → "
            f"<code>{escape_html(', '.join(pkgs) if pkgs else 'No pip directives')}</code>"
        )
        if pkgs and db.list_files():
            applicable.append(df.name)

    if applicable and has_permission(message.from_user.id, "can_upload"):
        await state.set_state(PanelStates.waiting_docker_apply_target)
        await state.update_data(docker_candidates=applicable)
        await message.answer(
            "\n".join(lines)[:3800] + "\n\nSelect a Dockerfile below to install its pip modules into all bots:",
            reply_markup=build_selection_reply_keyboard(applicable),
        )
    else:
        await message.answer("\n".join(lines)[:3900], reply_markup=build_main_reply_keyboard())


@router.message(PanelStates.waiting_docker_apply_target)
async def handle_docker_apply(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_upload"):
        await state.clear()
        return
    chosen = (message.text or "").strip()
    df_path = (DOCKERFILES_DIR / chosen).resolve()
    if not df_path.exists() or df_path.parent != DOCKERFILES_DIR.resolve():
        await message.answer("⚠️ Invalid Dockerfile selection. Tap <b>🏠 𝐌𝐚𝐢𝐧 𝐌𝐞𝐧𝐮</b> to return.")
        return

    await state.clear()
    pkgs = dep_manager.parse_dockerfile_packages(df_path)
    results = []
    for rec in db.list_files():
        ok, msg = await dep_manager.prepare_environment(rec["file_id"], explicit_requirements=pkgs)
        results.append(f"{'✅' if ok else '❌'} {rec['original_filename']}: {'OK' if ok else msg[:80]}")

    await message.answer(
        "🐳 <b>DOCKER MODULES APPLIED</b>\n" + "\n".join(results),
        reply_markup=build_main_reply_keyboard(),
    )


# ------------------------------------------------------------------------------
# 4. BOT STATUS & SPEED TEST
# ------------------------------------------------------------------------------


@router.message(F.text == BTN_BOT_STATUS)
async def btn_bot_status(message: Message) -> None:
    if not message.from_user or not get_authorized_user(message.from_user.id):
        return
    files = db.list_files()
    if not files:
        await message.answer("📊 <b>𝐁𝐨𝐭 𝐒𝐭𝐚𝐭𝐮𝐬</b>\n━━━━━━━━━━━━━━━━━━━━━━\nNo hosted Python files found.", reply_markup=build_main_reply_keyboard())
        return

    blocks = ["📊 <b>𝐁𝐨𝐭 𝐒𝐭𝐚𝐭𝐮𝐬</b>", "━━━━━━━━━━━━━━━━━━━━━━"]
    for f in files:
        metrics = engine.get_process_metrics(f["file_id"])
        state_str = "🟢 RUNNING" if metrics["running"] else "🔴 STOPPED"
        pid_str = str(metrics["pid"]) if metrics["pid"] else "N/A"
        blocks.append(
            f"📄 <b>{escape_html(f['original_filename'])}</b> (<code>{f['file_id']}</code>)\n"
            f"├ State: {state_str} | PID: <code>{pid_str}</code>\n"
            f"├ Uptime: <code>{metrics['uptime']}</code> | Restarts: <code>{f['restart_count']}</code>\n"
            f"├ RAM: <code>{metrics['ram']}</code> | CPU: <code>{metrics['cpu']}</code>\n"
            f"├ Size: <code>{format_bytes(f['file_size'])}</code> | Deps: <code>{f['dep_status']}</code>\n"
            f"└ Updated: <code>{f['updated_at']}</code>"
        )
    await message.answer("\n\n".join(blocks)[:3900], reply_markup=build_main_reply_keyboard())


@router.message(F.text == BTN_SPEED_TEST)
async def btn_speed_test(message: Message, bot: Bot) -> None:
    if not message.from_user or not get_authorized_user(message.from_user.id):
        return

    t0 = time.perf_counter()
    await bot.get_me()
    tg_api_ms = (time.perf_counter() - t0) * 1000.0

    t_db0 = time.perf_counter()
    _ = db.count_files()
    db_ms = (time.perf_counter() - t_db0) * 1000.0

    cpu_pct = psutil.cpu_percent(interval=0.2)
    cpu_cores = psutil.cpu_count(logical=True) or 1
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(str(DATA_DIR))
    proc_self = psutil.Process(os.getpid())
    panel_rss = proc_self.memory_info().rss
    total_response_ms = (time.perf_counter() - t0) * 1000.0

    text = (
        "⚡ <b>𝐁𝐨𝐭 𝐒𝐩𝐞𝐞𝐝 𝐓𝐞𝐬𝐭</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📡 <b>Telegram API Latency:</b> <code>{tg_api_ms:.2f} ms</code>\n"
        f"⏱️ <b>Panel Response Time:</b> <code>{total_response_ms:.2f} ms</code>\n"
        f"🗄️ <b>SQLite Query Time:</b> <code>{db_ms:.2f} ms</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"⚙️ <b>CPU Usage:</b> <code>{cpu_pct:.1f}%</code> ({cpu_cores} cores)\n"
        f"🧠 <b>System RAM:</b> <code>{format_bytes(vm.used)} / {format_bytes(vm.total)} ({vm.percent:.1f}%)</code>\n"
        f"🎛️ <b>Panel Process RAM:</b> <code>{format_bytes(panel_rss)}</code>\n"
        f"💾 <b>Volume Disk (/app/data):</b> <code>{format_bytes(disk.used)} / {format_bytes(disk.total)} ({disk.percent:.1f}%)</code>"
    )
    await message.answer(text, reply_markup=build_main_reply_keyboard())


# ------------------------------------------------------------------------------
# 5. BOT LOGS & ALL BOT FILES
# ------------------------------------------------------------------------------


@router.message(F.text == BTN_BOT_LOGS)
async def btn_bot_logs(message: Message, state: FSMContext) -> None:
    if not message.from_user or not get_authorized_user(message.from_user.id):
        return
    files = db.list_files()
    labels = ["🖥️ Panel System Logs"] + [format_file_selector_label(f, engine) for f in files]
    await state.set_state(PanelStates.waiting_logs_target)
    await message.answer(
        "📜 <b>𝐁𝐨𝐭 𝐋𝐨𝐠𝐬</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Select a bot or Panel System Logs from the keyboard below:",
        reply_markup=build_selection_reply_keyboard(labels),
    )


@router.message(PanelStates.waiting_logs_target)
async def handle_logs_target(message: Message, state: FSMContext) -> None:
    if not message.from_user or not get_authorized_user(message.from_user.id):
        await state.clear()
        return
    txt = (message.text or "").strip()
    await state.clear()

    if txt == "🖥️ Panel System Logs":
        lines = read_tail_lines(LOGS_DIR / "panel_system.log", max_lines=35)
        body = "\n".join(lines) if lines else "No panel logs."
        await message.answer(
            f"🖥️ <b>PANEL SYSTEM LOGS</b>\n<pre>{escape_html(body[-3400:])}</pre>",
            reply_markup=build_main_reply_keyboard(),
        )
        return

    rec = extract_file_id_from_label(txt, db)
    if not rec:
        await message.answer("⚠️ Invalid selection.", reply_markup=build_main_reply_keyboard())
        return

    fid = rec["file_id"]
    runtime_tail = "\n".join(read_tail_lines(LOGS_DIR / f"{fid}_runtime.log", max_lines=15)) or "No runtime logs."
    error_tail = "\n".join(read_tail_lines(LOGS_DIR / f"{fid}_error.log", max_lines=10)) or "No error logs."
    crash_tail = "\n".join(read_tail_lines(LOGS_DIR / f"{fid}_crash.log", max_lines=8)) or "No crash reports."
    hist_items = db.get_history(fid, limit=8)
    hist_tail = "\n".join(f"[{h['created_at']}] {h['event_type']}: {h['details']}" for h in hist_items) or "No history."

    report = (
        f"📜 <b>LOGS: {escape_html(rec['original_filename'])}</b> (<code>{fid}</code>)\n"
        "<b>[Live / Runtime]</b>\n"
        f"<pre>{escape_html(runtime_tail[-950:])}</pre>\n"
        "<b>[Errors &amp; Crashes]</b>\n"
        f"<pre>{escape_html((error_tail + chr(10) + crash_tail)[-850:])}</pre>\n"
        "<b>[Restart History]</b>\n"
        f"<pre>{escape_html(hist_tail[-700:])}</pre>"
    )
    await message.answer(report[:3950], reply_markup=build_main_reply_keyboard())


@router.message(F.text == BTN_ALL_BOT_FILE)
async def btn_all_bot_file(message: Message, state: FSMContext) -> None:
    if not message.from_user or not get_authorized_user(message.from_user.id):
        return
    files = db.list_files()
    if not files:
        await message.answer("📂 <b>𝐀𝐥𝐥 𝐁𝐨𝐭 𝐅𝐢𝐥𝐞</b>\nNo Python files uploaded yet.", reply_markup=build_main_reply_keyboard())
        return
    labels = [format_file_selector_label(f, engine) for f in files]
    await state.set_state(PanelStates.waiting_file_inspect_target)
    await message.answer(
        f"📂 <b>𝐀𝐥𝐥 𝐁𝐨𝐭 𝐅𝐢𝐥𝐞 ({len(files)})</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Tap a file on the keyboard below to inspect details and download:",
        reply_markup=build_selection_reply_keyboard(labels),
    )


@router.message(PanelStates.waiting_file_inspect_target)
async def handle_file_inspect(message: Message, state: FSMContext) -> None:
    if not message.from_user or not get_authorized_user(message.from_user.id):
        await state.clear()
        return
    rec = extract_file_id_from_label(message.text or "", db)
    await state.clear()
    if not rec:
        await message.answer("⚠️ File not found.", reply_markup=build_main_reply_keyboard())
        return

    fid = rec["file_id"]
    metrics = engine.get_process_metrics(fid)
    pkgs = json.loads(rec.get("detected_packages", "[]"))
    info = (
        f"📄 <b>{escape_html(rec['original_filename'])}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 <b>ID:</b> <code>{fid}</code>\n"
        f"📡 <b>State:</b> {'🟢 Running' if metrics['running'] else '🔴 Stopped'}\n"
        f"🔢 <b>PID:</b> <code>{metrics['pid'] or 'N/A'}</code>\n"
        f"⏱️ <b>Uptime:</b> <code>{metrics['uptime']}</code>\n"
        f"🧠 <b>RAM / CPU:</b> <code>{metrics['ram']} / {metrics['cpu']}</code>\n"
        f"📦 <b>Size:</b> <code>{format_bytes(rec['file_size'])}</code>\n"
        f"🧩 <b>Packages:</b> <code>{escape_html(', '.join(pkgs) if pkgs else 'stdlib')}</code>\n"
        f"⚙️ <b>Dep Status:</b> <code>{rec['dep_status']}</code>\n"
        f"🔁 <b>Restarts:</b> <code>{rec['restart_count']}</code>\n"
        f"🕒 <b>Updated:</b> <code>{rec['updated_at']}</code>"
    )
    await message.answer(info, reply_markup=build_main_reply_keyboard())
    if Path(rec["script_path"]).exists():
        await message.answer_document(
            document=FSInputFile(rec["script_path"], filename=rec["original_filename"]),
            reply_markup=build_main_reply_keyboard(),
        )


# ------------------------------------------------------------------------------
# 6. RUN FILE & STOP FILE
# ------------------------------------------------------------------------------


@router.message(F.text == BTN_RUN_FILE)
async def btn_run_file(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_control"):
        await message.answer("⛔ Process control permission denied.", reply_markup=build_main_reply_keyboard())
        return
    files = db.list_files()
    if not files:
        await message.answer("⚠️ No files uploaded.", reply_markup=build_main_reply_keyboard())
        return
    labels = [format_file_selector_label(f, engine) for f in files]
    await state.set_state(PanelStates.waiting_run_target)
    await message.answer(
        "🟢 <b>𝐑𝐮𝐧 𝐅𝐢𝐥𝐞</b>\n━━━━━━━━━━━━━━━━━━━━━━\nSelect a file to run:",
        reply_markup=build_selection_reply_keyboard(labels),
    )


@router.message(PanelStates.waiting_run_target)
async def handle_run_target(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_control"):
        await state.clear()
        return
    rec = extract_file_id_from_label(message.text or "", db)
    await state.clear()
    if not rec:
        await message.answer("⚠️ File not found.", reply_markup=build_main_reply_keyboard())
        return
    ok, msg = await engine.start_script(rec["file_id"])
    await message.answer(
        f"{'✅' if ok else '⚠️'} {msg}",
        reply_markup=build_main_reply_keyboard(),
    )


@router.message(F.text == BTN_STOP_FILE)
async def btn_stop_file(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_control"):
        await message.answer("⛔ Process control permission denied.", reply_markup=build_main_reply_keyboard())
        return
    files = db.list_files()
    if not files:
        await message.answer("⚠️ No files uploaded.", reply_markup=build_main_reply_keyboard())
        return
    labels = [format_file_selector_label(f, engine) for f in files]
    await state.set_state(PanelStates.waiting_stop_target)
    await message.answer(
        "🔴 <b>𝐒𝐭𝐨𝐩 𝐅𝐢𝐥𝐞</b>\n━━━━━━━━━━━━━━━━━━━━━━\nSelect a running file to stop:",
        reply_markup=build_selection_reply_keyboard(labels),
    )


@router.message(PanelStates.waiting_stop_target)
async def handle_stop_target(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_control"):
        await state.clear()
        return
    rec = extract_file_id_from_label(message.text or "", db)
    await state.clear()
    if not rec:
        await message.answer("⚠️ File not found.", reply_markup=build_main_reply_keyboard())
        return
    ok, msg = await engine.stop_script(rec["file_id"], persist_stopped=True)
    await message.answer(
        f"{'✅' if ok else '⚠️'} {msg}",
        reply_markup=build_main_reply_keyboard(),
    )


# ------------------------------------------------------------------------------
# 7. REMOVE FILE & DELETE ALL FILE (WITH CONFIRMATION)
# ------------------------------------------------------------------------------


@router.message(F.text == BTN_REMOVE_FILE)
async def btn_remove_file(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_delete"):
        await message.answer("⛔ Delete permission required.", reply_markup=build_main_reply_keyboard())
        return
    files = db.list_files()
    if not files:
        await message.answer("⚠️ No files to remove.", reply_markup=build_main_reply_keyboard())
        return
    labels = [format_file_selector_label(f, engine) for f in files]
    await state.set_state(PanelStates.waiting_remove_target)
    await message.answer(
        "♻️ <b>𝐑𝐞𝐦𝐨𝐯𝐞 𝐅𝐢𝐥𝐞</b>\n━━━━━━━━━━━━━━━━━━━━━━\nSelect a file to delete:",
        reply_markup=build_selection_reply_keyboard(labels),
    )


@router.message(PanelStates.waiting_remove_target)
async def handle_remove_target(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_delete"):
        await state.clear()
        return
    rec = extract_file_id_from_label(message.text or "", db)
    if not rec:
        await message.answer("⚠️ File not found.", reply_markup=build_main_reply_keyboard())
        return
    await state.set_state(PanelStates.waiting_remove_confirm)
    await state.update_data(remove_file_id=rec["file_id"])
    await message.answer(
        "⚠️ <b>CONFIRM FILE DELETION</b>\n"
        f"Delete <code>{escape_html(rec['original_filename'])}</code> (<code>{rec['file_id']}</code>), "
        "its venv, and its logs?",
        reply_markup=build_confirm_reply_keyboard("✅ 𝐂𝐨𝐧𝐟𝐢𝐫𝐦 𝐃𝐞𝐥𝐞𝐭𝐞"),
    )


@router.message(PanelStates.waiting_remove_confirm)
async def handle_remove_confirm(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "can_delete"):
        await state.clear()
        return
    if (message.text or "").strip() != "✅ 𝐂𝐨𝐧𝐟𝐢𝐫𝐦 𝐃𝐞𝐥𝐞𝐭𝐞":
        await state.clear()
        await message.answer("❌ Deletion cancelled.", reply_markup=build_main_reply_keyboard())
        return

    data = await state.get_data()
    file_id = data.get("remove_file_id")
    await state.clear()
    rec = db.get_file(file_id) if file_id else None
    if not rec:
        await message.answer("⚠️ Already removed.", reply_markup=build_main_reply_keyboard())
        return

    await engine.stop_script(file_id, persist_stopped=True)
    shutil.rmtree(rec["script_dir"], ignore_errors=True)
    shutil.rmtree(rec["venv_path"], ignore_errors=True)
    for log_file in LOGS_DIR.glob(f"{file_id}_*.log"):
        try:
            log_file.unlink()
        except OSError:
            pass
    db.delete_file(file_id)
    await message.answer(
        f"♻️ Deleted <code>{escape_html(rec['original_filename'])}</code>.",
        reply_markup=build_main_reply_keyboard(),
    )


@router.message(F.text == BTN_DELETE_ALL)
async def btn_delete_all(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "owner"):
        await message.answer("⛔ Owner-only critical action.", reply_markup=build_main_reply_keyboard())
        return
    count = db.count_files()
    if count == 0:
        await message.answer("⚠️ No files exist to delete.", reply_markup=build_main_reply_keyboard())
        return
    await state.set_state(PanelStates.waiting_delete_all_confirm)
    await message.answer(
        "🧨 <b>𝐃𝐞𝐥𝐞𝐭𝐞 𝐀𝐥𝐥 𝐅𝐢𝐥𝐞</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"This will stop all bots and permanently delete <b>{count}</b> file(s), venvs, and logs.",
        reply_markup=build_confirm_reply_keyboard("🧨 𝐂𝐨𝐧𝐟𝐢𝐫𝐦 𝐃𝐞𝐥𝐞𝐭𝐞 𝐀𝐥𝐥"),
    )


@router.message(PanelStates.waiting_delete_all_confirm)
async def handle_delete_all_confirm(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "owner"):
        await state.clear()
        return
    await state.clear()
    if (message.text or "").strip() != "🧨 𝐂𝐨𝐧𝐟𝐢𝐫𝐦 𝐃𝐞𝐥𝐞𝐭𝐞 𝐀𝐥𝐥":
        await message.answer("❌ Cancelled.", reply_markup=build_main_reply_keyboard())
        return

    for rec in db.list_files():
        fid = rec["file_id"]
        await engine.stop_script(fid, persist_stopped=True)
        shutil.rmtree(rec["script_dir"], ignore_errors=True)
        shutil.rmtree(rec["venv_path"], ignore_errors=True)
        for log_file in LOGS_DIR.glob(f"{fid}_*.log"):
            try:
                log_file.unlink()
            except OSError:
                pass
    db.delete_all_files()
    await message.answer("🧨 All hosted files and environments deleted.", reply_markup=build_main_reply_keyboard())


# ------------------------------------------------------------------------------
# 8. EDIT PANEL PHOTO & ADMIN SYSTEM
# ------------------------------------------------------------------------------


@router.message(F.text == BTN_EDIT_PHOTO)
async def btn_edit_photo(message: Message, state: FSMContext) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "owner"):
        await message.answer("⛔ Owner-only action.", reply_markup=build_main_reply_keyboard())
        return
    await state.set_state(PanelStates.waiting_panel_photo)
    await message.answer(
        "🖼️ <b>𝐄𝐝𝐢𝐭 𝐏𝐡𝐨𝐭𝐨</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Send a new banner photo, or tap <b>🗑️ 𝐑𝐞𝐬𝐞𝐭 𝐏𝐡𝐨𝐭𝐨</b> below.",
        reply_markup=build_selection_reply_keyboard(["🗑️ 𝐑𝐞𝐬𝐞𝐭 𝐏𝐡𝐨𝐭𝐨"]),
    )


@router.message(PanelStates.waiting_panel_photo)
async def handle_panel_photo_update(message: Message, state: FSMContext, bot: Bot) -> None:
    if not message.from_user or not has_permission(message.from_user.id, "owner"):
        await state.clear()
        return
    if (message.text or "").strip() == "🗑️ 𝐑𝐞𝐬𝐞𝐭 𝐏𝐡𝐨𝐭𝐨":
        await state.clear()
        db.set_setting("panel_photo_file_id", None)
        await send_dashboard(message, bot, prefix_text="✅ Banner photo reset.")
        return
    if not message.photo:
        await message.answer("⚠️ Send a photo or tap <b>🗑️ 𝐑𝐞𝐬𝐞𝐭 𝐏𝐡𝐨𝐭𝐨</b>.")
        return
    db.set_setting("panel_photo_file_id", message.photo[-1].file_id)
    await state.clear()
    await send_dashboard(message, bot, prefix_text="✅ Panel banner photo updated.")


@router.message(F.text == BTN_ALL_ADMIN)
async def btn_all_admin(message: Message, state: FSMContext) -> None:
    if not message.from_user or not get_authorized_user(message.from_user.id):
        return
    admins = db.list_admins()
    lines = ["👥 <b>𝐀𝐥𝐥 𝐀𝐝𝐦𝐢𝐧</b>", "━━━━━━━━━━━━━━━━━━━━━━"]
    for adm in admins:
        uid = adm["user_id"]
        badge = "👑 OWNER" if uid == OWNER_ID else "🛡️ ADMIN"
        perms = []
        if adm.get("can_upload"):
            perms.append("Upload")
        if adm.get("can_control"):
            perms.append("Run/Stop")
        if adm.get("can_delete"):
            perms.append("Delete")
        lines.append(f"• {badge} — <code>{uid}</code> | <code>{', '.join(perms)}</code>")

    if message.from_user.id == OWNER_ID:
        await state.set_state(PanelStates.waiting_admin_action)
        await message.answer(
            "\n".join(lines),
            reply_markup=build_selection_reply_keyboard(["➕ 𝐀𝐝𝐝 𝐀𝐝𝐦𝐢𝐧", "➖ 𝐑𝐞𝐦𝐨𝐯𝐞 𝐀𝐝𝐦𝐢𝐧"]),
        )
    else:
        await message.answer("\n".join(lines), reply_markup=build_main_reply_keyboard())


@router.message(PanelStates.waiting_admin_action)
async def handle_admin_action_choice(message: Message, state: FSMContext) -> None:
    if not message.from_user or message.from_user.id != OWNER_ID:
        await state.clear()
        return
    choice = (message.text or "").strip()
    if choice == "➕ 𝐀𝐝𝐝 𝐀𝐝𝐦𝐢𝐧":
        await state.set_state(PanelStates.waiting_add_admin)
        await state.update_data(admin_mode="add")
        await message.answer("Send the numeric Telegram User ID to add as Admin:", reply_markup=build_selection_reply_keyboard([]))
    elif choice == "➖ 𝐑𝐞𝐦𝐨𝐯𝐞 𝐀𝐝𝐦𝐢𝐧":
        await state.set_state(PanelStates.waiting_add_admin)
        await state.update_data(admin_mode="remove")
        await message.answer("Send the numeric Telegram User ID to remove:", reply_markup=build_selection_reply_keyboard([]))
    else:
        await state.clear()
        await message.answer("⚠️ Cancelled.", reply_markup=build_main_reply_keyboard())


@router.message(PanelStates.waiting_add_admin)
async def handle_admin_user_id_input(message: Message, state: FSMContext) -> None:
    if not message.from_user or message.from_user.id != OWNER_ID:
        await state.clear()
        return
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer("⚠️ Send numeric digits only.")
        return
    uid = int(raw)
    data = await state.get_data()
    mode = data.get("admin_mode", "add")
    await state.clear()

    if uid == OWNER_ID:
        await message.answer("👑 That ID is the Owner.", reply_markup=build_main_reply_keyboard())
        return

    if mode == "remove":
        removed = db.remove_admin(uid)
        await message.answer(
            f"{'✅ Removed' if removed else '⚠️ Not found'} admin <code>{uid}</code>.",
            reply_markup=build_main_reply_keyboard(),
        )
    else:
        db.add_admin(user_id=uid, added_by=OWNER_ID, can_upload=1, can_control=1, can_delete=1)
        await message.answer(
            f"✅ Added Admin <code>{uid}</code> with full admin permissions.",
            reply_markup=build_main_reply_keyboard(),
        )


# ==============================================================================
# LIFECYCLE & RAILWAY SIGTERM GRACEFUL SHUTDOWN
# ==============================================================================


async def main() -> None:
    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    engine.set_bot(bot)

    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def _signal_handler(sig_name: str) -> None:
        logger.info("Received %s — initiating graceful shutdown...", sig_name)
        stop_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _signal_handler, sig.name)
        except NotImplementedError:
            pass

    logger.info("Booting AGHORI PREMIUM HOSTING BOARD | DataDir=%s | Owner=%d", DATA_DIR, OWNER_ID)
    recovered_count = await engine.recover_enabled_processes()
    logger.info("Auto-recovered %d previously enabled bot process(es).", recovered_count)

    polling_task = asyncio.create_task(dp.start_polling(bot, handle_signals=False))

    try:
        await stop_event.wait()
    finally:
        polling_task.cancel()
        try:
            await polling_task
        except asyncio.CancelledError:
            pass
        await engine.shutdown_all()
        await bot.session.close()
        logger.info("AGHORI PREMIUM HOSTING BOARD shutdown complete.")


if __name__ == "__main__":
    asyncio.run(main())
