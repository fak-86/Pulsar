"""A pinned, local CPU translator. No downloads during reading, no remote fallbacks."""

import hashlib
import logging
import os
import re
import tempfile
import threading
from functools import lru_cache
from pathlib import Path
from zipfile import ZipFile

import httpx

from .chinese import CJK, ENGLISH_PROSE, traditional
from .db import folder

URL = "https://argos-net.com/v1/translate-en_zh-1_9.argosmodel"
SHA = "433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab"
FILES = (
    "sentencepiece.model",
    "model/config.json",
    "model/shared_vocabulary.json",
    "model/model.bin",
    "README.md",
)
guard = threading.Lock()
log = logging.getLogger(__name__)


def target():
    return folder() / "models" / "translate-en_zh-1_9"


def install():
    """Verify before reading. Only load the tokenizer and CTranslate2 model files."""
    dest = target()
    if dest.is_dir() and all((dest / name).is_file() for name in FILES):
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    archive = dest.parent / "en_zh.argosmodel"
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        tmp = Path(tmp)
        if not archive.exists():
            archive = tmp / "package.zip"
            with (
                httpx.stream("GET", URL, timeout=90, follow_redirects=True) as response,
                archive.open("wb") as out,
            ):
                response.raise_for_status()
                for chunk in response.iter_bytes(65536):
                    if out.tell() + len(chunk) > 80_000_000:
                        raise ValueError("翻譯套件超過預期大小")
                    out.write(chunk)
        with archive.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != SHA:
                raise ValueError("翻譯套件版本或校驗碼不符，請查閱開發文件")
        with ZipFile(archive) as package:
            for name in FILES:
                path = dest / name
                path.parent.mkdir(exist_ok=True, parents=True)
                pending = tmp / path.name
                pending.write_bytes(package.read(dest.name + "/" + name))
                pending.replace(path)
    return dest


@lru_cache(1)
def engine(path):
    from ctranslate2 import Translator
    from sentencepiece import SentencePieceProcessor

    sp = SentencePieceProcessor(model_proto=(path / "sentencepiece.model").read_bytes())
    model = Translator(
        str(path / "model"), device="cpu", compute_type="int8", intra_threads=3, inter_threads=1
    )
    return sp, model


def normalize(line):
    line = traditional(line.replace("▁", " ").strip())
    line = re.sub(r"\s*([，。、；：！？])\s*", r"\1", line)
    line = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", line)
    line = re.sub(r"(?<=[\u3400-\u9fff])\s*,\s*", "，", line)
    line = re.sub(r"(?<=[\u3400-\u9fff])\s*\.$", "。", line)
    line = re.sub(r"(?<=[a-zA-Z])\s*,\s*(?=[\u3400-\u9fff])", "，", line)
    line = re.sub(r"(?<=[\u3400-\u9fff])\s*\?\s*$", "？", line)
    return (
        line.strip()
        .replace("跟蹤", "追蹤")
        .replace("實時", "即時")
        .replace("計算機", "電腦")
        .replace("模型重量", "模型權重")
        .replace("反饋", "回饋")
        .replace("基準集", "基準測試集")
        .replace("多專家的", "多專家")
        .replace("圖形卡", "顯示卡")
    )


def acceptable(text):
    return bool(
        len(CJK.findall(text)) >= 3
        and not ENGLISH_PROSE.search(text)
        and not re.search(r"(.{2,12})\1{3}", text)
    )


TERMS = {
    "sweet potato": "地瓜",
    "computer vision": "電腦視覺",
    "machine learning": "機器學習",
    "chrome extension": "Chrome 擴充功能",
    "helper app": "輔助程式",
    "mouse actions": "滑鼠操作",
    "benchmark": "基準測試",
    "multi-expert": "多專家",
    "dense multi-object tracking": "密集場景多目標追蹤",
    "vanilla attention": "標準注意力機制",
    "dense motion estimation": "密集運動估計",
    "autonomous driving": "自動駕駛",
    "computer use": "電腦操作",
    "q-gated attention": "Q-Gated Attention",
    "ai agents": "AI Agent",
    "ai agent": "AI Agent",
    "object tracking": "物件追蹤",
    "multi-object tracking": "多目標追蹤",
    "player tracking": "球員追蹤",
    "world model": "世界模型",
    "world models": "世界模型",
    "occlusion": "遮擋",
    "volleyball": "排球",
    "model weights": "模型權重",
    "agents": "AI Agent",
    "clinical agents": "臨床 AI Agent",
    "agentic": "Agent",
    "embodied ai": "具身 AI",
    "computer-use agents": "電腦操作代理程式",
    "vision-language-action": "視覺語言動作",
    "tracking framework": "追蹤框架",
    "attention mechanism": "注意力機制",
    "attention": "注意力機制",
    "ball-path": "球路",
    "touch stats": "觸球統計",
    "feature maps": "特徵圖",
    "tokens": "Token",
    "mistral ai": "Mistral AI",
    "open-weight": "開放權重",
    "real-time": "即時",
    "code review": "程式碼審查",
    "pose estimation": "姿態估計",
    "agent": "AI Agent",
}
TERM_PATTERN = re.compile(
    r"\b(?:(?i:"
    + "|".join(re.escape(w) for w in sorted(TERMS, key=len, reverse=True))
    + r")|[A-Z]{2,}[\w-]*|[A-Za-z]*[a-z][A-Z][A-Za-z0-9-]*|[A-Z][a-zA-Z]*-[A-Z][\w-]+)\b"
)


