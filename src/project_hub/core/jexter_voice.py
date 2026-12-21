"""Push-to-talk recording and local transcription through whisper-cli.

No network here: the recorder uses Windows waveIn and the transcription runs the
downloaded whisper-cli executable on a local WAV file.
"""

from __future__ import annotations

import array
import ctypes
import os
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

from .jexter_downloads import active_model, model_path, whisper_exe

SAMPLE_RATE = 16_000
MAX_SECONDS = 30
_WAVE_MAPPER = ctypes.c_uint(-1).value
_CALLBACK_NULL = 0
_MMSYSERR = {
    1: "The sound system reported an error.",
    2: "The microphone device ID is invalid.",
    3: "The microphone is disabled in Windows.",
    4: "The microphone is already in use by another app.",
    5: "The microphone handle is invalid.",
    6: "No microphone was found on this PC.",
    7: "Not enough memory to start recording.",
    8: "The microphone format isn't supported.",
    11: "The microphone settings are invalid.",
    12: "The microphone is busy in another app.",
    32: "This microphone format isn't supported.",
    33: "Recording is still stopping.",
}
_EMPTY_MARKERS = {"[blank_audio]", "[silence]", "(silence)", "[no speech]", "[music]", "(music)"}
_SILENCE_PEAK = 200  # about -44 dBFS; below this whisper tends to invent a word
_LOUD_PEAK = 6_000  # peak that shows as a full level bar
TAIL_SECONDS = 0.35  # keep listening after Space is released so the last word isn't cut off
_PROMPT = (
    "BIT, open notepad, open calculator, open Chrome, open File Explorer, "
    "open Settings, list windows, switch to Notepad, close Notepad, "
    "take a screenshot, lock PC, help."
)


class VoiceError(Exception):
    """Recording or transcription failed; the message is safe to show the user."""


class SilentRecording(VoiceError):
    """Nothing loud enough was captured."""


def _peak(pcm: bytes) -> int:
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return 0
    return max(max(samples), -min(samples))


def _is_silent(pcm: bytes) -> bool:
    return _peak(pcm) < _SILENCE_PEAK


def _level(pcm: bytes) -> int:
    return min(100, _peak(pcm) * 100 // _LOUD_PEAK)


def _wave_format() -> _WaveFormat:
    return _WaveFormat(
        wFormatTag=1,  # WAVE_FORMAT_PCM
        nChannels=1,
        nSamplesPerSec=SAMPLE_RATE,
        nAvgBytesPerSec=SAMPLE_RATE * 2,
        nBlockAlign=2,
        wBitsPerSample=16,
        cbSize=0,
    )


def _winmm():
    if sys.platform != "win32":
        raise VoiceError("Voice input is only available on Windows.")
    winmm = ctypes.WinDLL("winmm")
    winmm.waveInGetNumDevs.restype = ctypes.c_uint
    winmm.waveInGetDevCapsW.argtypes = [
        ctypes.c_size_t,
        ctypes.POINTER(_WaveInCapsW),
        ctypes.c_uint,
    ]
    winmm.waveInGetDevCapsW.restype = ctypes.c_uint
    winmm.waveInOpen.argtypes = [
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_uint,
        ctypes.POINTER(_WaveFormat),
        ctypes.c_size_t,
        ctypes.c_size_t,
        ctypes.c_uint,
    ]
    winmm.waveInOpen.restype = ctypes.c_uint
    for name in ("waveInPrepareHeader", "waveInAddBuffer", "waveInUnprepareHeader"):
        function = getattr(winmm, name)
        function.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WaveHeader), ctypes.c_uint]
        function.restype = ctypes.c_uint
    for name in ("waveInStart", "waveInStop", "waveInReset", "waveInClose"):
        function = getattr(winmm, name)
        function.argtypes = [ctypes.c_void_p]
        function.restype = ctypes.c_uint
    return winmm


class _WaveFormat(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", ctypes.c_ushort),
        ("nChannels", ctypes.c_ushort),
        ("nSamplesPerSec", ctypes.c_uint),
        ("nAvgBytesPerSec", ctypes.c_uint),
        ("nBlockAlign", ctypes.c_ushort),
        ("wBitsPerSample", ctypes.c_ushort),
        ("cbSize", ctypes.c_ushort),
    ]


