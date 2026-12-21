"""Optional downloads for BIT: voice (whisper.cpp) and local brain (llama.cpp).

This is the only module allowed to use the network. It runs only after the user
approves downloads; everything is pinned, SHA-256 checked, never auto-updates, and
stored under %LOCALAPPDATA%\\ProjectHub\\jexter.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

_HEADROOM = 50 * 1024 * 1024
_CHUNK = 256 * 1024
_USER_AGENT = "ProjectHub-BIT/1.0"

# Pinned to whisper.cpp nightly b5907: the stable tags publish no Windows binaries.
RUNTIME_TAG = "b5907"
RUNTIME_URL = (
    "https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip"
)
RUNTIME_SHA256 = "ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b"
RUNTIME_SIZE = 9_168_428
RUNTIME_MEMBERS = (
    "whisper-cli.exe",
    "whisper.dll",
    "ggml.dll",
    "ggml-base.dll",
    "ggml-cpu-alderlake.dll",
    "ggml-cpu-cannonlake.dll",
    "ggml-cpu-cascadelake.dll",
    "ggml-cpu-haswell.dll",
    "ggml-cpu-icelake.dll",
    "ggml-cpu-sandybridge.dll",
    "ggml-cpu-skylakex.dll",
    "ggml-cpu-sse42.dll",
    "ggml-cpu-x64.dll",
)

# Pinned llama.cpp nightly (v1.2.0 stable assets ship no Windows binaries). Only the
# CPU completion tool and its DLLs are extracted, under runtime\brain so DLL names
# shared with whisper.cpp never collide.
BRAIN_RUNTIME_TAG = "b13368"
BRAIN_RUNTIME_URL = (
    "https://github.com/ggml-org/llama.cpp/releases/download/b13368/"
    "llama-b13368-bin-win-cpu-x64.zip"
)
BRAIN_RUNTIME_SHA256 = "6ddc1b22f4d41c191097cb1474e6ccc64d76f006c2b178cb04c61e64cddc103f"
BRAIN_RUNTIME_SIZE = 27_446_602
BRAIN_RUNTIME_MEMBERS = (
    "llama-completion.exe",
    "llama-completion-impl.dll",
    "llama.dll",
    "llama-common.dll",
    "ggml.dll",
    "ggml-base.dll",
    "libomp.dll",
    "ggml-cpu-alderlake.dll",
    "ggml-cpu-cannonlake.dll",
    "ggml-cpu-cascadelake.dll",
    "ggml-cpu-cooperlake.dll",
    "ggml-cpu-haswell.dll",
    "ggml-cpu-icelake.dll",
    "ggml-cpu-ivybridge.dll",
    "ggml-cpu-piledriver.dll",
    "ggml-cpu-sandybridge.dll",
    "ggml-cpu-sapphirerapids.dll",
    "ggml-cpu-skylakex.dll",
    "ggml-cpu-sse42.dll",
    "ggml-cpu-x64.dll",
    "ggml-cpu-zen4.dll",
)

# Pinned to a commit, not "main", so the hashes below can never drift.
_MODEL_BASE = (
    "https://huggingface.co/ggerganov/whisper.cpp/resolve/"
    "5359861c739e955e79d9a303bcbc70fb988958b1"
)


@dataclass(frozen=True)
class SpeechModel:
    id: str
    name: str
    size: int
    sha256: str
    filename: str
    note: str = ""

    @property
    def url(self) -> str:
        return f"{_MODEL_BASE}/{self.filename}"


@dataclass(frozen=True)
class BrainModel:
    id: str
    name: str
    size: int
    sha256: str
    filename: str
    url: str
    note: str = ""


SPEECH_MODELS: tuple[SpeechModel, ...] = (
    SpeechModel(
        "tiny.en",
        "Tiny (English)",
        77_704_715,
        "921e4cf8686fdd993dcd081a5da5b6c365bfde1162e72b08d75ac75289920b1f",
        "ggml-tiny.en.bin",
        "Fastest · least accurate",
    ),
    SpeechModel(
        "base.en",
        "Base (English)",
        147_964_211,
        "a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002",
        "ggml-base.en.bin",
        "Recommended balance",
    ),
    SpeechModel(
        "small.en",
        "Small (English)",
        487_614_201,
        "c6138d6d58ecc8322097e0f987c32f1be8bb0a18532a3f88f734d1bbf9c41e5d",
        "ggml-small.en.bin",
        "Slowest · most accurate",
    ),
)

BRAIN_MODELS: tuple[BrainModel, ...] = (
    BrainModel(
        "qwen3-0.6b",
        "Qwen3 0.6B",
        639_446_688,
        "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031",
        "Qwen3-0.6B-Q8_0.gguf",
        "https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/"
        "23749fefcc72300e3a2ad315e1317431b06b590a/Qwen3-0.6B-Q8_0.gguf",
        "Fastest · simple requests",
    ),
    BrainModel(
        "qwen3-1.7b",
        "Qwen3 1.7B",
        1_834_426_016,
        "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a",
        "Qwen3-1.7B-Q8_0.gguf",
        "https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/"
        "90862c4b9d2787eaed51d12237eafdfe7c5f6077/Qwen3-1.7B-Q8_0.gguf",
        "Recommended balance",
    ),
    BrainModel(
        "qwen3-4b",
        "Qwen3 4B",
        2_497_280_256,
        "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5",
        "Qwen3-4B-Q4_K_M.gguf",
        "https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/"
        "bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q4_K_M.gguf",
        "Smartest · slowest on CPU",
    ),
)

Progress = Callable[[int, int], None]
Cancelled = Callable[[], bool]


class DownloadError(Exception):
    """A download or install failed; the message is safe to show the user."""


class DownloadCancelled(DownloadError):
    pass


# ----------------------------------------------------------------------- paths


def data_dir(base: Path | None = None) -> Path:
    if base is not None:
        return Path(base)
    local_app_data = os.environ.get("LOCALAPPDATA")
    root = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return root / "ProjectHub" / "jexter"


def models_dir(base: Path | None = None) -> Path:
    return data_dir(base) / "models"


def runtime_dir(base: Path | None = None) -> Path:
    return data_dir(base) / "runtime"


def whisper_exe(base: Path | None = None) -> Path:
    return runtime_dir(base) / "whisper-cli.exe"


def model_path(model: SpeechModel, base: Path | None = None) -> Path:
    return models_dir(base) / model.filename


def brain_runtime_dir(base: Path | None = None) -> Path:
    return runtime_dir(base) / "brain"


def brain_exe(base: Path | None = None) -> Path:
    return brain_runtime_dir(base) / "llama-completion.exe"


def brain_models_dir(base: Path | None = None) -> Path:
    return models_dir(base) / "brain"


def brain_model_path(model: BrainModel, base: Path | None = None) -> Path:
    return brain_models_dir(base) / model.filename


def _active_file(base: Path | None = None) -> Path:
    return data_dir(base) / "active.json"


def _consent_file(base: Path | None = None) -> Path:
    return data_dir(base) / "consent.json"


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def _read_json(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _set_active(key: str, value: str | None, base: Path | None = None) -> None:
    payload = _read_json(_active_file(base))
    if value is None:
        payload.pop(key, None)
    else:
        payload[key] = value
    _write_json(_active_file(base), payload)


# ------------------------------------------------------------------- install state


def runtime_installed(base: Path | None = None) -> bool:
    folder = runtime_dir(base)
    return all((folder / name).is_file() for name in RUNTIME_MEMBERS)


def model_installed(model: SpeechModel, base: Path | None = None) -> bool:
    path = model_path(model, base)
    try:
        return path.is_file() and path.stat().st_size == model.size
    except OSError:
        return False


def installed_models(base: Path | None = None) -> tuple[SpeechModel, ...]:
    return tuple(model for model in SPEECH_MODELS if model_installed(model, base))


def active_model(base: Path | None = None) -> SpeechModel | None:
    wanted = _read_json(_active_file(base)).get("speech")
    for model in SPEECH_MODELS:
        if model.id == wanted and model_installed(model, base):
            return model
    return next(iter(installed_models(base)), None)


def set_active_model(model_id: str, base: Path | None = None) -> SpeechModel:
    model = next((item for item in SPEECH_MODELS if item.id == model_id), None)
    if model is None or not model_installed(model, base):
        raise DownloadError("That voice model isn't downloaded yet.")
    _set_active("speech", model.id, base)
    return model


def voice_ready(base: Path | None = None) -> bool:
    return runtime_installed(base) and active_model(base) is not None


def remove_model(model: SpeechModel, base: Path | None = None) -> None:
    path = model_path(model, base)
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise DownloadError(f"Couldn't remove the model: {exc.strerror or exc}") from exc
    if _read_json(_active_file(base)).get("speech") == model.id:
        _set_active("speech", None, base)


def brain_runtime_installed(base: Path | None = None) -> bool:
    folder = brain_runtime_dir(base)
    return all((folder / name).is_file() for name in BRAIN_RUNTIME_MEMBERS)


def brain_model_installed(model: BrainModel, base: Path | None = None) -> bool:
    path = brain_model_path(model, base)
    try:
        return path.is_file() and path.stat().st_size == model.size
    except OSError:
        return False


def installed_brain_models(base: Path | None = None) -> tuple[BrainModel, ...]:
    return tuple(model for model in BRAIN_MODELS if brain_model_installed(model, base))


def active_brain(base: Path | None = None) -> BrainModel | None:
    wanted = _read_json(_active_file(base)).get("brain")
    for model in BRAIN_MODELS:
        if model.id == wanted and brain_model_installed(model, base):
            return model
    return next(iter(installed_brain_models(base)), None)


def set_active_brain(model_id: str, base: Path | None = None) -> BrainModel:
    model = next((item for item in BRAIN_MODELS if item.id == model_id), None)
    if model is None or not brain_model_installed(model, base):
        raise DownloadError("That brain model isn't downloaded yet.")
    _set_active("brain", model.id, base)
    return model


def brain_ready(base: Path | None = None) -> bool:
    return brain_runtime_installed(base) and active_brain(base) is not None


def remove_brain_model(model: BrainModel, base: Path | None = None) -> None:
    path = brain_model_path(model, base)
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise DownloadError(f"Couldn't remove the model: {exc.strerror or exc}") from exc
    if _read_json(_active_file(base)).get("brain") == model.id:
        _set_active("brain", None, base)


# ----------------------------------------------------------------------- consent


def has_consent(base: Path | None = None) -> bool:
    return bool(_read_json(_consent_file(base)).get("version"))


def record_consent(total_bytes: int, base: Path | None = None) -> None:
    _write_json(
        _consent_file(base),
        {
            "version": 1,
            "recorded": datetime.now().isoformat(timespec="seconds"),
            "bytes": total_bytes,
        },
    )


def download_size(model: SpeechModel, base: Path | None = None) -> int:
    return model.size + (0 if runtime_installed(base) else RUNTIME_SIZE)


def brain_download_size(model: BrainModel, base: Path | None = None) -> int:
    return model.size + (0 if brain_runtime_installed(base) else BRAIN_RUNTIME_SIZE)


def free_bytes(base: Path | None = None) -> int:
    probe = data_dir(base)
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        return shutil.disk_usage(probe).free
    except OSError:
        return 0


def _space_problem(needed: int, base: Path | None = None) -> str | None:
    free = free_bytes(base)
    if free >= needed + _HEADROOM:
        return None
    return (
        f"Not enough free space in {data_dir(base)}.\n\n"
        f"Needed: {_mb(needed)} (plus {_mb(_HEADROOM)} headroom)\n"
        f"Free: {_mb(free)}"
    )


def space_problem(model: SpeechModel, base: Path | None = None) -> str | None:
    return _space_problem(download_size(model, base), base)


def brain_space_problem(model: BrainModel, base: Path | None = None) -> str | None:
    return _space_problem(brain_download_size(model, base), base)


def _mb(value: int) -> str:
    return f"{value / (1024 * 1024):,.1f} MB"


# ---------------------------------------------------------------------- download


def download_file(
    url: str,
    destination: Path,
    *,
    size: int,
    sha256: str,
    progress: Progress | None = None,
    cancelled: Cancelled | None = None,
) -> None:
    """Stream to a .part file, verify size and SHA-256, then move it into place."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".part")
    digest = hashlib.sha256()
    received = 0
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=30) as response, open(partial, "wb") as handle:
            while True:
                if cancelled is not None and cancelled():
                    raise DownloadCancelled("Download cancelled.")
                chunk = response.read(_CHUNK)
                if not chunk:
                    break
                handle.write(chunk)
                digest.update(chunk)
                received += len(chunk)
                if progress is not None:
                    progress(received, size)
        if received != size:
            raise DownloadError(f"Download was incomplete ({_mb(received)} of {_mb(size)}).")
        if digest.hexdigest() != sha256:
            raise DownloadError("The download didn't match its expected checksum and was discarded.")
        os.replace(partial, destination)
    except DownloadCancelled:
        _discard(partial)
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        _discard(partial)
        raise DownloadError(f"Download failed: {exc}") from exc
    except DownloadError:
        _discard(partial)
        raise