def protect(line):
    mapping = {}

    def replace(m):
        if len(mapping) > 23:
            return m.group()
        k = "ZZ" + chr(65 + len(mapping)) + "Z"
        mapping[k] = TERMS.get(m.group().casefold(), m.group())
        return k

    return TERM_PATTERN.sub(replace, line), mapping


def lines(texts):
    result = [""] * len(texts)
    english = []
    ids = []
    for i, t in enumerate(texts):
        if acceptable(t):
            result[i] = normalize(t)
        elif re.search(r"[a-zA-Z]{3}", t) and not re.search(
            r"[\u3040-\u30ff\uac00-\ud7af\u0400-\u04FF]", t
        ):
            english.append(t)
            ids.append(i)
    if (
        english
        and (target() / "model/model.bin").exists()
        and os.getenv("PULSAR_TRANSLATE", "1") != "0"
    ):
        with guard:
            sp, model = engine(target())
            masked = [protect(line) for line in english]
            data = [sp.encode(line, out_type=str)[:240] for line, _ in masked]
            translated = model.translate_batch(
                data, beam_size=3, max_decoding_length=224, repetition_penalty=1.1
            )
        for i, h, (_, mapping) in zip(ids, translated, masked, strict=True):
            zh = normalize(sp.decode(h.hypotheses[0]))
            if any(k not in zh for k in mapping) or any(
                n not in texts[i] for n in re.findall(r"\d+(?:\.\d+)?", zh)
            ):
                continue
            for k, v in mapping.items():
                zh = re.sub("ZZ+" + k[2] + "Z+", lambda _m, value=v: value, zh)
            if acceptable(zh) and not re.search(r"ZZ[A-Z]Z", zh):
                result[i] = normalize(zh)
    return result


_METHOD = re.compile(r"\b(?:propose|introduce|present|develop|design|proposed)\b", re.IGNORECASE)
_EVIDENCE = re.compile(
    r"\b(?:results|show|achieve|outperforms?|demonstrate|experiments)\b", re.IGNORECASE
)


def excerpts(item):
    raw = re.sub(r"https?://\S+", "", item.get("excerpt", ""))
    raw = " ".join(raw.split())
    raw = re.sub(
        r"^.{0,110}\b(?:min read|Back to Blog)\s+(?:Thinking\s+Summary\s+)?",
        "",
        raw,
        flags=re.IGNORECASE,
    )
    parts = [
        p.strip() for p in re.split(r"(?<=[.!?])\s+(?=[A-Z])|(?<=。)", raw) if 9 <= len(p) <= 480
    ]
    if item["kind"] == "discovery" and item.get("event_type") == "shared":
        if re.search(r"\d", item["title"]):
            return []
        return [item["title"].removeprefix("Show HN: ")]
    if item["kind"] != "paper":
        return parts[:2]
    method = next((p for p in parts if _METHOD.search(p)), None)
    evidence = next((p for p in reversed(parts) if _EVIDENCE.search(p)), None)
    return list(
        dict.fromkeys(
            p for p in [parts[0] if parts and len(parts[0]) <= 190 else None, method, evidence] if p
        )
    )[:3]


def enrich(item, result):
    if result.get("details") or item.get("meta", {}).get("network") == "x":
        return result
    title = item["title"] if item["kind"] == "paper" else ""
    prefix, sep, tail = title.partition(": ")
    if sep and len(prefix) < 26:
        title = tail
    else:
        prefix = ""
    originals = excerpts(item)
    try:
        translated, *sentences = cached_lines(
            str(target()), os.getenv("PULSAR_TRANSLATE", "1"), (title, *originals)
        )
    except (OSError, RuntimeError, ValueError, ImportError, IndexError) as exc:
        log.warning("離線翻譯失敗 (%s)", type(exc).__name__)
        return result
    finish = [
        (o, s if s.endswith(("？", "！", "?", "!")) else s.rstrip("。.") + "。")
        for o, s in zip(originals, sentences, strict=True)
        if s
    ]
    sentences = [s for _, s in finish]
    points = {}
    if item["kind"] == "paper":
        # Machine-translated method and result sentences become the 做了什麼 and 發現 points;
        # the opening sentence stays as the summary.
        rest = []
        for index, (original, sentence) in enumerate(finish):
            if index and _METHOD.search(original):
                points.setdefault("做了什麼", []).append(sentence.replace("我們", "作者"))
            elif index and _EVIDENCE.search(original):
                points.setdefault("發現", []).append(sentence.replace("我們", "作者"))
            else:
                rest.append(sentence)
        sentences = rest or sentences
    if not sentences and not translated:
        return result
    result = result.copy()
    # A short subject label avoids turning a mistranslated paper title into a claim.
    from .chinese import concepts

    labels = concepts(item)
    if item["kind"] == "paper" and labels and prefix:
        result["display_title"] = (
            (prefix + " · " if prefix else "") + "、".join(labels[:2]) + "研究"
        )
    elif translated:
        result["display_title"] = (prefix + " · " if prefix else "") + translated.rstrip("。")
    if sentences:
        attribution = {
            "news": "官方說明指出，",
            "paper": "依論文摘要，",
            "discovery": "社群分享的線索為",
        }.get(item["kind"], "")
        content = "".join(sentences)
        if item["kind"] == "paper":
            content = re.sub(r"^(為了?應對這一挑戰，|在本文中，)", "", content).replace(
                "我們", "作者"
            )
        result["summary"] = attribution + content
    if points:
        result["details"] = points
    basis = "僅根據摘要整理" if item["kind"] == "paper" else "來源摘錄"
    result["basis"] = basis + " · 本機機器翻譯，請核對原文與數字"
    return result


@lru_cache(768)
def cached_lines(directory, enabled, texts):
    return lines(texts)
