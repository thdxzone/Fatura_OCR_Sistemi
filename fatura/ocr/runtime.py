"""PaddleOCR'ı ayrı Python sürecinde çalıştırır.

Model yüklemek belge başına ~20 sn sürdüğü için süreç işler arasında açık
tutulur ve modeli bir kez yükler. Bellek boşa tutulmasın diye:
  * FATURA_OCR_IDLE_SECONDS (varsayılan 600) boyunca iş gelmezse süreç kapanır;
    0 verilirse her belgeden sonra kapanır (eski davranış).
  * FATURA_OCR_MAX_JOBS (varsayılan 200) işten sonra süreç yenilenir.
Süreç çökerse veya zaman aşımına uğrarsa öldürülür; sonraki belge yenisini açar.
"""

import atexit
from functools import lru_cache
import json
import logging
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import uuid

from fatura.paths import PROJECT_ROOT

LOG = logging.getLogger("fatura.ocr")
JOB_TIMEOUT = 900
START_TIMEOUT = 300


@lru_cache(maxsize=1)
def model_python():
    """Kurulu model ortamını bulur; eksik kurulumda eski motora sessizce dönmez."""
    executable = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    configured = os.environ.get("FATURA_OCR_PYTHON")
    candidates = (
        [Path(configured)]
        if configured
        else [
            PROJECT_ROOT / ".venv-ocr" / executable,
            Path(sys.executable),
        ]
    )
    for candidate in candidates:
        if not candidate.is_file():
            continue
        probe = subprocess.run(
            [
                str(candidate),
                "-c",
                "import importlib.util; assert all(importlib.util.find_spec(name) for name in ('paddleocr','paddle','pdfplumber','PIL'))",
            ],
            capture_output=True,
            timeout=15,
        )
        if probe.returncode == 0:
            return candidate
    raise RuntimeError(
        "PaddleOCR ortamı bulunamadı. kurulum/requirements-paddle.txt kurulumunu kontrol edin."
    )


def setting(name, default):
    value = int(os.environ.get(name, default))
    if value < 0:
        raise ValueError(f"{name} negatif olamaz.")
    return value


class OcrServer:
    """Tek bir kalıcı OCR süreci; işler sırayla (kilit altında) gönderilir."""

    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.replies = None
        self.jobs = 0
        self.idle_timer = None

    def _start(self):
        process = subprocess.Popen(
            [str(model_python()), "-m", "fatura.ocr.worker", "--reader", "paddle", "--serve"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,  # Paddle günlükleri konteyner günlüğüne gider
            cwd=PROJECT_ROOT,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        replies = queue.Queue()

        def pump():
            for line in process.stdout:
                replies.put(line)
            replies.put(None)  # süreç kapandı

        threading.Thread(target=pump, name="fatura-ocr-reply", daemon=True).start()
        self.process, self.replies, self.jobs = process, replies, 0
        ready = self._reply(START_TIMEOUT)
        if not ready.get("ready"):
            raise RuntimeError("OCR süreci başlatılamadı.")
        LOG.info("OCR süreci hazır (pid %s).", process.pid)

    def _reply(self, timeout):
        try:
            line = self.replies.get(timeout=timeout)
        except queue.Empty:
            self._stop()
            raise TimeoutError("OCR süreci zamanında yanıt vermedi.") from None
        if line is None:
            self._stop()
            raise RuntimeError("OCR süreci beklenmedik biçimde kapandı.")
        return json.loads(line)

    def _stop(self):
        process, self.process = self.process, None
        if process is None:
            return
        try:
            process.stdin.close()
            process.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
            process.wait()

    def _schedule_idle_stop(self, idle):
        if self.idle_timer:
            self.idle_timer.cancel()
        if idle == 0:
            self._stop()
            return

        def stop_if_idle():
            if self.lock.acquire(blocking=False):
                try:
                    if self.process is not None:
                        LOG.info("OCR süreci %s sn boşta kaldı; bellek bırakılıyor.", idle)
                        self._stop()
                finally:
                    self.lock.release()

        self.idle_timer = threading.Timer(idle, stop_if_idle)
        self.idle_timer.daemon = True
        self.idle_timer.start()

    def request(self, source, mime, output):
        with self.lock:
            if self.idle_timer:
                self.idle_timer.cancel()
            try:
                if self.process is None or self.process.poll() is not None:
                    self._start()
                job = str(uuid.uuid4())
                self.process.stdin.write(
                    json.dumps({"id": job, "source": str(source), "mime": mime, "output": str(output)}) + "\n"
                )
                self.process.stdin.flush()
                reply = self._reply(JOB_TIMEOUT)
                if reply.get("id") != job:
                    self._stop()
                    raise RuntimeError("OCR süreci yanıtı başka bir işe ait.")
                self.jobs += 1
                if not reply.get("ok"):
                    raise RuntimeError(reply.get("error") or "OCR başarısız.")
            except (BrokenPipeError, OSError) as error:
                self._stop()
                raise RuntimeError("OCR sürecine iş gönderilemedi.") from error
            finally:
                if self.process is not None and self.jobs >= setting("FATURA_OCR_MAX_JOBS", 200):
                    self._stop()
                self._schedule_idle_stop(setting("FATURA_OCR_IDLE_SECONDS", 600))

    def close(self):
        with self.lock:
            if self.idle_timer:
                self.idle_timer.cancel()
            self._stop()


SERVER = OcrServer()
atexit.register(SERVER.close)


def analyze_paddle(source, mime):
    source = Path(source).resolve()
    output = source.parent / "paddle-result.json"
    # Önceki denemeden kalan çıktı yeni denemenin sonucu kabul edilemez.
    output.unlink(missing_ok=True)
    SERVER.request(source, mime, output)
    result = json.loads(output.read_text(encoding="utf-8"))
    if result.get("reader") != "paddle":
        raise ValueError("PaddleOCR sonuç motoru doğrulanamadı.")
    return result