def _discard(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def install_runtime(
    *, progress: Progress | None = None, cancelled: Cancelled | None = None, base: Path | None = None
) -> str:
    if runtime_installed(base):
        return "Speech engine is already installed."
    target = runtime_dir(base)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="projecthub-jexter-") as temp:
        archive = Path(temp) / "whisper.zip"
        download_file(
            RUNTIME_URL,
            archive,
            size=RUNTIME_SIZE,
            sha256=RUNTIME_SHA256,
            progress=progress,
            cancelled=cancelled,
        )
        extract_runtime(archive, base)
    if not runtime_installed(base):
        raise DownloadError("The speech engine didn't install completely.")
    return f"Installed the speech engine ({RUNTIME_TAG})."


def extract_runtime(archive: Path, base: Path | None = None) -> None:
    """Extract the pinned whisper-cli files, flat, into the runtime folder."""
    target = runtime_dir(base)
    target.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive) as bundle:
            for name in RUNTIME_MEMBERS:
                info = bundle.getinfo(f"Release/{name}")
                if info.is_dir():
                    raise DownloadError("The speech engine download was malformed.")
                (target / name).write_bytes(bundle.read(info))
    except (KeyError, zipfile.BadZipFile) as exc:
        raise DownloadError("The speech engine download was malformed.") from exc


