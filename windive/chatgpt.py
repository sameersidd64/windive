"""Your ChatGPT plan instead of an API key, through the Codex program you signed in to.

The engine's `chatgpt` provider does the talking: it starts `codex app-server`
with its shell, browser, plugins and MCP servers switched off and never reads
your sign-in. It refuses every Codex on Windows because it can only check Unix
file owners. Here the check is the signature: Codex runs only when Windows
confirms that OpenAI signed the file.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import threading
from pathlib import Path

from freefall.providers import chatgpt as engine
from freefall.providers.base import ProviderError

VENDOR = "chatgpt"
SIGNER = "OpenAI"
INSTALL = "Codex is not installed. Get it from developers.openai.com/codex, then run: codex login"
SIGN_IN = "Codex is not signed in. In a terminal, run: codex login. Then choose Sign in with ChatGPT."
NOTE = "your ChatGPT plan, no API key"
FIRST = "terra"  # quick enough to follow along
NO_WINDOW = 0x08000000
KEEP = (
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
    "USERNAME", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "CODEX_HOME", "HTTPS_PROXY", "HTTP_PROXY",
    "NO_PROXY", "ALL_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR",
)  # fmt: skip
_signed: dict[tuple[str, int, int], bool] = {}
_lock = threading.Lock()
_argv: list[str] | None = None  # checked once per run of WinDive: it takes seconds


def child_env() -> dict[str, str]:
    """What Codex needs to run and reach the network. No API keys."""
    env = {k: v for k, v in os.environ.items() if k.upper() in KEEP}
    root = env.get("SYSTEMROOT") or env.get("SystemRoot") or r"C:\Windows"
    return env | {"PATH": rf"{root}\System32;{root}"}


def candidates() -> list[Path]:
    """Every native codex.exe worth a look: the one behind the `codex` command first."""
    out: list[Path] = []
    for found in (shutil.which("codex.exe"), shutil.which("codex.cmd")):
        if not found or not os.path.isabs(found) or Path(found).parent.resolve() == Path.cwd():
            continue
        path = Path(found)
        if path.suffix.lower() == ".exe":
            out.append(path)
        else:  # npm's shim: the program is inside the package
            package = path.parent / "node_modules" / "@openai" / "codex"
            out += sorted(package.glob("**/vendor/*windows*/**/codex.exe"))
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    out += [local / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe", local / "Programs" / "codex" / "codex.exe"]
    out += sorted((local / "Microsoft" / "WinGet" / "Packages").glob("OpenAI.Codex*/codex*.exe"))
    return [p for p in out if p.is_file()]


def signed_by_openai(path: Path) -> bool:
    """Ask Windows whether the file is intact and whose signature it carries."""
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    with _lock:
        if key not in _signed:
            script = (
                "$s = Get-AuthenticodeSignature -LiteralPath $env:WINDIVE_FILE;"
                "if ($s.Status -eq 'Valid') { $s.SignerCertificate.GetNameInfo('SimpleName', $false) }"
            )
            powershell = rf"{os.environ.get('SystemRoot', r'C:\Windows')}\System32\WindowsPowerShell\v1.0\powershell.exe"
            try:
                name = subprocess.run(
                    [powershell, "-NoProfile", "-NonInteractive", "-Command", script],
                    capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW,
                    env=child_env() | {"WINDIVE_FILE": str(path)},
                ).stdout.strip()  # fmt: skip
            except (OSError, subprocess.SubprocessError):
                return False
            _signed[key] = name.split(" ")[0] == SIGNER
        return _signed[key]


def find() -> str | None:
    return next((str(p) for p in candidates() if signed_by_openai(p)), None)


def installed() -> bool:
    """Quick: is there a Codex at all? (The signature is checked before it runs.)"""
    return bool(candidates())


def _run(argv: list[str], timeout: float = 20):
    try:
        return subprocess.run(
            argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            stdin=subprocess.DEVNULL, env=child_env(), cwd=str(Path.home()), creationflags=NO_WINDOW,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return None


class WindowsProcess(engine.ProcessTransport):
    """codex.exe without a console window."""

    async def start(self) -> None:
        try:
            self.proc = await asyncio.create_subprocess_exec(
                *self.argv, cwd=self.cwd, env=self.env, limit=32 * 1024 * 1024, creationflags=NO_WINDOW,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )  # fmt: skip
        except OSError as exc:
            raise ProviderError(f"Codex did not start: {exc.strerror or exc}") from exc
        self._err_task = asyncio.create_task(self._drain_stderr())


class ChatGPT(engine.ChatGPTProvider):
    def _launch(self) -> list[str]:
        global _argv
        if _argv is None:
            codex = find()
            if codex is None:
                raise ProviderError(INSTALL if not installed() else "This Codex is not signed by OpenAI, so it was not run.")
            _argv = engine.launch_argv(codex, _run)
        self._argv = _argv
        return _argv

    async def _client(self):
        try:
            return await super()._client()
        except ProviderError as exc:
            if "not signed in" in str(exc):
                raise ProviderError(SIGN_IN) from None
            raise

    async def models(self) -> list[dict]:
        """The models this plan may use that can see a screen."""
        client = await self._client()
        page = await client.request("model/list", {}, timeout=20)
        rows = page.get("data") if isinstance(page, dict) else None
        out = []
        for m in rows or []:
            if not isinstance(m, dict) or m.get("hidden") or not m.get("id"):
                continue
            if "image" not in (m.get("inputModalities") or ["image"]):
                continue
            out.append({"spec": f"{VENDOR}:{m['id']}", "name": str(m.get("displayName") or m["id"]), "note": NOTE})
        return sorted(out, key=lambda m: FIRST not in m["spec"])


def create(model: str, home: Path) -> ChatGPT:
    return ChatGPT(
        model, workdir=str(home / "chatgpt"), effort="low",
        transport_factory=lambda argv, cwd: WindowsProcess(argv, cwd, child_env()),
    )  # fmt: skip


async def close() -> None:
    await engine.close_all()
