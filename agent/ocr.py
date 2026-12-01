"""图片 → 文字（带坐标）。

后端优先级（自动挑第一个能用的）：
  1. **RapidOCR**（PP-OCR 模型，onnxruntime）——中文表格/数字准确率最高，推荐
  2. Windows.Media.Ocr —— 系统自带、离线，但会把 1116.33 认成 111633、把年份认成 "2m3"
  3. tesseract —— 装了才用

为什么默认不用 Windows OCR：实测一本 2005 年扫描版年鉴，
Windows OCR 把「1491.19」读成「149L19」、「1990」读成「1」、「1116.33」读成「111633」——
小数点直接丢，这在填报数据里是致命的。RapidOCR 同一页 1.00 置信度全对。
"""
from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

from .layout import Word

MAX_DIM = 2500  # Windows OCR 对单边尺寸有上限

_windows_usable: bool | None = None
_rapid = None


class OcrUnavailable(RuntimeError):
    pass


# ---------------------------------------------------------------- 后端探测

def _has_rapidocr() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def _has_windows() -> bool:
    global _windows_usable
    if _windows_usable is None:
        try:
            from winsdk.windows.media.ocr import OcrEngine  # noqa: F401
            _windows_usable = True
        except Exception:
            _windows_usable = False
    return _windows_usable


def backends() -> list[str]:
    out = []
    if _has_rapidocr():
        out.append("rapidocr")
    if _has_windows():
        out.append("windows")
    import shutil
    if shutil.which("tesseract"):
        out.append("tesseract")
    return out


def ocr_available() -> tuple[bool, str]:
    bs = backends()
    if not bs:
        return False, "没有可用的 OCR 引擎：pip install rapidocr-onnxruntime"
    name = {"rapidocr": "RapidOCR（推荐）", "windows": "Windows 自带 OCR", "tesseract": "tesseract"}[bs[0]]
    return True, name + (f"（备选：{'、'.join(bs[1:])}）" if len(bs) > 1 else "")


# ---------------------------------------------------------------- 各后端

def _rapid_words(img) -> list[Word]:
    global _rapid
    if not _has_rapidocr():
        raise OcrUnavailable("没装 rapidocr-onnxruntime")
    from rapidocr_onnxruntime import RapidOCR

    if _rapid is None:
        _rapid = RapidOCR()
    result, _elapse = _rapid(img)
    words: list[Word] = []
    for box, text, _score in (result or []):
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        if not text:
            continue
        words.append(Word(text=text, x0=min(xs), x1=max(xs), top=min(ys), bottom=max(ys)))
    return words


def _prep_for_windows(img):
    """Windows OCR 吃不下太大的图，先缩到上限内并增强对比。"""
    from PIL import Image, ImageOps

    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    scale = min(1.0, MAX_DIM / max(img.size))
    if scale < 1.0:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
    return ImageOps.autocontrast(ImageOps.grayscale(img), cutoff=1)


def _windows_words(img) -> list[Word]:
    from winsdk.windows.globalization import Language
    from winsdk.windows.graphics.imaging import BitmapDecoder
    from winsdk.windows.media.ocr import OcrEngine
    from winsdk.windows.storage import FileAccessMode, StorageFile

    prepped = _prep_for_windows(img)
    fd, name = tempfile.mkstemp(prefix="stat-agent-ocr-", suffix=".png")
    import os

    os.close(fd)
    path = Path(name)
    prepped.save(path)
    try:
        async def run():
            file = await StorageFile.get_file_from_path_async(str(path))
            stream = await file.open_async(FileAccessMode.READ)
            decoder = await BitmapDecoder.create_async(stream)
            bitmap = await decoder.get_software_bitmap_async()
            engine = None
            for tag in ("zh-Hans-CN", "zh-Hans", "zh-CN"):
                try:
                    engine = OcrEngine.try_create_from_language(Language(tag))
                except Exception:
                    engine = None
                if engine is not None:
                    break
            if engine is None:
                engine = OcrEngine.try_create_from_user_profile_languages()
            if engine is None:
                raise OcrUnavailable("系统里没有可用的中文 OCR 引擎")
            return await engine.recognize_async(bitmap)

        result = asyncio.run(run())
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    words: list[Word] = []
    for line in result.lines:
        for w in line.words:
            r = w.bounding_rect
            words.append(Word(text=w.text, x0=float(r.x), x1=float(r.x + r.width),
                              top=float(r.y), bottom=float(r.y + r.height)))
    return words


def _tesseract_words(img) -> list[Word]:
    import shutil
    import subprocess

    exe = shutil.which("tesseract")
    if not exe:
        raise OcrUnavailable("未找到 tesseract")
    fd, name = tempfile.mkstemp(prefix="stat-agent-ocr-", suffix=".png")
    import os

    os.close(fd)
    path = Path(name)
    img.save(path)
    try:
        proc = subprocess.run(
            [exe, str(path), "stdout", "-l", "chi_sim+eng", "--psm", "6", "tsv"],
            capture_output=True, text=True, encoding="utf-8", errors="ignore",
        )
    finally:
        path.unlink(missing_ok=True)
    if proc.returncode != 0:
        raise OcrUnavailable(f"tesseract 失败：{(proc.stderr or '')[:200]}")
    words: list[Word] = []
    for i, row in enumerate((proc.stdout or "").splitlines()):
        if i == 0:
            continue
        parts = row.split("\t")
        if len(parts) < 12:
            continue
        text = parts[11].strip()
        if not text:
            continue
        try:
            left, top, width, height = (float(parts[6]), float(parts[7]),
                                        float(parts[8]), float(parts[9]))
        except ValueError:
            continue
        words.append(Word(text=text, x0=left, x1=left + width, top=top, bottom=top + height))
    return words


# ---------------------------------------------------------------- 对外接口

def ocr_words(source, backend: str | None = None) -> list[Word]:
    """对图片（路径或 PIL.Image）做 OCR，返回带坐标的词。"""
    from PIL import Image

    if isinstance(source, (str, Path)):
        p = Path(source)
        if not p.exists():
            raise FileNotFoundError(p)
        img = Image.open(p)
        img.load()
    else:
        img = source
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")

    order = [backend] if backend else backends()
    errors: list[str] = []
    for name in order:
        fn = {"rapidocr": _rapid_words, "windows": _windows_words, "tesseract": _tesseract_words}.get(name)
        if fn is None:
            continue
        try:
            words = fn(img)
            if words:
                return words
            errors.append(f"{name}: 没识别到文字")
        except OcrUnavailable as e:
            errors.append(f"{name}: {e}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {type(e).__name__}: {e}")
    raise OcrUnavailable("所有 OCR 后端都不可用 → " + " | ".join(errors))


def ocr_text(source, backend: str | None = None) -> str:
    from .layout import group_lines

    return "\n".join("".join(w.text for w in line) for line in group_lines(ocr_words(source, backend)))
