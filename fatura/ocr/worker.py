"""PaddleOCR'ı ayrı süreçte çalıştırır.

İki kip vardır:
  * Tek iş (--source/--output): belge okunur, süreç kapanır.
  * Sunucu (--serve): model bir kez yüklenir; stdin'den satır satır iş alır,
    sonucu iş dosyasına yazar ve stdout'a tek satırlık durum döner. Paddle'ın
    kendi çıktısı protokolü bozmasın diye stdout stderr'e yönlendirilir.
"""

import argparse
import json
import os
from pathlib import Path
import sys
import time
import traceback

from fatura.paths import MODELS_DIR

os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(MODELS_DIR / "paddlex"))
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

_BACKEND = None


def backend():
    """Model süreç başına bir kez yüklenir; sonraki belgeler aynı modeli kullanır."""
    global _BACKEND
    if _BACKEND is None:
        from fatura.ocr.paddle_reader import PaddleBackend

        _BACKEND = PaddleBackend()
    return _BACKEND


def run(reader, source, mime):
    from fatura.extraction.page_filter import is_blank_image
    from fatura.extraction.service import (
        NoInvoiceContent, image_record, merge_records, no_invoice_result, render_page,
    )
    from fatura.invoice import extract
    from fatura.metrics import peak_rss_bytes

    started = time.perf_counter()
    if mime == "application/pdf":
        pages = extract(source)
        if len(pages) > 30:
            raise ValueError("En fazla 30 sayfa yüklenebilir.")
        images = [render_page(source, source.parent, i + 1) for i in range(len(pages))]
    else:
        images = [source.parent / "page-1.png"]
    if reader != "paddle":
        raise ValueError("Bilinmeyen okuyucu.")

    # Boş sayfalar model yüklenmeden elenir; tamamen boş belgede model hiç yüklenmez.
    blank = [is_blank_image(image) for image in images]
    if all(blank):
        return no_invoice_result(reader)
    engine = backend()
    records = [None if empty else image_record(image, engine) for image, empty in zip(images, blank)]
    try:
        result = merge_records(records)
    except NoInvoiceContent:
        return no_invoice_result(reader)
    result["metrics"] = {
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "process_peak_rss_bytes": peak_rss_bytes(),
    }
    result["reader"] = reader
    result["needs_review"] = True
    return result


def write(output, result):
    temporary = output.with_suffix(".pending")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(output)


def serve(reader):
    protocol = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    if os.environ.get("FATURA_OCR_PRELOAD", "1") == "1":
        backend()  # model ilk belgeden önce, boştayken yüklenir
    protocol.write(json.dumps({"ready": True}) + "\n")
    for line in sys.stdin:
        job = json.loads(line)
        try:
            write(Path(job["output"]), run(reader, Path(job["source"]), job["mime"]))
            reply = {"id": job["id"], "ok": True}
        except Exception as error:  # noqa: BLE001 — hata ana sürece iletilir, süreç yaşar
            traceback.print_exc()
            reply = {"id": job["id"], "ok": False, "error": f"{type(error).__name__}: {error}"}
        protocol.write(json.dumps(reply, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader", choices=["paddle"], default="paddle")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--mime")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.serve:
        serve(args.reader)
    else:
        if not (args.source and args.mime and args.output):
            parser.error("--source, --mime ve --output gerekli (veya --serve).")
        write(args.output, run(args.reader, args.source, args.mime))
