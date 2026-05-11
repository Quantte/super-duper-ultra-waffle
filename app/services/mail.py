from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr
import smtplib

from app.core.config import get_settings


@dataclass(frozen=True)
class MailMessage:
    to_email: str
    subject: str
    text: str


class Mailer:
    def send(self, message: MailMessage) -> None:
        settings = get_settings()
        if not settings.mail_enabled:
            return

        email = EmailMessage()
        email["From"] = formataddr((settings.mail_from_name, settings.mail_from_email))
        email["To"] = message.to_email
        email["Subject"] = message.subject
        email.set_content(message.text)

        smtp_class = smtplib.SMTP_SSL if settings.mail_use_ssl else smtplib.SMTP
        with smtp_class(
            settings.mail_host,
            settings.mail_port,
            timeout=settings.mail_timeout_seconds,
        ) as smtp:
            if settings.mail_use_tls and not settings.mail_use_ssl:
                smtp.starttls()
            if settings.mail_username:
                smtp.login(settings.mail_username, settings.mail_password or "")
            smtp.send_message(email)


def send_mail(message: MailMessage) -> None:
    Mailer().send(message)


def send_welcome_email(email: str) -> None:
    send_mail(
        MailMessage(
            to_email=email,
            subject="Welcome to SecretStore",
            text=(
                "Your SecretStore account is ready.\n\n"
                "You can now create projects, environments, and manage secrets."
            ),
        )
    )


def send_email_changed_notice(email: str) -> None:
    send_mail(
        MailMessage(
            to_email=email,
            subject="SecretStore email changed",
            text="Your SecretStore account email was changed to this address.",
        )
    )


def send_password_reset_email(email: str, token: str) -> None:
    settings = get_settings()
    reset_url = f"{settings.app_base_url.rstrip('/')}/reset-password/{token}"
    send_mail(
        MailMessage(
            to_email=email,
            subject="Reset your SecretStore password",
            text=(
                "We received a request to reset your SecretStore password.\n\n"
                f"Choose a new password here:\n{reset_url}\n\n"
                "This link expires in 1 hour. If you did not request this, you can ignore it."
            ),
        )
    )


def send_project_invitation(email: str, project_name: str, inviter_email: str, token: str) -> None:
    settings = get_settings()
    invite_url = f"{settings.app_base_url.rstrip('/')}/invitations/{token}"
    send_mail(
        MailMessage(
            to_email=email,
            subject=f"SecretStore invitation to {project_name}",
            text=(
                f"{inviter_email} invited you to join {project_name} on SecretStore.\n\n"
                f"Accept the invitation here:\n{invite_url}\n\n"
                "This invitation expires in 7 days."
            ),
        )
    )
