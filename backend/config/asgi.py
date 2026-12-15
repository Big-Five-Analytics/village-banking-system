import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
# Django Channels (group chat WebSockets) will wrap this application in the communication phase.
application = get_asgi_application()
