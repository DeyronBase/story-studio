"""Google Flow через свои экземпляры flow-mcp (сторонний, ISC — tools/flow-mcp/NOTICE.md).

Аккаунты Flow — свои у программы (не ASTRA): у каждого свой профиль Chrome, своя папка с токеном и свой порт.
Программа запускает flow-mcp сама, только на 127.0.0.1. Вход в Google — только сам пользователь, в окне Chrome.
Список аккаунтов (без почты и паролей) — <папка данных>/flow/accounts.json.
Картинки Flow — 0 кредитов; видео тратит кредиты, поэтому у каждого клипа есть max_credits из настроек.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from .config import data_dir
from .logs import remember_secret
from .procs import NO_WINDOW

log = logging.getLogger("storystudio.flow")
BASE_PORT = 8820  # 8795+ — flow-mcp ASTRA, 8810 — vids-mcp
BASE_CDP = 9360


def tool_dir() -> Path:
    """Какой flow-mcp работает: обновлённый или починенный пользователем (flow_program.py), иначе — из установщика."""
    a = active_version()
    return root() / "program" / a["dir"] if a else bundled_dir()


def bundled_stamp() -> str:
    """Какая версия flow-mcp приехала с программой."""
    try:
        return (bundled_dir() / "version.json").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def active_version() -> dict[str, Any] | None:
    """Своя версия пользователя. Новая версия Story Studio привозит свежий flow-mcp — прежняя своя тогда не нужна."""
    try:
        a = json.loads((root() / "program" / "active.json").read_text(encoding="utf-8"))
        d = root() / "program" / a["dir"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if a.get("bundled") != bundled_stamp() or not (d / "dist" / "core.js").is_file():
        return None
    if not (d / "node_modules").exists():  # программу перенесли в другую папку
        try:
            from .flow_program import _link_modules
            _link_modules(d)
        except OSError:
            return None
    return a


def bundled_dir() -> Path:
    """flow-mcp из установщика: рядом с сервером (папка flow-mcp), в исходниках — tools/flow-mcp."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent.parent / "flow-mcp"
    return Path(__file__).resolve().parents[3] / "tools" / "flow-mcp"


def node_exe() -> str | None:
    """Node.js из установщика (flow-mcp/node.exe), иначе установленный в системе."""
    own = bundled_dir() / "node.exe"
    return str(own) if own.is_file() else shutil.which("node")


def root() -> Path:
    return data_dir() / "flow"


def home(n: int = 1) -> Path:
    """Папка аккаунта: первый — сама папка flow (так он заведён с самого начала), остальные — acc2, acc3…"""
    return root() if n == 1 else root() / f"acc{n}"


