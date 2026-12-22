"""Text-to-speech playback via Google Translate TTS with Windows SAPI offline fallback."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import urllib.request
import uuid
from collections import OrderedDict
from pathlib import Path

from PyQt6.QtCore import QObject, QUrl, pyqtSignal
from PyQt6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer

logger = logging.getLogger("private_translator.tts")

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
TTS_BOUNDARY_RE = re.compile(r"(?<=[.!?؟،,;:\n])\s*|\n+")
MAX_CACHE_ENTRIES = 32


def split_tts_chunks(text: str, max_chars: int = 180) -> list[str]:
    """Split text into chunks <= max_chars safe for Google translate_tts requests."""
    cleaned = re.sub(r"[ \t\r\f\v]+", " ", text.strip())
    if not cleaned:
        return []
    if len(cleaned) <= max_chars and "\n" not in cleaned:
        return [cleaned]

    segments = [s.strip() for s in TTS_BOUNDARY_RE.split(cleaned) if s.strip()]
    chunks: list[str] = []
    current = ""

    def flush() -> None:
        nonlocal current
        if current:
            chunks.append(current)
            current = ""

    for seg in segments:
        if len(seg) <= max_chars:
            candidate = f"{current} {seg}".strip() if current else seg
            if len(candidate) <= max_chars:
                current = candidate
            else:
                flush()
                current = seg
            continue

        # Wrap long segment on word boundaries (or hard-split if a single word > max_chars)
        for word in seg.split(" "):
            if not word:
                continue
            if len(word) > max_chars:
                flush()
                for i in range(0, len(word), max_chars):
                    chunks.append(word[i : i + max_chars])
                continue
            candidate = f"{current} {word}".strip() if current else word
            if len(candidate) <= max_chars:
                current = candidate
            else:
                flush()
                current = word

    flush()
    return chunks


def fetch_google_tts_mp3(chunk: str, lang: str, timeout: float = 6.0) -> bytes:
    """Fetch MP3 speech audio from Google Translate TTS endpoint."""
    tl = "ar" if lang == "ar" else "en"
    params = urllib.parse.urlencode(
        {
            "ie": "UTF-8",
            "client": "tw-ob",
            "tl": tl,
            "q": chunk,
        }
    )
    url = f"https://translate.google.com/translate_tts?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    if not data or len(data) < 256:
        raise RuntimeError("Empty or invalid audio returned by Google TTS")
    return data


class VoicePlayer(QObject):
    """Non-blocking TTS player using Google Translate TTS with Windows SAPI offline fallback."""

    speaking_changed = pyqtSignal(str, bool)  # (slot_id, is_speaking)
    error_occurred = pyqtSignal(str)

    _chunks_ready = pyqtSignal(int, str, object)
    _fetch_failed = pyqtSignal(int, str, str)
    _sapi_finished = pyqtSignal(int, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._cache_dir = Path(tempfile.gettempdir()) / "private_translator_tts"
        self._cache: OrderedDict[tuple[str, str], Path] = OrderedDict()
        self._cache_lock = threading.Lock()
        self._all_files: set[Path] = set()

        self._request_id: int = 0
        self._active_slot: str | None = None
        self._queue: list[Path] = []
        self._queue_index: int = 0
        self._sapi_proc: subprocess.Popen[str] | None = None
        self._sapi_lock = threading.Lock()

        self._media_devices = QMediaDevices(self)
        self._media_devices.audioOutputsChanged.connect(self._sync_audio_output_device)

        self._audio_output = QAudioOutput(QMediaDevices.defaultAudioOutput(), self)
        self._audio_output.setVolume(1.0)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio_output)

        self._player.mediaStatusChanged.connect(self._on_media_status_changed)
        self._player.errorOccurred.connect(self._on_player_error)

        self._chunks_ready.connect(self._on_chunks_ready)
        self._fetch_failed.connect(self._on_fetch_failed)
        self._sapi_finished.connect(self._on_sapi_finished)

    @property
    def active_slot(self) -> str | None:
        return self._active_slot

    def speak(self, text: str, lang: str, slot_id: str) -> None:
        cleaned = text.strip()
        if not cleaned or cleaned == "...":
            return

        # Toggle-to-stop if user clicks the currently active speaker button
        if self._active_slot == slot_id:
            self.stop()
            return

        self.stop()

        self._request_id += 1
        req_id = self._request_id
        self._active_slot = slot_id
        self.speaking_changed.emit(slot_id, True)

        norm_lang = "ar" if lang == "ar" else "en"

        def worker() -> None:
            chunks = split_tts_chunks(cleaned, max_chars=180)
            if not chunks:
                self._fetch_failed.emit(req_id, slot_id, "Nothing to speak")
                return

            try:
                file_paths: list[Path] = []
                for chunk in chunks:
                    if req_id != self._request_id:
                        return
                    path = self._get_or_fetch_chunk_file(chunk, norm_lang)
                    file_paths.append(path)

                if req_id != self._request_id:
                    return
                self._chunks_ready.emit(req_id, slot_id, file_paths)
            except Exception as exc:
                logger.warning("Google TTS unavailable (%s); trying Windows SAPI fallback", exc)
                if req_id != self._request_id:
                    return
                self._speak_sapi_fallback(req_id, slot_id, cleaned, norm_lang)

        threading.Thread(target=worker, name="TTSWorker", daemon=True).start()

    def _get_or_fetch_chunk_file(self, chunk: str, lang: str) -> Path:
        key = (lang, chunk)
        with self._cache_lock:
            cached = self._cache.get(key)
            if cached is not None and cached.exists():
                self._cache.move_to_end(key)
                return cached

        audio_bytes = fetch_google_tts_mp3(chunk, lang, timeout=6.0)
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        temp_path = self._cache_dir / f"tts_{lang}_{uuid.uuid4().hex}.mp3"
        temp_path.write_bytes(audio_bytes)

        with self._cache_lock:
            self._cache[key] = temp_path
            self._all_files.add(temp_path)
            while len(self._cache) > MAX_CACHE_ENTRIES:
                _old_key, old_path = self._cache.popitem(last=False)
                # Keep currently queued files until stop/shutdown
                if old_path not in self._queue:
                    try:
                        old_path.unlink(missing_ok=True)
                        self._all_files.discard(old_path)
                    except OSError:
                        pass
        return temp_path

    def _speak_sapi_fallback(self, req_id: int, slot_id: str, text: str, lang: str) -> None:
        if sys.platform != "win32":
            self._fetch_failed.emit(req_id, slot_id, "Voice unavailable offline")
            return

        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$lang = $env:PT_TTS_LANG; "
            "$v = $s.GetInstalledVoices() | Where-Object { "
            "$_.Enabled -and $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq $lang "
            "} | Select-Object -First 1; "
            "if (-not $v) { exit 42 }; "
            "$s.SelectVoice($v.VoiceInfo.Name); "
            "$s.Speak($env:PT_TTS_TEXT)"
        )
        env = os.environ.copy()
        env["PT_TTS_LANG"] = lang
        env["PT_TTS_TEXT"] = text

        try:
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                creationflags=CREATE_NO_WINDOW,
            )
            with self._sapi_lock:
                if req_id != self._request_id:
                    proc.terminate()
                    return
                self._sapi_proc = proc

            rc = proc.wait()
            with self._sapi_lock:
                if self._sapi_proc is proc:
                    self._sapi_proc = None

            if req_id != self._request_id:
                return
            if rc == 42:
                self._fetch_failed.emit(
                    req_id,
                    slot_id,
                    "Voice unavailable offline (no local voice installed)",
                )
            elif rc != 0:
                self._fetch_failed.emit(req_id, slot_id, "Voice unavailable offline")
            else:
                self._sapi_finished.emit(req_id, slot_id)
        except Exception:
            if req_id == self._request_id:
                self._fetch_failed.emit(
                    req_id,
                    slot_id,
                    "Voice unavailable offline (no local voice installed)",
                )

    def _on_chunks_ready(self, req_id: int, slot_id: str, file_paths: list[Path]) -> None:
        if req_id != self._request_id or self._active_slot != slot_id:
            return
        if not file_paths:
            self._finish_slot(slot_id)
            return
        self._queue = list(file_paths)
        self._queue_index = 0
        self._play_current_chunk()

    def _sync_audio_output_device(self) -> None:
        default_dev = QMediaDevices.defaultAudioOutput()
        if not default_dev.isNull() and bytes(self._audio_output.device().id()) != bytes(default_dev.id()):
            self._audio_output.setDevice(default_dev)
            logger.info("Switched TTS audio output to default device: %s", default_dev.description())

    def _play_current_chunk(self) -> None:
        if self._queue_index >= len(self._queue):
            slot = self._active_slot
            self._release_player()
            self._finish_slot(slot)
            return
        self._sync_audio_output_device()
        path = self._queue[self._queue_index]
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        self._player.play()

    def _on_media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if status == QMediaPlayer.MediaStatus.EndOfMedia and self._active_slot is not None:
            self._queue_index += 1
            self._play_current_chunk()

    def _on_player_error(self, error: QMediaPlayer.Error, error_string: str) -> None:
        if self._active_slot is None:
            return
        logger.warning("QMediaPlayer error (%s): %s", error, error_string)
        self.stop()
        self.error_occurred.emit(error_string or "Audio playback error")

    def _on_fetch_failed(self, req_id: int, slot_id: str, message: str) -> None:
        if req_id != self._request_id:
            return
        self._finish_slot(slot_id)
        self.error_occurred.emit(message)

    def _on_sapi_finished(self, req_id: int, slot_id: str) -> None:
        if req_id != self._request_id:
            return
        self._finish_slot(slot_id)

    def _finish_slot(self, slot_id: str | None) -> None:
        self._queue.clear()
        self._queue_index = 0
        if slot_id is not None and self._active_slot == slot_id:
            self._active_slot = None
            self.speaking_changed.emit(slot_id, False)

    def _release_player(self) -> None:
        try:
            self._player.stop()
            self._player.setSource(QUrl())
        except Exception:
            pass

    def stop(self) -> None:
        self._request_id += 1
        old_slot = self._active_slot
        self._active_slot = None
        self._queue.clear()
        self._queue_index = 0

        self._release_player()

        with self._sapi_lock:
            proc = self._sapi_proc
            self._sapi_proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

        if old_slot is not None:
            self.speaking_changed.emit(old_slot, False)

    def shutdown(self) -> None:
        self.stop()
        with self._cache_lock:
            files = list(self._all_files)
            self._cache.clear()
            self._all_files.clear()
        for fpath in files:
            try:
                fpath.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            if self._cache_dir.exists() and not any(self._cache_dir.iterdir()):
                self._cache_dir.rmdir()
        except OSError:
            pass