def install_model(
    model: SpeechModel,
    *,
    progress: Progress | None = None,
    cancelled: Cancelled | None = None,
    base: Path | None = None,
) -> str:
    if model_installed(model, base):
        return f"{model.name} is already downloaded."
    download_file(
        model.url,
        model_path(model, base),
        size=model.size,
        sha256=model.sha256,
        progress=progress,
        cancelled=cancelled,
    )
    if not model_installed(model, base):
        raise DownloadError("The voice model didn't save completely.")
    return f"Downloaded {model.name}."


def install_speech(
    model: SpeechModel,
    *,
    progress: Progress | None = None,
    cancelled: Cancelled | None = None,
    base: Path | None = None,
) -> str:
    """Install the engine if needed, then the model. Reports 0-100 across both."""
    total = download_size(model, base)
    done = 0 if runtime_installed(base) else RUNTIME_SIZE
    engine_size = RUNTIME_SIZE if not runtime_installed(base) else 0

    def engine_progress(received: int, _size: int) -> None:
        if progress is not None:
            progress(done + received, total)

    if engine_size:
        install_runtime(progress=engine_progress, cancelled=cancelled, base=base)
        done += engine_size

    def model_progress(received: int, _size: int) -> None:
        if progress is not None:
            progress(done + received, total)

    message = install_model(
        model, progress=model_progress, cancelled=cancelled, base=base
    )
    if progress is not None:
        progress(total, total)
    if active_model(base) is None:
        set_active_model(model.id, base)
    return message


