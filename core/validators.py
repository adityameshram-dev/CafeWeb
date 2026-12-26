from django.core.exceptions import ValidationError


MAX_UPLOAD_SIZE = 5 * 1024 * 1024


def validate_image_size(file):
    if file.size > MAX_UPLOAD_SIZE:
        raise ValidationError("Image files must be 5 MB or smaller.")