class _WaveHeader(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.POINTER(ctypes.c_char)),
        ("dwBufferLength", ctypes.c_uint),
        ("dwBytesRecorded", ctypes.c_uint),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", ctypes.c_uint),
        ("dwLoops", ctypes.c_uint),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


class _WaveInCapsW(ctypes.Structure):
    _fields_ = [
        ("wMid", ctypes.c_ushort),
        ("wPid", ctypes.c_ushort),
        ("vDriverVersion", ctypes.c_uint),
        ("szPname", ctypes.c_wchar * 32),
        ("dwFormats", ctypes.c_uint),
        ("wChannels", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
    ]


def _check(code: int, action: str) -> None:
    if code == 0:
        return
    reason = _MMSYSERR.get(code, f"Windows error {code}.")
    raise VoiceError(f"Couldn't {action}: {reason}")


def _device_name(winmm) -> str:
    caps = _WaveInCapsW()
    if winmm.waveInGetDevCapsW(_WAVE_MAPPER, ctypes.byref(caps), ctypes.sizeof(caps)) != 0:
        return ""
    return caps.szPname.strip()


def microphone_name() -> str:
    """Name of the Windows default recording device, or '' when unknown."""
    try:
        winmm = _winmm()
        if winmm.waveInGetNumDevs() <= 0:
            return ""
        return _device_name(winmm)
    except (VoiceError, OSError):
        return ""


def check_microphone() -> str:
    """Open and close the default mic in shared mode to confirm recording can work.

    Shared mode lets other apps such as Discord use the same mic at the same time.
    Returns the device name (or "Default microphone") when the check passes.
    """
    winmm = _winmm()
    if winmm.waveInGetNumDevs() <= 0:
        raise VoiceError("No microphone was found on this PC.")
    name = _device_name(winmm) or "Default microphone"
    fmt = _wave_format()
    handle = ctypes.c_void_p()
    _check(
        winmm.waveInOpen(
            ctypes.byref(handle), _WAVE_MAPPER, ctypes.byref(fmt), _CALLBACK_NULL, 0, 0
        ),
        "open the microphone",
    )
    winmm.waveInClose(handle)
    return name


class Recorder:
    """One-shot 16 kHz mono recorder; hold Space, release to stop."""

    def __init__(self, seconds: int = MAX_SECONDS) -> None:
        self._seconds = max(1, min(seconds, MAX_SECONDS))
        self._winmm = None
        self._handle = ctypes.c_void_p()
        self._header = None
        self._buffer = None
        self._recording = False
        self.last_level = 0
        self.last_heard = False

    def start(self) -> None:
        if self._recording:
            return
        winmm = _winmm()
        if winmm.waveInGetNumDevs() <= 0:
            raise VoiceError("No microphone was found on this PC.")
        fmt = _wave_format()
        handle = ctypes.c_void_p()
        _check(
            winmm.waveInOpen(
                ctypes.byref(handle), _WAVE_MAPPER, ctypes.byref(fmt), _CALLBACK_NULL, 0, 0
            ),
            "open the microphone",
        )
        size = SAMPLE_RATE * 2 * self._seconds
        buffer = ctypes.create_string_buffer(size)
        header = _WaveHeader()
        header.lpData = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))
        header.dwBufferLength = size
        _check(
            winmm.waveInPrepareHeader(handle, ctypes.byref(header), ctypes.sizeof(header)),
            "prepare the microphone",
        )
        _check(
            winmm.waveInAddBuffer(handle, ctypes.byref(header), ctypes.sizeof(header)),
            "start the microphone buffer",
        )
        _check(winmm.waveInStart(handle), "start recording")
        self._winmm = winmm
        self._handle = handle
        self._header = header
        self._buffer = buffer
        self._recording = True
        self.last_level = 0
        self.last_heard = False

    def _current_pcm(self) -> bytes:
        if not self._recording or self._header is None or self._buffer is None:
            return b""
        recorded = min(int(self._header.dwBytesRecorded), self._header.dwBufferLength)
        return bytes(self._buffer.raw[:recorded])

    def level(self) -> int:
        """Live input level 0-100 while recording, for the mic feedback bar."""
        return _level(self._current_pcm())

    def heard_sound(self) -> bool:
        """True once anything louder than near-silence has reached the mic."""
        return not _is_silent(self._current_pcm())

    def stop(self, tail: float = TAIL_SECONDS) -> tuple[Path, float]:
        """Stop recording and return (wav path, seconds recorded)."""
        if not self._recording:
            raise VoiceError("Recording hasn't started.")
        winmm, handle, header, buffer = self._winmm, self._handle, self._header, self._buffer
        if tail > 0:
            time.sleep(tail)  # the mic keeps capturing; releasing Space usually clips the last word
        self._recording = False
        try:
            _check(winmm.waveInStop(handle), "stop recording")
            recorded = min(int(header.dwBytesRecorded), header.dwBufferLength)
            winmm.waveInReset(handle)
            winmm.waveInUnprepareHeader(handle, ctypes.byref(header), ctypes.sizeof(header))
        finally:
            winmm.waveInClose(handle)
            self._winmm = None
            self._header = None
            self._buffer = None
        seconds = recorded / (SAMPLE_RATE * 2)
        if recorded <= 0:
            raise VoiceError("Nothing was recorded. Hold Space while you speak.")
        pcm = bytes(buffer.raw[:recorded])
        peak = _peak(pcm)
        self.last_level = min(100, peak * 100 // _LOUD_PEAK)
        self.last_heard = peak >= _SILENCE_PEAK
        if not self.last_heard:
            raise SilentRecording(
                "I didn't hear anything — hold Space and speak up a little."
            )
        handle_fd, name = tempfile.mkstemp(prefix="projecthub-jexter-", suffix=".wav")
        os.close(handle_fd)
        path = Path(name)
        try:
            with wave.open(str(path), "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(SAMPLE_RATE)
                output.writeframes(pcm)
        except OSError as exc:
            path.unlink(missing_ok=True)
            raise VoiceError(f"Couldn't save the recording: {exc}") from exc
        return path, seconds

    def cancel(self) -> None:
        if not self._recording:
            return
        winmm, handle, header = self._winmm, self._handle, self._header
        self._recording = False
        try:
            winmm.waveInReset(handle)
            winmm.waveInUnprepareHeader(handle, ctypes.byref(header), ctypes.sizeof(header))
        finally:
            winmm.waveInClose(handle)
            self._winmm = None
            self._header = None
            self._buffer = None


def _clean_transcript(text: str) -> str:
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.casefold() in _EMPTY_MARKERS:
            continue
        if stripped.startswith(("whisper_", "ggml_", "read_audio_data:")):
            continue
        lines.append(stripped)
    return " ".join(" ".join(lines).split())


def transcribe(wav_path: Path, *, timeout: int = 180, hint: str = "") -> str:
    """Run the pinned whisper-cli on a WAV file and return plain text.

    hint: extra words (the user's folder names) appended to the prompt so they are spelled right.
    """
    exe = whisper_exe()
    if not exe.is_file():
        raise VoiceError("The speech engine isn't installed yet. Open BIT setup first.")
    model = active_model()
    if model is None:
        raise VoiceError("No voice model is selected. Open BIT setup first.")
    command = [
        str(exe),
        "-m",
        str(model_path(model)),
        "-f",
        str(wav_path),
        "-l",
        "en",
        "-nt",
        "-np",
        "-sns",
        "-t",
        str(min(8, os.cpu_count() or 4)),
        "--prompt",
        f"{_PROMPT} {hint}".strip(),
    ]
    creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creation,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise VoiceError("Transcription took too long and was stopped.") from exc
    except OSError as exc:
        raise VoiceError(f"Couldn't run the speech engine: {exc}") from exc
    output = (completed.stdout or "").strip()
    if completed.returncode != 0:
        detail = ((completed.stderr or output).strip().splitlines() or ["no details"])[-1]
        raise VoiceError(f"The speech engine failed: {detail}")
    return _clean_transcript(output)