def _pid_alive(pid: int) -> bool:
    import ctypes
    k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def _read_pid(n: int) -> int | None:
    try:
        return int((home(n) / "flow-mcp.pid").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


# ---- журнал заказов: что уже отправлено во Flow. После перезапуска программы задание не отправляет заказ заново,
# а ждёт тот же (если flow-mcp жив) — повторных картинок и, главное, повторно оплаченных видео не бывает.

def _ledger_file() -> Path:
    return data_dir() / "flow" / "ledger.json"


_ledger_lock = threading.Lock()


def ledger_get() -> dict[str, Any]:
    try:
        return json.loads(_ledger_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def ledger_put(updates: dict[str, Any | None]) -> None:
    with _ledger_lock:
        d = ledger_get()
        for k, v in updates.items():
            if v is None:
                d.pop(k, None)
            else:
                d[k] = v
        from .script import write_json
        write_json(_ledger_file(), d)


def stop_idle() -> None:
    """При закрытии программы: Flow закрывается, только если в нём не идёт наша работа. Иначе он доделает её,
    а следующий запуск подхватит готовое по журналу."""
    busy = {int(v.get("n", 0)) for v in ledger_get().values()}
    for a in load_accounts():
        if a["n"] not in busy:
            get(a["n"]).stop()


class NotStarted(RuntimeError):
    """Windows не дала запустить flow-mcp — дело не в его коде."""


class Flow:
    """Один аккаунт: свой flow-mcp и свой Chrome."""

    def __init__(self, n: int = 1) -> None:
        self.n = n
        self.port = BASE_PORT + n - 1
        self.cdp = BASE_CDP + n - 1
        self.pid: int | None = None
        self.lock = threading.Lock()

    def installed(self) -> bool:
        return (tool_dir() / "dist" / "core.js").is_file() and (tool_dir() / "studio_server.mjs").is_file()

    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def alive(self) -> bool:
        try:
            r = httpx.get(self.url() + "/api/health", timeout=1.5)
            return r.status_code == 200 and r.json().get("name") == "flow-mcp"
        except (httpx.HTTPError, ValueError):
            return False

    def ours(self) -> bool:
        """flow-mcp этого аккаунта запущен нами — сейчас или до перезапуска сервера (тогда подхватываем, а не открываем Flow заново)."""
        if self.pid and _pid_alive(self.pid):
            return True
        pid = _read_pid(self.n)
        if pid and _pid_alive(pid) and self.alive():
            self.pid = pid
            return True
        return False

    def token(self) -> str:
        t = (home(self.n) / "token").read_text(encoding="utf-8").strip()
        remember_secret(t)
        return t

    def start(self, program: Path | None = None) -> str:
        """program — проверить другую версию flow-mcp (flow_program.py); обычно — tool_dir()."""
        with self.lock:
            if self.ours() and self.alive():
                return "уже запущен"
            if self.alive():
                raise RuntimeError(f"порт {self.port} занят другим flow-mcp")
            if not self.installed():
                raise RuntimeError("flow-mcp не установлен (tools/flow-mcp)")
            node = node_exe()
            if not node:
                raise RuntimeError("не найден Node.js")
            h = home(self.n)
            (h / "out").mkdir(parents=True, exist_ok=True)
            env = {**os.environ, "FLOW_MCP_PORT": str(self.port), "FLOW_MCP_HOME": str(h), "FLOW_MCP_OUTPUT": str(h / "out"),
                   "FLOW_MCP_CDP_PORT": str(self.cdp)}
            for k in ("FLOW_MCP_PROFILE", "FLOW_MCP_PROXY", "FLOW_MCP_PROXY_USER", "FLOW_MCP_PROXY_PASS", "FLOW_MCP_PROJECT"):
                env.pop(k, None)
            log_path = Path(os.environ.get("TEMP", h)) / f"storystudio-flow-mcp-{self.n}.log"
            d = program or tool_dir()
            # flow-mcp живёт отдельно от сервера: перезапуск сервера не закрывает Flow и не обрывает заказы —
            # новый сервер подхватывает его по pid-файлу. Закрывается он, когда работы во Flow нет (stop_idle).
            # Флаг 0x01000000 отделяет его и от группы процессов программы; где Windows это запрещает — запуск без флага.
            launcher = ("import subprocess,sys\n"
                        f"o=open({str(log_path)!r},'ab')\n"
                        "def go(f): return subprocess.Popen(sys.argv[1:],stdin=subprocess.DEVNULL,stdout=o,stderr=subprocess.STDOUT,creationflags=f)\n"
                        "try: p=go(0x08000000|0x00000200|0x01000000)\n"
                        "except PermissionError: p=go(0x08000000|0x00000200)\n"
                        "print(p.pid)")
            try:
                r = subprocess.run([sys.executable, "-c", launcher, node, str(d / "studio_server.mjs")], cwd=d, env=env,
                                   capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
                if not r.stdout.strip():
                    raise ValueError((r.stderr.strip().splitlines() or ["нет ответа"])[-1][:200])
                self.pid = int(r.stdout.strip().splitlines()[-1])
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                raise NotStarted(f"flow-mcp не запустился: {e}")
            (h / "flow-mcp.pid").write_text(str(self.pid), encoding="utf-8")
            for _ in range(60):
                if not _pid_alive(self.pid):
                    raise RuntimeError("flow-mcp сразу завершился — см. storystudio-flow-mcp.log")
                if self.alive():
                    return "запущен"
                threading.Event().wait(0.25)
            raise RuntimeError("flow-mcp не ответил")

    def stop(self) -> None:
        with self.lock:
            pid = self.pid or _read_pid(self.n)
            if pid and _pid_alive(pid):  # вместе с его Chrome
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
            self.pid = None
            (home(self.n) / "flow-mcp.pid").unlink(missing_ok=True)

    def call(self, method: str, body: dict[str, Any] | None = None, timeout: float = 180) -> Any:
        if not self.ours():
            raise RuntimeError("flow-mcp не запущен программой")
        try:
            r = httpx.post(f"{self.url()}/api/{method}", json=body or {}, headers={"x-flow-token": self.token()}, timeout=timeout)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:  # запрос не ушёл — повторять безопасно
            raise RuntimeError(f"flow-mcp не отвечает ({type(e).__name__})")
        except httpx.HTTPError as e:
            if method == "generate":
                # заказ мог уйти во Flow, а номера заказов мы не получили: автоматический повтор заказал бы (и оплатил) его снова
                from .worker import Permanent
                raise Permanent("Flow: связь оборвалась после отправки заказа — он мог уйти. Проверьте во Flow, что уже "
                                "сделано, и повторите задание вручную")
            raise RuntimeError(f"связь с flow-mcp оборвалась ({type(e).__name__})")
        try:
            j = r.json()
        except ValueError:
            j = {"error": r.text[:200]}
        if r.status_code != 200:
            raise RuntimeError(j.get("error", f"ошибка {r.status_code}"))
        return j


# ---- аккаунты

_flows: dict[int, Flow] = {}
_acc_lock = threading.Lock()


def _file() -> Path:
    return root() / "accounts.json"


def load_accounts() -> list[dict[str, Any]]:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        acc = [a for a in data.get("accounts", []) if isinstance(a, dict) and isinstance(a.get("n"), int)]
    except (OSError, ValueError):
        acc = []
    if not acc and (root() / "token").exists():  # первый аккаунт был заведён до списка аккаунтов
        acc = [{"n": 1, "on": True, "check": None, "credits": None, "checked_at": None}]
    return acc


def save_accounts(acc: list[dict[str, Any]]) -> None:
    root().mkdir(parents=True, exist_ok=True)
    tmp = _file().with_suffix(".tmp")
    tmp.write_text(json.dumps({"accounts": acc}, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_file())


def get(n: int = 1) -> Flow:
    with _acc_lock:
        if n not in _flows:
            _flows[n] = Flow(n)
        return _flows[n]


def view(a: dict[str, Any]) -> dict[str, Any]:
    """Для экрана настроек — без почты."""
    return {"n": a["n"], "on": bool(a.get("on", True)), "credits": a.get("credits"), "checkedAt": a.get("checked_at"),
            "check": a.get("check"), "proxy": False, "exhaustedUntil": 0, "running": get(a["n"]).ours(),
            "plan": a.get("plan"), "can1080": can_1080(a), "creditsReset": ru_date(a.get("credits_reset"))}


MONTHS = {"Jan": "января", "Feb": "февраля", "Mar": "марта", "Apr": "апреля", "May": "мая", "Jun": "июня", "Jul": "июля",
          "Aug": "августа", "Sep": "сентября", "Oct": "октября", "Nov": "ноября", "Dec": "декабря"}


def ru_date(t: str | None) -> str | None:
    """«Jan 11 at 12:23 PM» → «11 января в 12:23»."""
    import re
    m = re.match(r"(\w{3})\w* (\d+)(?: at (\d+):(\d+) ?([AP]M))?", t or "")
    if not m:
        return t
    out = f"{m[2]} {MONTHS.get(m[1], m[1])}"
    if m[3]:
        h = int(m[3]) % 12 + (12 if m[5] == "PM" else 0)
        out += f" в {h:02d}:{m[4]}"
    return out


def _update(n: int, **patch: Any) -> dict[str, Any]:
    with _acc_lock:
        acc = load_accounts()
        for a in acc:
            if a["n"] == n:
                a.update(patch)
                save_accounts(acc)
                return a
    raise KeyError(n)


def check(n: int) -> dict[str, Any]:
    """Запускает flow-mcp аккаунта и спрашивает Flow: вошли ли и сколько кредитов."""
    f = get(n)
    f.start()
    st = f.call("status", {"detailed": True}, timeout=300).get("flow", {})  # подробно — со входом в проект и остатком кредитов
    signed = bool(st.get("signedIn"))
    extra: dict[str, Any] = {}
    if signed and st.get("credits_remaining") is not None:
        extra["credits"] = st["credits_remaining"]
    if signed and st.get("plan"):  # тариф и сброс кредитов — из панели «Account details» во Flow
        extra["plan"] = plan_name(st.get("plan"))
    if signed and st.get("credits_reset"):
        extra["credits_reset"] = st["credits_reset"]
    return _update(n, check="ok" if signed else "login", checked_at=int(time.time()), **extra)


def plan_name(raw: Any) -> str:
    """Тариф Google AI по надписи Flow → free | pro | ultra."""
    t = str(raw or "").lower()
    return "ultra" if "ultra" in t else "pro" if "pro" in t else "plus" if "plus" in t else "free"


# что даёт тариф (по справке Flow): увеличение видео до 1080p — платные тарифы, 4K — Ultra
PLAN_CAN = {"free": {"1080p": False}, "pro": {"1080p": True}, "ultra": {"1080p": True}}  # plus — узнаём по первому видео


def can_1080(a: dict[str, Any]) -> bool | None:
    """Может ли аккаунт отдавать 1080p: сначала то, что показало настоящее скачивание, потом тариф; None — неизвестно."""
    if a.get("got_1080") is not None:
        return bool(a["got_1080"])
    return PLAN_CAN.get(a.get("plan") or "", {}).get("1080p")


def note_download(n: int, path: str, wanted_1080: bool) -> None:
    """После скачивания видео: какой высоты оно пришло — так и узнаём, даёт ли аккаунт 1080p."""
    if not wanted_1080:
        return
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=height", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
        _update(n, got_1080=int(out.stdout.strip() or 0) >= 1080)
    except (OSError, ValueError, subprocess.SubprocessError, KeyError):
        pass


def refresh_stale(max_age: int = 600) -> None:
    """Кредиты и тариф включённых аккаунтов, если проверка старше max_age секунд (вкладка Flow, после работы)."""
    now = time.time()
    for a in load_accounts():
        if a.get("on", True) and get(a["n"]).ours() and (a.get("checked_at") or 0) < now - max_age:
            try:
                check(a["n"])
            except Exception as e:  # noqa: BLE001 — обновление сведений не должно ронять экран
                log.warning("Flow аккаунт %s: %s", a["n"], e)


def add() -> dict[str, Any]:
    """Новый аккаунт: свой профиль Chrome; окно Flow открывается, чтобы пользователь вошёл."""
    with _acc_lock:
        acc = load_accounts()
        n = max([a["n"] for a in acc], default=0) + 1
        acc.append({"n": n, "on": True, "check": "login", "credits": None, "checked_at": None})
        save_accounts(acc)
    signin(n)
    return next(a for a in load_accounts() if a["n"] == n)


def signin(n: int) -> dict[str, Any]:
    f = get(n)
    f.start()
    st = f.call("status", {}, timeout=240).get("flow", {})
    f.call("window", {"show": True}, timeout=30)
    return st


def set_on(n: int, on: bool) -> dict[str, Any]:
    a = _update(n, on=on)
    if not on:
        get(n).stop()
    return a


def pick(settings: dict[str, Any]) -> Flow:
    """Аккаунт для работы: первый включённый, где выполнен вход и есть кредиты (или кредиты не важны — картинки бесплатны)."""
    acc = [a for a in load_accounts() if a.get("on", True)]
    if not acc:
        raise RuntimeError("нет включённых аккаунтов Flow — добавьте аккаунт: Настройки → Google Flow")
    if settings.get("flow_video_res") == "1080p":  # сначала аккаунты, чей тариф даёт 1080p
        acc.sort(key=lambda a: {True: 0, None: 1, False: 2}[can_1080(a)])
    for a in acc:
        try:
            a = check(a["n"])
        except RuntimeError as e:
            log.warning("Flow аккаунт %s: %s", a["n"], e)
            continue
        if a.get("check") == "ok":
            f = get(a["n"])
            apply_pace(f, settings)
            return f
    raise RuntimeError("ни в одном аккаунте Flow не выполнен вход — Настройки → Google Flow → Войти")


def stop_all() -> None:
    for f in list(_flows.values()):
        f.stop()


# ---- модели и качество (как в ASTRA: pipeline/adapters/flow.py — FLOW_LABELS, CLIP_CREDITS)

# Подписи — как в меню моделей Flow (flow-mcp выбирает пункт, содержащий подпись). Решение 2026-12-11:
# ведущий — Nano Banana 3 (точнее), сцены — Nano Banana 2.1; видео фона — Veo 3.1 (дешевле), видео ведущего — качественнее.
IMAGE_MODELS = {"nano_banana_3": "Nano Banana 3", "nano_banana_21": "Nano Banana 2.1", "nano_banana_pro": "Nano Banana 3",  # Pro ушла из Flow 22.12.2026
                "nano_banana_2_lite": "2 Lite", "nano_banana_2": "Nano Banana 2.1"}  # nano_banana_2 — старое значение настройки
BG_VIDEO_MODEL = "veo_31_lite"  # видео фона — всегда Veo 3.1 Lite (≈10 кредитов, 8 с); Omni — только ведущему
VIDEO_MODELS = {"omni_flash": "Omni", "veo_31_lite": "Veo 3.1 - Lite", "veo_31_fast": "Veo 3.1 - Fast", "veo_31_quality": "Veo 3.1 - Quality"}
# пауза между парами картинок — не больше 10 с (пользователь 2026-12-14); p5 — старое значение настройки, теперь как p4
PAUSES = {"p1": (0.5, 2), "p2": (2, 4), "p3": (4, 7), "p4": (6, 10), "p5": (6, 10)}


def image_opts(s: dict[str, Any], host: bool = False) -> dict[str, Any]:
    """Параметры картинки из настроек программы. 0 кредитов: платная картинка не начнётся. host — картинки ведущего."""
    key = s.get("flow_host_image_model", "nano_banana_3") if host else s.get("flow_image_model", "nano_banana_21")
    label = IMAGE_MODELS.get(key)
    return {"type": "image", "aspect_ratio": s.get("flow_aspect", "16:9"), "max_credits": 0, **({"model": label} if label else {})}


def video_opts(s: dict[str, Any], host: bool = False) -> dict[str, Any]:
    """Параметры видео из настроек программы: модель, разрешение и длина задаются ЯВНО всегда.
    host — видео ведущего (своя модель и качество), иначе видео фона."""
    if host:
        s = {**s, "flow_video_model": s.get("flow_host_video_model", "omni_flash"), "flow_video_res": s.get("flow_host_video_res", "1080p")}
    else:
        # ПРАВИЛО ПОЛЬЗОВАТЕЛЯ (повторено много раз): Omni Flash — только для ведущего; всё видео фона — Veo 3.1 Lite,
        # что бы ни стояло в общей настройке
        s = {**s, "flow_video_model": BG_VIDEO_MODEL}
    key = s.get("flow_video_model", BG_VIDEO_MODEL)
    out: dict[str, Any] = {"type": "video", "model": VIDEO_MODELS.get(key, "Omni"), "aspect_ratio": s.get("flow_aspect", "16:9"),
                           "max_credits": int(s.get("flow_clip_credits", 30))}
    res = s.get("flow_video_res", "720p")
    if key == "omni_flash":  # у Omni своя длина 4–10 с и 360p/720p
        out["resolution"] = "720p" if res == "1080p" else res
        out["duration"] = int(s.get("flow_video_seconds", 8))
    else:  # Veo — всегда 8 с, 720p; задаётся явно (правило: модель и разрешение — всегда)
        out["resolution"] = "720p"
        out["duration"] = 8
    if res == "1080p":  # Flow делает 720p и бесплатно увеличивает до 1080p при скачивании, если аккаунт это позволяет
        out["download_quality"] = "upscaled"
    return out


def apply_pace(f: Flow, s: dict[str, Any]) -> None:
    """Темп из настроек (картинок одновременно, пауза между заказами) — flow-mcp принимает его на ходу."""
    lo, hi = PAUSES.get(s.get("flow_pause", "p3"), PAUSES["p3"])
    f.call("pace", {"inflight": int(s.get("flow_inflight", 2)), "pause_min_s": lo, "pause_max_s": hi}, timeout=30)
