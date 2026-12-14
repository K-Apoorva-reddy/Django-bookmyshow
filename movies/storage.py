
import os
from pathlib import PurePosixPath

import cloudinary
import cloudinary.uploader
from cloudinary.utils import cloudinary_url

import requests
from django.core.files.base import ContentFile
from django.core.files.storage import Storage


class CloudinaryMediaStorage(Storage):

    def __init__(self):
        cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME")
        api_key = os.getenv("CLOUDINARY_API_KEY")
        api_secret = os.getenv("CLOUDINARY_API_SECRET")

        if not all([cloud_name, api_key, api_secret]):
            raise RuntimeError("Cloudinary environment variables are missing.")

        cloudinary.config(
            cloud_name=cloud_name,
            api_key=api_key,
            api_secret=api_secret,
            secure=True,
        )

    def _save(self, name, content):
        name = str(PurePosixPath(name))
        public_id = str(PurePosixPath(name).with_suffix(""))

        if hasattr(content, "seek"):
            content.seek(0)

        cloudinary.uploader.upload(
            content,
            public_id=public_id,
            overwrite=True,
            resource_type="image",
        )

        return name

    def _open(self, name, mode="rb"):
        response = requests.get(self.url(name), timeout=30)
        response.raise_for_status()
        return ContentFile(response.content, name=name)

    def url(self, name):
        path = PurePosixPath(name)
        public_id = str(path.with_suffix(""))
        file_format = path.suffix.lstrip(".")

        url, _ = cloudinary_url(
            public_id,
            format=file_format,
            secure=True,
            resource_type="image",
        )
        return url

    def exists(self, name):
        return False

    def get_available_name(self, name, max_length=None):
        return name

    def delete(self, name):
        public_id = str(PurePosixPath(name).with_suffix(""))
        cloudinary.uploader.destroy(
            public_id,
            resource_type="image",
            invalidate=True,
        )

    def path(self, name):
        raise NotImplementedError(
            "Cloudinary files do not have a local filesystem path."
        )