def extract_brain_runtime(archive: Path, base: Path | None = None) -> None:
    """Extract the pinned llama-completion files, flat, into runtime\\brain."""
    target = brain_runtime_dir(base)
    target.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive) as bundle:
            for name in BRAIN_RUNTIME_MEMBERS:
                info = bundle.getinfo(name)
                if info.is_dir():
                    raise DownloadError("The local brain download was malformed.")
                (target / name).write_bytes(bundle.read(info))
    except (KeyError, zipfile.BadZipFile) as exc:
        raise DownloadError("The local brain download was malformed.") from exc


def install_brain_runtime(
    *, progress: Progress | None = None, cancelled: Cancelled | None = None, base: Path | None = None
) -> str:
    if brain_runtime_installed(base):
        return "The local brain engine is already installed."
    target = brain_runtime_dir(base)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="projecthub-jexter-") as temp:
        archive = Path(temp) / "llama.zip"
        download_file(
            BRAIN_RUNTIME_URL,
            archive,
            size=BRAIN_RUNTIME_SIZE,
            sha256=BRAIN_RUNTIME_SHA256,
            progress=progress,
            cancelled=cancelled,
        )
        extract_brain_runtime(archive, base)
    if not brain_runtime_installed(base):
        raise DownloadError("The local brain engine didn't install completely.")
    return f"Installed the local brain engine (llama.cpp {BRAIN_RUNTIME_TAG})."


def install_brain_model(
    model: BrainModel,
    *,
    progress: Progress | None = None,
    cancelled: Cancelled | None = None,
    base: Path | None = None,
) -> str:
    if brain_model_installed(model, base):
        return f"{model.name} is already downloaded."
    download_file(
        model.url,
        brain_model_path(model, base),
        size=model.size,
        sha256=model.sha256,
        progress=progress,
        cancelled=cancelled,
    )
    if not brain_model_installed(model, base):
        raise DownloadError("The brain model didn't save completely.")
    return f"Downloaded {model.name}."


def install_brain(
    model: BrainModel,
    *,
    progress: Progress | None = None,
    cancelled: Cancelled | None = None,
    base: Path | None = None,
) -> str:
    """Install the brain engine if needed, then the model. Reports 0-100 across both."""
    total = brain_download_size(model, base)
    done = 0 if brain_runtime_installed(base) else BRAIN_RUNTIME_SIZE
    engine_size = BRAIN_RUNTIME_SIZE if not brain_runtime_installed(base) else 0

    def engine_progress(received: int, _size: int) -> None:
        if progress is not None:
            progress(done + received, total)

    if engine_size:
        install_brain_runtime(progress=engine_progress, cancelled=cancelled, base=base)
        done += engine_size

    def model_progress(received: int, _size: int) -> None:
        if progress is not None:
            progress(done + received, total)

    message = install_brain_model(
        model, progress=model_progress, cancelled=cancelled, base=base
    )
    if progress is not None:
        progress(total, total)
    if active_brain(base) is None:
        set_active_brain(model.id, base)
    return message
