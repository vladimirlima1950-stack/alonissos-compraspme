#main.py

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

try:
    from .pme_000_pipeline import run_pme_pipeline
    from .translation import normalize_lang, t
except ImportError:
    from pme_000_pipeline import run_pme_pipeline
    from translation import normalize_lang, t

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("alonissos_compraspme.main")

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}

app = FastAPI(
    title="Alonissos Compras PME API",
    description="API isolada por cliente para avaliação de desempenho de fornecedores (FLT/SLT) e planejamento.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Armazenamento temporário por sessão/cliente para chamadas em etapas
# (upload_pedidos, upload_entregas, upload_leadtime -> processar_compraspme).
# Os arquivos ficam em diretório temporário exclusivo e são SEMPRE apagados ao final.
_STAGED_SESSIONS: Dict[str, Dict[str, Any]] = {}


def _get_session_bucket(session_key: str) -> Dict[str, Any]:
    bucket = _STAGED_SESSIONS.get(session_key)
    if bucket is None:
        temp_dir = Path(tempfile.mkdtemp(prefix=f"pme_staged_{session_key}_"))
        bucket = {
            "dir": temp_dir,
            "files": {},
        }
        _STAGED_SESSIONS[session_key] = bucket
    return bucket


def _cleanup_dir(target_dir: Path) -> None:
    if target_dir and target_dir.exists():
        shutil.rmtree(target_dir, ignore_errors=True)


def _validate_extension(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Formato não suportado para '{filename}'. Envie apenas .csv ou .xlsx.",
        )
    return ext


async def _save_upload_file(upload: UploadFile, target_dir: Path, fallback_name: str) -> Path:
    """Valida extensão e salva um UploadFile em diretório temporário exclusivo."""
    raw_name = Path(upload.filename or fallback_name).name
    safe_name = raw_name or fallback_name
    _validate_extension(safe_name)

    dest_path = target_dir / safe_name
    content = await upload.read()
    if not content:
        raise HTTPException(status_code=400, detail=f"Arquivo vazio enviado: {safe_name}")

    dest_path.write_bytes(content)
    return dest_path


def _execute_pipeline_background(
    *,
    client_id: str,
    recipient_email: str,
    input_files: Dict[str, Path],
    lang: str,
    send_email: bool,
    cleanup_dir: Path,
) -> None:
    """
    Executa o pipeline em segundo plano (BackgroundTasks) e garante a remoção
    dos arquivos enviados ao término, independentemente de sucesso ou erro.
    """
    try:
        result = run_pme_pipeline(
            client_id=client_id,
            recipient_email=recipient_email,
            input_files=input_files,
            lang=lang,
            send_email=send_email,
        )
        logger.info(
            "Execução em segundo plano finalizada | client_id=%s | status=%s",
            client_id,
            result.get("status"),
        )
    except Exception:
        logger.exception(
            "Erro inesperado na execução em segundo plano | client_id=%s",
            client_id,
        )
    finally:
        _cleanup_dir(cleanup_dir)


@app.get("/health")
def health_check() -> Dict[str, Any]:
    """Endpoint de verificação de saúde para deploy no Railway."""
    return {
        "status": "ok",
        "service": "alonissos-compraspme",
    }


@app.post("/upload_pedidos")
async def upload_pedidos(
    file: UploadFile = File(...),
    client_id: str = Form("default_client"),
) -> Dict[str, Any]:
    """Recebe o arquivo de pedidos (.csv ou .xlsx) para processamento em etapas."""
    safe_client = (client_id or "default_client").strip()
    bucket = _get_session_bucket(safe_client)
    saved = await _save_upload_file(file, bucket["dir"], "pedidos_upload.csv")
    bucket["files"]["orders"] = saved
    return {"status": "ok", "mensagem": f"Arquivo '{saved.name}' recebido com sucesso."}


@app.post("/upload_entregas")
async def upload_entregas(
    file: UploadFile = File(...),
    client_id: str = Form("default_client"),
) -> Dict[str, Any]:
    """Recebe o arquivo de entregas (.csv ou .xlsx) para processamento em etapas."""
    safe_client = (client_id or "default_client").strip()
    bucket = _get_session_bucket(safe_client)
    saved = await _save_upload_file(file, bucket["dir"], "entregas_upload.csv")
    bucket["files"]["deliveries"] = saved
    return {"status": "ok", "mensagem": f"Arquivo '{saved.name}' recebido com sucesso."}


@app.post("/upload_leadtime")
async def upload_leadtime(
    file: UploadFile = File(...),
    client_id: str = Form("default_client"),
) -> Dict[str, Any]:
    """Recebe o arquivo de leadtime (.csv ou .xlsx) para processamento em etapas."""
    safe_client = (client_id or "default_client").strip()
    bucket = _get_session_bucket(safe_client)
    saved = await _save_upload_file(file, bucket["dir"], "leadtime_upload.csv")
    bucket["files"]["leadtimes"] = saved
    return {"status": "ok", "mensagem": f"Arquivo '{saved.name}' recebido com sucesso."}


@app.api_route("/processar_compraspme", methods=["GET", "POST"])
def processar_compraspme(
    background_tasks: BackgroundTasks,
    email: str = Query(...),
    nome: str = Query(""),
    client_id: str = Query("default_client"),
    lang: str = Query("pt"),
) -> JSONResponse:
    """
    Valida os 3 arquivos enviados nas etapas anteriores, agenda a execução em segundo plano
    para não prender o cliente na tela e retorna imediatamente.
    """
    resolved_lang = normalize_lang(lang)
    safe_client = (client_id or nome or "default_client").strip()
    safe_email = (email or "").strip()

    if not safe_email or "@" not in safe_email:
        raise HTTPException(status_code=400, detail="Parâmetro 'email' inválido.")

    bucket = _STAGED_SESSIONS.pop(safe_client, None)
    if not bucket:
        return JSONResponse(
            status_code=400,
            content={"status": "erro", "mensagem": t("error_missing_files", resolved_lang)},
        )

    staged_dir: Path = bucket["dir"]
    staged_files: Dict[str, Path] = dict(bucket.get("files") or {})

    if not all(k in staged_files for k in ("orders", "deliveries", "leadtimes")):
        _cleanup_dir(staged_dir)
        return JSONResponse(
            status_code=400,
            content={"status": "erro", "mensagem": t("error_missing_files", resolved_lang)},
        )

    background_tasks.add_task(
        _execute_pipeline_background,
        client_id=safe_client,
        recipient_email=safe_email,
        input_files=staged_files,
        lang=resolved_lang,
        send_email=True,
        cleanup_dir=staged_dir,
    )

    queued_msg = (
        "Processing queued. You will receive the results by email shortly."
        if resolved_lang == "en"
        else "Processamento iniciado em fila. Você receberá o resultado por e-mail em breve."
    )

    return JSONResponse(
        status_code=202,
        content={
            "status": "queued",
            "client_id": safe_client,
            "lang": resolved_lang,
            "mensagem": queued_msg,
        },
    )


@app.post("/process-pme")
async def process_pme(
    background_tasks: BackgroundTasks,
    client_id: str = Form(...),
    recipient_email: str = Form(...),
    lang: str = Form("pt"),
    send_email: bool = Form(True),
    orders_file: UploadFile = File(...),
    deliveries_file: UploadFile = File(...),
    leadtime_file: UploadFile = File(...),
) -> JSONResponse:
    """
    Endpoint direto em requisição única: recebe os 3 arquivos (.csv ou .xlsx),
    agenda o processamento isolado em segundo plano e libera a resposta imediatamente.
    """
    resolved_lang = normalize_lang(lang)
    safe_client_id = (client_id or "").strip()
    safe_email = (recipient_email or "").strip()

    if not safe_client_id:
        raise HTTPException(status_code=400, detail="Parâmetro 'client_id' é obrigatório.")
    if not safe_email or "@" not in safe_email:
        raise HTTPException(status_code=400, detail="Parâmetro 'recipient_email' inválido.")

    run_token = uuid.uuid4().hex[:8]
    upload_dir = Path(tempfile.mkdtemp(prefix=f"pme_upload_{safe_client_id}_{run_token}_"))

    try:
        orders_saved = await _save_upload_file(orders_file, upload_dir, "orders_input.csv")
        deliveries_saved = await _save_upload_file(deliveries_file, upload_dir, "deliveries_input.csv")
        leadtime_saved = await _save_upload_file(leadtime_file, upload_dir, "leadtime_input.csv")
    except Exception:
        _cleanup_dir(upload_dir)
        raise

    input_files: Dict[str, Path] = {
        "orders": orders_saved,
        "deliveries": deliveries_saved,
        "leadtimes": leadtime_saved,
    }

    background_tasks.add_task(
        _execute_pipeline_background,
        client_id=safe_client_id,
        recipient_email=safe_email,
        input_files=input_files,
        lang=resolved_lang,
        send_email=send_email,
        cleanup_dir=upload_dir,
    )

    queued_msg = (
        "Processing queued. You will receive the results by email shortly."
        if resolved_lang == "en"
        else "Processamento iniciado em fila. Você receberá o resultado por e-mail em breve."
    )

    return JSONResponse(
        status_code=202,
        content={
            "status": "queued",
            "client_id": safe_client_id,
            "lang": resolved_lang,
            "message": queued_msg,
        },
    )


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)
