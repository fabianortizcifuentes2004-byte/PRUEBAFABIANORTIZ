"""Async SMTP client.

Thin wrapper around aiosmtplib so the rest of the app can send mail
without knowing about the transport. Swapping providers (SES, SendGrid,
Postmark) later is a one-class replacement.

In development mode the service fails *silent* — a flaky local SMTP
should not break the auth flow during development. In production it
re-raises so monitoring can catch delivery failures.
"""
from __future__ import annotations

import logging
from email.message import EmailMessage
from html import escape

import aiosmtplib  # type: ignore[import-untyped]

from app.core.config import Settings

logger = logging.getLogger(__name__)


class MailService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def _send(self, to: str, subject: str, text: str, html: str) -> None:
        message = EmailMessage()
        message["From"] = (
            f"{self.settings.mail_from_name} <{self.settings.mail_from_address}>"
        )
        message["To"] = to
        message["Subject"] = subject
        message.set_content(text)
        message.add_alternative(html, subtype="html")

        kwargs: dict[str, object] = {
            "hostname": self.settings.mail_host,
            "port": self.settings.mail_port,
            "start_tls": self.settings.mail_use_tls,
        }
        if self.settings.mail_username:
            kwargs["username"] = self.settings.mail_username
            kwargs["password"] = self.settings.mail_password.get_secret_value()

        try:
            await aiosmtplib.send(message, **kwargs)  # type: ignore[arg-type]
            logger.info("mail.sent to=%s subject=%r", to, subject)
        except Exception as exc:
            if self.settings.is_production:
                raise
            logger.warning("mail.failed (dev) to=%s reason=%s", to, exc)

    async def send_temporary_password(
        self,
        to: str,
        full_name: str,
        code: str,
        expires_in_minutes: int,
    ) -> None:
        subject = "Tu código de acceso a Clinical Docs"
        text = (
            f"Hola {full_name},\n\n"
            "Recibiste este mensaje porque se solicitó un código de acceso "
            "temporal para tu cuenta en Clinical Docs.\n\n"
            f"Tu código es: {code}\n\n"
            f"Este código expira en {expires_in_minutes} minutos y solo "
            "puede ser usado una vez. Si no solicitaste este acceso, "
            "ignora este mensaje.\n\n—\nClinical Docs"
        )
        html = _BUILD_EMAIL_TEMPLATE(full_name, code, expires_in_minutes)
        await self._send(to, subject, text, html)


def _BUILD_EMAIL_TEMPLATE(full_name: str, code: str, expires_in_minutes: int) -> str:
    return f"""\
<!DOCTYPE html>
<html><body style="margin:0;padding:0;background:#f4f6f8;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
<table width="100%" cellpadding="0" cellspacing="0" style="background:#f4f6f8;padding:40px 20px;">
<tr><td align="center"><table width="560" cellpadding="0" cellspacing="0" style="background:#ffffff;border-radius:12px;overflow:hidden;box-shadow:0 1px 3px rgba(0,0,0,0.08);">
<tr><td style="padding:32px 40px 16px 40px;border-bottom:1px solid #eef1f4;"><div style="font-size:13px;letter-spacing:0.08em;text-transform:uppercase;color:#6b7785;font-weight:600;">Clinical Docs</div></td></tr>
<tr><td style="padding:32px 40px;">
<h1 style="margin:0 0 16px 0;font-size:22px;font-weight:600;color:#0f172a;">Hola {escape(full_name)},</h1>
<p style="margin:0 0 24px 0;font-size:15px;line-height:1.6;color:#334155;">Recibiste este mensaje porque se solicitó un código de acceso temporal para tu cuenta. Úsalo para iniciar sesión en el portal de pacientes.</p>
<div style="margin:24px 0;padding:24px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;text-align:center;">
<div style="font-size:12px;letter-spacing:0.1em;text-transform:uppercase;color:#64748b;margin-bottom:8px;">Código de acceso</div>
<div style="font-family:'SF Mono',Menlo,Monaco,monospace;font-size:32px;font-weight:700;letter-spacing:0.15em;color:#0f172a;">{escape(code)}</div>
</div>
<p style="margin:0 0 8px 0;font-size:14px;color:#475569;">Este código expira en <strong>{expires_in_minutes} minutos</strong> y solo puede ser usado una vez.</p>
<p style="margin:0;font-size:14px;color:#475569;">Si no solicitaste este acceso, simplemente ignora este correo.</p>
</td></tr>
<tr><td style="padding:20px 40px;background:#f8fafc;border-top:1px solid #eef1f4;font-size:12px;color:#94a3b8;">Este es un mensaje automático. Por favor no respondas a este correo.</td></tr>
</table></td></tr></table></body></html>"""
