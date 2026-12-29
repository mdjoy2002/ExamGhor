from email.mime.image import MIMEImage

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string


def send_branded_email(subject, text_body, html_template, context, recipient_list):
    message = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=recipient_list,
    )
    owl_path = finders.find("owl.gif")
    if owl_path:
        with open(owl_path, "rb") as owl_file:
            owl_image = MIMEImage(owl_file.read(), _subtype="gif")
        owl_image.add_header("Content-ID", "<exam-ghor-owl>")
        owl_image.add_header("Content-Disposition", "inline", filename="owl.gif")
        message.attach(owl_image)
        context = {**context, "owl_url": "cid:exam-ghor-owl"}
    else:
        context = {**context, "owl_url": ""}

    message.attach_alternative(
        render_to_string(html_template, context),
        "text/html",
    )
    return message.send(fail_silently=False)
