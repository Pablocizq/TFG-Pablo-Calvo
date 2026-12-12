import os

from tfg.settings import *


DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': os.environ['TFG_TEST_DB_PATH'],
    }
}

ALLOWED_HOSTS = ['127.0.0.1', 'localhost', 'testserver']
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
MIDDLEWARE = list(MIDDLEWARE) + ['pruebas.testing.DeterministicGeminiMiddleware']
