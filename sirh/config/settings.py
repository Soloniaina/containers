"""
Paramètres de l'application GESTION RH.

Toute valeur sensible (clé secrète, mots de passe, clé de chiffrement) est lue
dans l'environnement : rien de secret n'est versionné.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None, cast=str):
    val = os.environ.get(name, default)
    if val is None:
        return None
    if cast is bool:
        return str(val).lower() in ("1", "true", "yes", "on")
    if cast is list:
        return [v.strip() for v in str(val).split(",") if v.strip()]
    return cast(val)


DEBUG = env("DJANGO_DEBUG", "false", bool)
SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-insecure-key-change-me" if DEBUG else None)
if not SECRET_KEY:
    raise RuntimeError("DJANGO_SECRET_KEY doit être défini en production.")

# Clé Fernet (base64 32 octets) pour chiffrer les données sensibles (RIB, n° de pièce d'identité).
FIELD_ENCRYPTION_KEY = env("FIELD_ENCRYPTION_KEY", "" if not DEBUG else "0" * 43 + "=")
if not DEBUG and not FIELD_ENCRYPTION_KEY and os.environ.get("DJANGO_SECRET_KEY") != "build":
    raise RuntimeError("FIELD_ENCRYPTION_KEY doit être défini en production.")

ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1", list)
CSRF_TRUSTED_ORIGINS = env("DJANGO_CSRF_TRUSTED_ORIGINS", "", list)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "simple_history",
    "axes",
    "csp",
    "core",
    "personnel",
    "paie",
    "tableau",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.middleware.SSORemoteUserMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "csp.middleware.CSPMiddleware",
    "simple_history.middleware.HistoryRequestMiddleware",
    "axes.middleware.AxesMiddleware",
    "core.middleware.AccessLogMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.menus",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Base de données : PostgreSQL en production, SQLite uniquement pour le développement / les tests.
if env("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("POSTGRES_DB"),
            "USER": env("POSTGRES_USER"),
            "PASSWORD": env("POSTGRES_PASSWORD"),
            "HOST": env("POSTGRES_HOST", "db"),
            "PORT": env("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": 60,
            "OPTIONS": {"sslmode": env("POSTGRES_SSLMODE", "prefer")},
        }
    }
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}

# --- Authentification -------------------------------------------------------
# 1) SSO Active Directory : Kerberos/SPNEGO géré par le reverse proxy, qui transmet
#    l'identité via l'en-tête REMOTE_USER (voir deploy/nginx.conf).
# 2) Repli : LDAP(S) vers l'AD si django-auth-ldap est installé et AUTH_LDAP_SERVER_URI défini.
# 3) Comptes locaux (administrateurs de secours) avec Argon2 et verrouillage anti-force brute.
AUTHENTICATION_BACKENDS = ["axes.backends.AxesStandaloneBackend"]
SSO_REMOTE_USER_ENABLED = env("SSO_REMOTE_USER_ENABLED", "false", bool)
SSO_REMOTE_USER_HEADER = env("SSO_REMOTE_USER_HEADER", "HTTP_X_REMOTE_USER")
if SSO_REMOTE_USER_ENABLED:
    AUTHENTICATION_BACKENDS.append("core.auth.ADRemoteUserBackend")
AUTH_LDAP_SERVER_URI = env("AUTH_LDAP_SERVER_URI", "")
if AUTH_LDAP_SERVER_URI:
    try:
        import ldap  # noqa: F401
        from django_auth_ldap.config import LDAPSearch  # noqa: F401

        AUTH_LDAP_BIND_DN = env("AUTH_LDAP_BIND_DN", "")
        AUTH_LDAP_BIND_PASSWORD = env("AUTH_LDAP_BIND_PASSWORD", "")
        AUTH_LDAP_USER_SEARCH = LDAPSearch(
            env("AUTH_LDAP_BASE_DN", ""), ldap.SCOPE_SUBTREE, "(sAMAccountName=%(user)s)"
        )
        AUTH_LDAP_START_TLS = env("AUTH_LDAP_START_TLS", "true", bool)
        AUTH_LDAP_USER_ATTR_MAP = {"first_name": "givenName", "last_name": "sn", "email": "mail"}
        AUTHENTICATION_BACKENDS.append("django_auth_ldap.backend.LDAPBackend")
    except ImportError:  # pragma: no cover
        pass
AUTHENTICATION_BACKENDS.append("django.contrib.auth.backends.ModelBackend")

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "tableau:accueil"
LOGOUT_REDIRECT_URL = "login"

# Verrouillage après 5 échecs pendant 30 minutes (par couple utilisateur + IP).
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 0.5
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True

# --- Sécurité HTTP ------------------------------------------------------------
SESSION_COOKIE_AGE = 60 * 30  # 30 minutes d'inactivité
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = env("DJANGO_SSL_REDIRECT", "true", bool)
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": ["'self'"],
        "script-src": ["'self'"],
        "style-src": ["'self'"],
        "img-src": ["'self'", "data:"],
        "font-src": ["'self'"],
        "frame-ancestors": ["'none'"],
        "form-action": ["'self'"],
        "base-uri": ["'self'"],
    }
}

# Fichiers téléversés : taille max et extensions autorisées (contrôlées dans core.validators).
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Indian/Antananarivo"
USE_I18N = True
USE_TZ = True
USE_THOUSAND_SEPARATOR = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))
MEDIA_URL = "/fichiers/"  # jamais servi directement : passe par une vue contrôlant l'habilitation
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"
        if not DEBUG
        else "django.contrib.staticfiles.storage.StaticFilesStorage"
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", "localhost")
EMAIL_PORT = env("EMAIL_PORT", "25", int)
EMAIL_USE_TLS = env("EMAIL_USE_TLS", "false", bool)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
APP_NOM = env("APP_NOM", "GESTION RH")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "sirh@localhost")

BACKUP_STATUS_FILE = Path(env("BACKUP_STATUS_FILE", str(BASE_DIR / "backups" / "status.json")))

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"std": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "std"}},
    "loggers": {
        "sirh.securite": {"handlers": ["console"], "level": "INFO"},
        "django.security": {"handlers": ["console"], "level": "WARNING"},
    },
}
