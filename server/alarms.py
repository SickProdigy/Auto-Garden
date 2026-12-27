"""Send only to destinations provisioned by the operator."""

import json
import smtplib
import ssl
import urllib.request
from email.message import EmailMessage


def send(kind, cfg, text):
    if kind == "email":
        mail = EmailMessage()
        mail["Subject"] = "Auto-Garden alert"
        mail["From"] = cfg["from"]
        mail["To"] = cfg["to"]
        mail.set_content(text)
        with smtplib.SMTP_SSL(
            cfg["host"],
            cfg.get("port", 465),
            timeout=10,
            context=ssl.create_default_context(),
        ) as smtp:
            if cfg.get("username"):
                smtp.login(cfg["username"], cfg["password"])
            smtp.send_message(mail)
        return
    if kind not in ("discord", "sms") or not cfg["url"].startswith("https://"):
        raise ValueError("Invalid notification destination")
    payload = (
        {"content": text, "allowed_mentions": {"parse": []}}
        if kind == "discord"
        else {"to": cfg["to"], "message": text}
    )
    headers = {"Content-Type": "application/json"}
    if kind == "sms":
        headers["Authorization"] = "Bearer " + cfg["token"]
    req = urllib.request.Request(cfg["url"], json.dumps(payload).encode(), headers)
    with urllib.request.build_opener(NoRedirect).open(req, timeout=10) as response:
        if not 200 <= response.status < 300:
            raise ValueError("Delivery rejected")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None
