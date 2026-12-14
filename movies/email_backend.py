import base64
import os
from email.utils import parseaddr

import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend


class BrevoEmailBackend(BaseEmailBackend):

    API_URL = "https://api.brevo.com/v3/smtp/email"

    def send_messages(self, email_messages):
        if not email_messages:
            return 0

        api_key = os.getenv("BREVO_API_KEY")

        if not api_key:
            raise RuntimeError("BREVO_API_KEY is missing.")

        sent_count = 0

        for message in email_messages:
            sender_name, sender_email = parseaddr(
                message.from_email or settings.DEFAULT_FROM_EMAIL
            )

            payload = {
                "sender": {
                    "name": sender_name or "BookMySeat",
                    "email": sender_email,
                },
                "to": [
                    {"email": address}
                    for address in message.to
                ],
                "subject": message.subject,
                "textContent": message.body,
            }

            if message.cc:
                payload["cc"] = [
                    {"email": address}
                    for address in message.cc
                ]

            if message.bcc:
                payload["bcc"] = [
                    {"email": address}
                    for address in message.bcc
                ]

            if message.reply_to:
                payload["replyTo"] = {
                    "email": parseaddr(message.reply_to[0])[1]
                }

            if message.attachments:
                attachments = []

                for attachment in message.attachments:
                    if isinstance(attachment, tuple):
                        filename, content, mimetype = attachment
                    else:
                        filename = attachment.get_filename()
                        content = attachment.get_payload(decode=True)

                    if isinstance(content, str):
                        content = content.encode("utf-8")

                    attachments.append({
                        "name": filename,
                        "content": base64.b64encode(
                            content
                        ).decode("ascii"),
                    })

                payload["attachment"] = attachments

            response = requests.post(
                self.API_URL,
                headers={
                    "accept": "application/json",
                    "api-key": api_key,
                    "content-type": "application/json",
                },
                json=payload,
                timeout=20,
            )

            response.raise_for_status()
            sent_count += 1

        return sent_count
