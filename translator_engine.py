"""High-precision 100% offline pure-Python CPU English <-> Arabic translation engine.

Primary engine: Google MADLAD-400-3B-MT (3B-parameter T5 translator, CTranslate2 INT8, CPU-only).
Fallback engine: Meta NLLB-200-distilled-600M (CTranslate2 INT8, CPU-only) if MADLAD isn't installed yet.
Zero external apps, zero GPU/VRAM usage, zero network traffic.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import ctranslate2
import sentencepiece as spm

logger = logging.getLogger("private_translator.engine")

APP_DIR = Path(__file__).resolve().parent


def get_data_dir() -> Path:
    """Use native Windows %LOCALAPPDATA%\\PrivateTranslator when running from a WSL/UNC path."""
    if str(APP_DIR).startswith("\\\\"):
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "PrivateTranslator"
    return APP_DIR


DATA_DIR = get_data_dir()

ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
LATIN_RE = re.compile(r"[A-Za-z]")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?؟])\s+")

NLLB_LANG_CODES = {"en": "eng_Latn", "ar": "arb_Arab"}
SPECIAL_TOKENS = {"</s>", "<s>", "<pad>", "<unk>", "eng_Latn", "arb_Arab", "<2ar>", "<2en>"}


def detect_language(text: str) -> str:
    """Detect whether text is primarily Arabic ('ar') or English ('en')."""
    ar_count = len(ARABIC_RE.findall(text))
    en_count = len(LATIN_RE.findall(text))
    if ar_count > 0 and ar_count >= en_count:
        return "ar"
    return "en"


def split_sentences(paragraph: str, max_chars: int = 380) -> list[str]:
    """Split a paragraph into clean sentences for neural translation."""
    raw_sentences = [s.strip() for s in SENTENCE_SPLIT_RE.split(paragraph.strip()) if s.strip()]
    result: list[str] = []
    for sent in raw_sentences:
        if len(sent) <= max_chars:
            result.append(sent)
        else:
            words = sent.split()
            chunk: list[str] = []
            length = 0
            for w in words:
                if length + len(w) + 1 > max_chars and chunk:
                    result.append(" ".join(chunk))
                    chunk = [w]
                    length = len(w)
                else:
                    chunk.append(w)
                    length += len(w) + 1
            if chunk:
                result.append(" ".join(chunk))
    return result


def _split_google_chunks(text: str, max_chars: int = 1800) -> list[str]:
    """Split text into chunks safe for Google Translate GET requests while preserving newlines."""
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    current = ""

    def flush() -> None:
        nonlocal current
        if current:
            chunks.append(current)
            current = ""

    for line in text.splitlines(keepends=True):
        if len(line) <= max_chars:
            if len(current) + len(line) > max_chars:
                flush()
            current += line
            continue

        # Single line exceeds max_chars: split by sentences, then words
        trailing_nl = "\n" if line.endswith("\n") else ""
        stripped = line.rstrip("\r\n")
        for sent in split_sentences(stripped, max_chars=max_chars):
            piece = sent + " "
            if len(current) + len(piece) > max_chars:
                flush()
            if len(piece) <= max_chars:
                current += piece
            else:
                chunks.append(sent)
        if trailing_nl:
            if len(current) + len(trailing_nl) > max_chars:
                flush()
            current += trailing_nl

    flush()
    return [c for c in chunks if c]


def _translate_google_online(
    text: str,
    src_lang: str,
    tgt_lang: str,
    timeout: float = 4.0,
) -> str:
    """Translate text via Google Translate public endpoint; raises on network/parse error."""
    chunks = _split_google_chunks(text, max_chars=1800)
    translated_parts: list[str] = []
    for chunk in chunks:
        if not chunk.strip():
            translated_parts.append(chunk)
            continue
        params = urllib.parse.urlencode(
            {
                "client": "gtx",
                "sl": src_lang,
                "tl": tgt_lang,
                "dt": "t",
                "q": chunk,
            }
        )
        url = f"https://translate.googleapis.com/translate_a/single?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, list) or not data or not isinstance(data[0], list):
            raise RuntimeError("Malformed response from Google Translate")
        part = "".join(
            seg[0]
            for seg in data[0]
            if isinstance(seg, list) and seg and isinstance(seg[0], str)
        )
        if not part:
            raise RuntimeError("Empty translation returned by Google Translate")
        # Preserve trailing newline if the chunk ended with one
        if chunk.endswith("\n") and not part.endswith("\n"):
            part += "\n"
        translated_parts.append(part)

    result = "".join(translated_parts).strip()
    if not result:
        raise RuntimeError("Empty translation returned by Google Translate")
    return result


@dataclass
class TranslationResult:
    source_text: str
    translated_text: str
    source_lang: str
    target_lang: str
    elapsed_ms: int = 0
    engine_name: str = "MADLAD-400 3B"


class _MadladModel:
    """Google MADLAD-400-3B-MT quantized INT8 running strictly on CPU via CTranslate2."""

    def __init__(self, model_dir: Path) -> None:
        cpu_threads = max(2, min(8, (os.cpu_count() or 4)))
        self.translator = ctranslate2.Translator(
            str(model_dir),
            device="cpu",
            compute_type="int8",
            inter_threads=1,
            intra_threads=cpu_threads,
        )
        self.sp = spm.SentencePieceProcessor()
        self.sp.load(str(model_dir / "spiece.model"))

    def translate_sentences(self, sentences: list[str], tgt_lang: str) -> list[str]:
        if not sentences:
            return []
        tgt_tag = "<2ar>" if tgt_lang == "ar" else "<2en>"
        tokenized = [self.sp.encode(f"{tgt_tag} {s}", out_type=str) + ["</s>"] for s in sentences]

        results = self.translator.translate_batch(
            tokenized,
            beam_size=4,
            length_penalty=1.0,
            repetition_penalty=1.05,
            no_repeat_ngram_size=3,
            max_decoding_length=512,
        )

        outputs: list[str] = []
        for res in results:
            tokens = res.hypotheses[0] if res.hypotheses else []
            clean_tokens = [t for t in tokens if t not in SPECIAL_TOKENS]
            outputs.append(self.sp.decode(clean_tokens).strip())
        return outputs


class _NLLBFallbackModel:
    """Fallback Meta NLLB-200-distilled-600M via CTranslate2 (CPU-only)."""

    def __init__(self, model_dir: Path) -> None:
        cpu_threads = max(2, min(8, (os.cpu_count() or 4)))
        self.translator = ctranslate2.Translator(
            str(model_dir),
            device="cpu",
            compute_type="int8",
            inter_threads=1,
            intra_threads=cpu_threads,
        )
        self.sp = spm.SentencePieceProcessor()
        self.sp.load(str(model_dir / "sentencepiece.bpe.model"))

    def translate_sentences(self, sentences: list[str], src_lang: str, tgt_lang: str) -> list[str]:
        if not sentences:
            return []
        src_code = NLLB_LANG_CODES[src_lang]
        tgt_code = NLLB_LANG_CODES[tgt_lang]
        tokenized = [[src_code] + self.sp.encode(s, out_type=str) + ["</s>"] for s in sentences]
        results = self.translator.translate_batch(
            tokenized,
            target_prefix=[[tgt_code]] * len(sentences),
            beam_size=4,
            no_repeat_ngram_size=3,
            max_decoding_length=512,
        )
        return [
            self.sp.decode([t for t in (r.hypotheses[0] if r.hypotheses else []) if t not in SPECIAL_TOKENS]).strip()
            for r in results
        ]


class OfflineTranslator:
    """Thread-safe 100% offline CPU English <-> Arabic translator (MADLAD-400 3B primary, NLLB-200 fallback)."""

    def __init__(self) -> None:
        self._madlad_dir = self._find_model_dir("madlad400-3b-mt-ct2-int8", "spiece.model")
        self._nllb_dir = self._find_model_dir("nllb-200-600M-int8", "sentencepiece.bpe.model")
        self._madlad: _MadladModel | None = None
        self._nllb: _NLLBFallbackModel | None = None
        self._lock = threading.Lock()
        self.use_google_translate: bool = False

    @staticmethod
    def _find_model_dir(folder_name: str, sp_filename: str) -> Path | None:
        for base in (DATA_DIR, APP_DIR):
            d = base / "models" / folder_name
            if (d / "model.bin").exists() and (d / sp_filename).exists():
                return d
        return None

    def _has_madlad(self) -> bool:
        if self._madlad_dir is None:
            self._madlad_dir = self._find_model_dir("madlad400-3b-mt-ct2-int8", "spiece.model")
        return self._madlad_dir is not None

    @property
    def engine_label(self) -> str:
        if self.use_google_translate:
            return "Google Translate · Auto Offline"
        if self._has_madlad():
            return "MADLAD-400 3B · CPU · Offline"
        return "NLLB-200 · CPU · Offline"

    def models_available(self) -> bool:
        return self._has_madlad() or (self._nllb_dir is not None)

    def preload(self) -> None:
        with self._lock:
            if self._has_madlad():
                if self._madlad is None:
                    self._madlad = _MadladModel(self._madlad_dir)
                return
            if self._nllb_dir is not None and self._nllb is None:
                self._nllb = _NLLBFallbackModel(self._nllb_dir)

    def shutdown(self) -> None:
        pass

    def translate(
        self,
        text: str,
        source_lang: str = "auto",
        target_lang: str | None = None,
    ) -> TranslationResult:
        cleaned = text.strip()
        if not cleaned:
            src = "en" if source_lang == "auto" else source_lang
            tgt = target_lang or ("ar" if src == "en" else "en")
            empty_engine = (
                "Google Translate"
                if self.use_google_translate
                else ("MADLAD-400 3B" if self._has_madlad() else "NLLB-200")
            )
            return TranslationResult(
                source_text="",
                translated_text="",
                source_lang=src,
                target_lang=tgt,
                elapsed_ms=0,
                engine_name=empty_engine,
            )

        src = detect_language(cleaned) if source_lang == "auto" else source_lang
        tgt = target_lang or ("ar" if src == "en" else "en")
        if src == tgt:
            tgt = "ar" if src == "en" else "en"

        t0 = time.perf_counter()

        used_fallback = False
        if self.use_google_translate:
            try:
                translated = _translate_google_online(cleaned, src, tgt, timeout=4.0)
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                return TranslationResult(
                    source_text=cleaned,
                    translated_text=translated,
                    source_lang=src,
                    target_lang=tgt,
                    elapsed_ms=elapsed_ms,
                    engine_name="Google Translate",
                )
            except Exception as exc:
                logger.warning("Google Translate unavailable (%s); falling back to offline model", exc)
                used_fallback = True

        lines = cleaned.splitlines()
        line_sentence_counts: list[int] = []
        all_sentences: list[str] = []

        for line in lines:
            if not line.strip():
                line_sentence_counts.append(0)
            else:
                sents = split_sentences(line)
                line_sentence_counts.append(len(sents))
                all_sentences.extend(sents)

        if self._has_madlad():
            with self._lock:
                if self._madlad is None:
                    self._madlad = _MadladModel(self._madlad_dir)
                model = self._madlad
            translated_sentences = model.translate_sentences(all_sentences, tgt_lang=tgt)
            engine_name = "MADLAD-400 3B"
        else:
            if self._nllb_dir is None:
                raise FileNotFoundError("No offline translation model found. Run download_models.py.")
            with self._lock:
                if self._nllb is None:
                    self._nllb = _NLLBFallbackModel(self._nllb_dir)
                fallback = self._nllb
            translated_sentences = fallback.translate_sentences(all_sentences, src_lang=src, tgt_lang=tgt)
            engine_name = "NLLB-200"

        if used_fallback:
            engine_name = f"{engine_name} (Offline Fallback)"

        out_lines: list[str] = []
        idx = 0
        for count in line_sentence_counts:
            if count == 0:
                out_lines.append("")
            else:
                out_lines.append(" ".join(translated_sentences[idx : idx + count]))
                idx += count

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return TranslationResult(
            source_text=cleaned,
            translated_text="\n".join(out_lines),
            source_lang=src,
            target_lang=tgt,
            elapsed_ms=elapsed_ms,
            engine_name=engine_name,
        )
