"""High-precision 100% offline English <-> Arabic neural translation engine (Meta NLLB-200 + CTranslate2)."""

from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import ctranslate2
import sentencepiece as spm

APP_DIR = Path(__file__).resolve().parent
MODELS_DIR = APP_DIR / "models"
NLLB_DIR = MODELS_DIR / "nllb-200-600M-int8"

ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
LATIN_RE = re.compile(r"[A-Za-z]")
# Split sentences cleanly while preserving abbreviations and punctuation
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?؟])\s+")

NLLB_LANG_CODES = {
    "en": "eng_Latn",
    "ar": "arb_Arab",
}
SPECIAL_TOKENS = {"</s>", "<s>", "<pad>", "<unk>", "eng_Latn", "arb_Arab"}


def detect_language(text: str) -> str:
    """Detect whether text is primarily Arabic ('ar') or English ('en')."""
    ar_count = len(ARABIC_RE.findall(text))
    en_count = len(LATIN_RE.findall(text))
    if ar_count > 0 and ar_count >= en_count:
        return "ar"
    return "en"


def split_sentences(paragraph: str, max_chars: int = 380) -> list[str]:
    """Split a paragraph into clean sentences for high-accuracy neural translation."""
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


@dataclass
class TranslationResult:
    source_text: str
    translated_text: str
    source_lang: str
    target_lang: str
    elapsed_ms: int = 0
    engine_name: str = "NLLB-200"


class _NLLBModel:
    """Meta NLLB-200-distilled-600M quantized INT8 via CTranslate2 + SentencePiece."""

    def __init__(self, model_dir: Path) -> None:
        model_bin = model_dir / "model.bin"
        sp_file = model_dir / "sentencepiece.bpe.model"
        if not model_bin.exists() or not sp_file.exists():
            raise FileNotFoundError(
                f"NLLB-200 offline model not found in {model_dir}. Run download_models.py first."
            )
        cpu_threads = max(2, min(8, (os.cpu_count() or 4)))
        self.translator = ctranslate2.Translator(
            str(model_dir),
            device="cpu",
            compute_type="int8",
            inter_threads=1,
            intra_threads=cpu_threads,
        )
        self.sp = spm.SentencePieceProcessor()
        self.sp.load(str(sp_file))

    def translate_sentences(self, sentences: list[str], src_lang: str, tgt_lang: str) -> list[str]:
        if not sentences:
            return []
        src_code = NLLB_LANG_CODES[src_lang]
        tgt_code = NLLB_LANG_CODES[tgt_lang]

        tokenized = [[src_code] + self.sp.encode(s, out_type=str) + ["</s>"] for s in sentences]
        target_prefix = [[tgt_code]] * len(sentences)

        results = self.translator.translate_batch(
            tokenized,
            target_prefix=target_prefix,
            beam_size=4,
            length_penalty=1.0,
            repetition_penalty=1.08,
            no_repeat_ngram_size=3,
            max_decoding_length=512,
        )

        outputs: list[str] = []
        for res in results:
            tokens = res.hypotheses[0] if res.hypotheses else []
            # Remove target language prefix token and special control tokens
            clean_tokens = [t for t in tokens if t not in SPECIAL_TOKENS]
            decoded = self.sp.decode(clean_tokens).strip()
            outputs.append(decoded)
        return outputs


class OfflineTranslator:
    """Thread-safe 100% offline English <-> Arabic translator powered by Meta NLLB-200."""

    def __init__(self, models_dir: Path = MODELS_DIR) -> None:
        self.models_dir = models_dir
        self.nllb_dir = models_dir / "nllb-200-600M-int8"
        self._nllb: _NLLBModel | None = None
        self._lock = threading.Lock()

    @property
    def engine_label(self) -> str:
        return "NLLB-200 · Offline"

    def models_available(self) -> bool:
        return (
            (self.nllb_dir / "model.bin").exists()
            and (self.nllb_dir / "sentencepiece.bpe.model").exists()
        )

    def preload(self) -> None:
        self._get_model()

    def _get_model(self) -> _NLLBModel:
        with self._lock:
            if self._nllb is None:
                self._nllb = _NLLBModel(self.nllb_dir)
            return self._nllb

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
            return TranslationResult(
                source_text="",
                translated_text="",
                source_lang=src,
                target_lang=tgt,
                elapsed_ms=0,
                engine_name="NLLB-200",
            )

        src = detect_language(cleaned) if source_lang == "auto" else source_lang
        tgt = target_lang or ("ar" if src == "en" else "en")
        if src == tgt:
            tgt = "ar" if src == "en" else "en"

        t0 = time.perf_counter()
        model = self._get_model()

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

        translated_sentences = model.translate_sentences(all_sentences, src_lang=src, tgt_lang=tgt)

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
            engine_name="NLLB-200",
        )
