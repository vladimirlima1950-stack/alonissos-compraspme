# pme_040_envio_email.py

from __future__ import annotations

import base64
import json
import logging
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from .translation import normalize_lang, t

logger = logging.getLogger("alonissos_compraspme.envio_email")

RESEND_API_URL = "https://api.resend.com/emails"


def _get_resend_api_key() -> str:
    """Obtém a chave da API Resend a partir das variáveis de ambiente."""
    for env_var in ("RESEND_API_KEY", "RESEND_TOKEN", "EMAIL_API_KEY"):
        val = (os.getenv(env_var) or "").strip()
        if val:
            return val
    raise RuntimeError(
        "Chave da API Resend não configurada. Defina a variável de ambiente RESEND_API_KEY."
    )


def _get_sender_email() -> str:
    """Obtém o remetente padrão configurado para envio via Resend."""
    for env_var in ("RESEND_FROM_EMAIL", "FROM_EMAIL", "SENDER_EMAIL", "EMAIL_FROM"):
        val = (os.getenv(env_var) or "").strip()
        if val:
            return val
    return "Mupe Consultoria <noreply@mupeconsult.com>"


def _get_reply_to_email() -> Optional[str]:
    """Obtém endereço de resposta opcional."""
    for env_var in ("RESEND_REPLY_TO", "REPLY_TO_EMAIL"):
        val = (os.getenv(env_var) or "").strip()
        if val:
            return val
    return None


def _build_attachments(attachment_path: Optional[str | Path]) -> List[Dict[str, str]]:
    """Prepara anexo em base64 para a API da Resend quando informado."""
    if not attachment_path:
        return []
    path_obj = Path(attachment_path)
    if not path_obj.is_file():
        raise FileNotFoundError(f"Arquivo anexo não encontrado para envio de e-mail: {path_obj}")

    raw_bytes = path_obj.read_bytes()
    encoded = base64.b64encode(raw_bytes).decode("ascii")
    return [
        {
            "filename": path_obj.name,
            "content": encoded,
        }
    ]


def _post_resend_email(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Envia requisição POST autenticada para a API da Resend."""
    api_key = _get_resend_api_key()
    body_bytes = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(
        RESEND_API_URL,
        data=body_bytes,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "alonissos-compraspme/1.0",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp_text = resp.read().decode("utf-8", errors="replace")
            try:
                return json.loads(resp_text) if resp_text else {"status": "sent"}
            except json.JSONDecodeError:
                return {"status": "sent", "raw": resp_text}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Falha HTTP {exc.code} ao enviar e-mail via Resend: {err_body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Falha de rede ao conectar à API Resend: {exc.reason}") from exc


def send_email(
    *,
    to: str,
    subject: str,
    body: str,
    attachment_path: Optional[str | Path] = None,
    lang: str = "pt",
    client_id: str = "",
    is_error: bool = False,
) -> Dict[str, Any]:
    """
    Envia e-mail transacional via Resend (suporta texto puro e anexo opcional,
    como supplier_performance.xlsx no sucesso ou lista de leadtimes ausentes no bloqueio).
    """
    resolved_lang = normalize_lang(lang)
    recipient = (to or "").strip()
    if not recipient:
        raise ValueError("Endereço de e-mail do destinatário ('to') não informado.")

    sender = _get_sender_email()
    payload: Dict[str, Any] = {
        "from": sender,
        "to": [recipient],
        "subject": subject,
        "text": body,
    }

    reply_to = _get_reply_to_email()
    if reply_to:
        payload["reply_to"] = reply_to

    attachments = _build_attachments(attachment_path)
    if attachments:
        payload["attachments"] = attachments

    response = _post_resend_email(payload)
    logger.info(
        "E-mail enviado via Resend (%s | cliente=%s | bloqueio=%s | anexo=%s): id=%s",
        resolved_lang,
        client_id or "default",
        is_error,
        bool(attachments),
        response.get("id", "-"),
    )
    return {
        "sent": True,
        "provider": "resend",
        "response": response,
    }


def send_blocked_email(
    *,
    to: str,
    subject: Optional[str] = None,
    body: Optional[str] = None,
    missing_pairs: Optional[List[tuple[str, str]]] = None,
    lang: str = "pt",
    client_id: str = "",
    is_error: bool = True,
) -> Dict[str, Any]:
    """Envia o e-mail de bloqueio por falta de leadtime válido para Fornecedor + SKU."""
    resolved_lang = normalize_lang(lang)
    resolved_subject = subject or t("error_missing_leadtime_title", resolved_lang, client_id=client_id)

    if body:
        resolved_body = body
    else:
        pairs = missing_pairs or []
        lines = []
        for sup, sku in pairs:
            if resolved_lang == "en":
                lines.append(f"- Supplier: {sup} | SKU: {sku}")
            else:
                lines.append(f"- Fornecedor: {sup} | SKU: {sku}")
        missing_list_str = "\n".join(lines) if lines else "-"
        resolved_body = t(
            "error_missing_leadtime_body",
            resolved_lang,
            client_id=client_id,
            missing_list=missing_list_str,
        )

    return send_email(
        to=to,
        subject=resolved_subject,
        body=resolved_body,
        attachment_path=None,
        lang=resolved_lang,
        client_id=client_id,
        is_error=is_error,
    )


def send_report_email(
    *,
    to: str,
    subject: Optional[str] = None,
    body: Optional[str] = None,
    attachment_path: str | Path,
    period_label: str = "-",
    lang: str = "pt",
    client_id: str = "",
    is_error: bool = False,
) -> Dict[str, Any]:
    """Envia o e-mail com o relatório supplier_performance.xlsx em anexo."""
    resolved_lang = normalize_lang(lang)
    resolved_subject = subject or t(
        "email_subject_success",
        resolved_lang,
        period=period_label,
        client_id=client_id,
    )
    resolved_body = body or t(
        "email_body_success",
        resolved_lang,
        period=period_label,
        client_id=client_id,
    )

    return send_email(
        to=to,
        subject=resolved_subject,
        body=resolved_body,
        attachment_path=attachment_path,
        lang=resolved_lang,
        client_id=client_id,
        is_error=is_error,
    )
