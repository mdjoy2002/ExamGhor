from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string


def send_branded_email(subject, text_body, html_template, context, recipient_list):
    message = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=recipient_list,
    )
    message.attach_alternative(
        render_to_string(html_template, context),
        "text/html",
    )
    return message.send(fail_silently=False)
