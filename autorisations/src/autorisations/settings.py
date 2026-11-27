import os
from pathlib import Path
import ssl
from dotenv import dotenv_values, load_dotenv

#BASE_DIR = autorisations\autorisations\src
BASE_DIR = Path(__file__).resolve().parent.parent


# Chemin du fichier .env en fonction de l'environnement
ENVIRONMENT = os.getenv("DJANGO_ENV", "dev")  # dev par défaut, DJANGO_ENV=prod python manage.py runserver pour lancer en prod
# ENVIRONMENT = 'prod'
dotenv_path = BASE_DIR / f".env.{ENVIRONMENT}"
load_dotenv(dotenv_path)

# Activation explicite après migrations et essai ciblé ; strictement DEV pour cette phase.
FICHE_SUIVI_ENABLED = ENVIRONMENT == 'dev' and os.getenv('FICHE_SUIVI_ENABLED', 'false').lower() == 'true'



# SECRET_KEY = 'django-insecure-2#ru%4)n-z4&+jv-6m!6+6j1&s6#ro6+t*l_ldg-5pjif*97is'
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = True

ALLOWED_HOSTS = []

# Application definition
INSTALLED_APPS = [
    'autorisations.admin_config.SchemaGroupedAdminConfig',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'autorisations',
    'authent',
    'instruction',
    'backoffice.apps.BackofficeConfig',
    'BDD',
    'DS',
    'drf_yasg', #Swagger
    'django_filters',
    'rest_framework',
    'rest_framework.authtoken',
    'leaflet',
    'notifications.apps.NotificationsConfig',
]

# Module en cours de développement : aucun enregistrement admin en production.
if ENVIRONMENT == "dev":
    INSTALLED_APPS.append('document_generation.apps.DocumentGenerationConfig')

MIDDLEWARE = [
    'backoffice.middleware.BackOfficeLoggingMiddleware',
    'document_generation.middleware.TrackingVisitMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'BDD.middleware.API_PG_LogMiddleware',
]

ROOT_URLCONF = 'autorisations.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [
            # Doit précéder django.contrib.admin afin de surcharger uniquement
            # ses templates de navigation, notamment admin/app_list.html.
            os.path.join(BASE_DIR, 'autorisations/templates'),
            os.path.join(BASE_DIR, 'instruction/templates/instruction'),
            os.path.join(BASE_DIR, 'authent/templates/authent'),
            os.path.join(BASE_DIR, 'autorisations/templates/autorisations'),
        ],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'instruction.views.views.mes_dossiers_a_traiter_count',
                'instruction.views.views.mes_dossiers_a_receptionner_count',
                'instruction.views.views.mes_avis_action_a_faire',
                'instruction.context_processors.breadcrumb_context',
                'instruction.context_processors.dn_token_expiration',
                'instruction.context_processors.dn_api_status',
            ],
        },
    },
]

WSGI_APPLICATION = 'autorisations.wsgi.application'


# Database

# DATABASES = {
#     'default': {
#         'ENGINE': 'django.db.backends.sqlite3',
#         'NAME': BASE_DIR / 'db.sqlite3',
#     }
# }

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ.get('BDD_NAME'),
        'USER': os.environ.get('BDD_USER'),
        'PASSWORD': os.environ.get('BDD_PASSWORD'),
        'HOST': os.environ.get('BDD_HOSTNAME'),
        'PORT': os.environ.get('BDD_PORT'),
        'CONN_MAX_AGE': 0,
        'OPTIONS': {
            'options': '-c search_path=public,avis,documents,instruction,utilisateurs'
        },
        'TEST': {
            'NAME': 'test_autorisations',  # Base de test
            'OPTIONS': {
                'options': '-c search_path=public,avis,documents,instruction,utilisateurs'
            },
        }
    }
}


def _database_readonly_from_env_file(environment):
    """Construit une connexion de contrôle depuis .env.dev ou .env.prod."""
    values = dotenv_values(BASE_DIR / f".env.{environment}")
    config = {
        'NAME': values.get('BDD_NAME'),
        'USER': values.get('BDD_USER'),
        'PASSWORD': values.get('BDD_PASSWORD'),
        'HOST': values.get('BDD_HOSTNAME'),
        'PORT': values.get('BDD_PORT'),
    }
    if not all(config.values()):
        return None
    return {
        'ENGINE': 'django.db.backends.postgresql',
        **config,
        'CONN_MAX_AGE': 0,
        'OPTIONS': {
            'options': (
                '-c search_path=public,avis,documents,instruction,utilisateurs '
                '-c default_transaction_read_only=on '
                '-c statement_timeout=30000'
            ),
        },
        # Les tests ne doivent jamais viser les bases réelles.
        'TEST': {'MIRROR': 'default'},
    }


for _environment, _alias in (('dev', 'dev_readonly'), ('prod', 'prod_readonly')):
    _database_config = _database_readonly_from_env_file(_environment)
    if _database_config:
        DATABASES[_alias] = _database_config

# Archives temporaires et rapports de purge sur chaque environnement de dev.
PURGE_BDD_ARCHIVE_ROOT = os.environ.get(
    'PURGE_BDD_ARCHIVE_ROOT',
    str(BASE_DIR.parent.parent / 'miroir_dev_prod' / 'archives_bdd'),
)



# Password validation
# https://docs.djangoproject.com/en/5.1/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/5.1/topics/i18n/

LANGUAGE_CODE = 'fr'

TIME_ZONE = "Indian/Reunion"

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.1/howto/static-files/

STATIC_URL = 'static/'

STATICFILES_DIRS = [
    os.path.join(BASE_DIR, 'authent/static/'),
    os.path.join(BASE_DIR, 'instruction/static/'),
    os.path.join(BASE_DIR.parent.parent, "docs/site"),
]

# Default primary key field type
# https://docs.djangoproject.com/en/5.1/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Redirige vers la page d'accueil après connexion
LOGIN_REDIRECT_URL = '/'
LOGIN_URL = '/login/'

# Redirige vers la page de login après déconnexion
LOGOUT_REDIRECT_URL = '/login/'


LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'backoffice': {
            'format': '{asctime} {levelname} [{bo_section}] user={bo_user} user_id={bo_user_id} {bo_method} {bo_path} [{name}] {message}',
            'style': '{',
        },
        'generation': {
            'format': '{asctime} {levelname} [{name}] {message}',
            'style': '{',
        },
        'verbose': {
            'format': '{asctime} {levelname} {message}',
            'style': '{',
        },
    },
    'filters': {'backoffice_context': {'()': 'backoffice.logging.BackOfficeContextFilter'}},
    'handlers': {
        'backoffice_file': {
            'level': 'WARNING', 'class': 'logging.FileHandler',
            'filename': 'logs/backoffice.log', 'encoding': 'utf-8',
            'formatter': 'backoffice', 'filters': ['backoffice_context'],
        },
        'generation_file': {
            'level': 'INFO',
            'class': 'logging.FileHandler',
            'filename': 'logs/generation.log',
            'formatter': 'generation',
            'encoding': 'utf-8',
        },
       
        'ldap_file': {  # fichier pour les logs lié à l'authentification LDAP
            'level': 'DEBUG',
            'class': 'logging.FileHandler',
            'filename': 'logs/active_directory.log',
            'formatter': 'verbose',
            'encoding': 'utf-8',
        },
        'app_file': {  # fichier pour les logs Lecture/Ecriture fichiers par l'application
            'level': 'DEBUG',
            'class': 'logging.FileHandler',
            'filename': 'logs/app.log',
            'formatter': 'verbose',
            'encoding': 'utf-8',
        },
        'apiDS_file': { # fichier pour les logs de l'API DS
            'level': 'INFO',
            'class': 'logging.FileHandler',
            'filename': 'logs/apiDS.log', 
            'formatter': 'verbose',
            'encoding': 'utf-8',
        },
        'apiPG_file': { # fichier pour les logs de l'API Postgres
            'level': 'INFO',
            'class': 'logging.FileHandler',
            'filename': 'logs/apiPG.log', 
            'formatter': 'verbose',
            'encoding': 'utf-8',
        },
        'apiDM_file': { # fichier pour les logs de l'API Déclaration-manifestations
            'level': 'INFO',
            'class': 'logging.FileHandler',
            'filename': 'logs/apiDM.log', 
            'formatter': 'verbose',
            'encoding': 'utf-8',
        },
        'mails_file': { # fichier pour les logs de l'envoie des mails depuis l'appli
            'level': 'INFO',
            'class': 'logging.FileHandler',
            'filename': 'logs/mails.log', 
            'formatter': 'verbose',
            'encoding': 'utf-8',
        },
        'instruction_file': { # fichier pour les logs de l'ORM Django dans le cadre de l'instruction
            'level': 'INFO',
            'class': 'logging.FileHandler',
            'filename': 'logs/instruction.log', 
            'formatter': 'verbose',
            'encoding': 'utf-8',
        },
        'synchro_file': { # fichier pour les logs lors de la synchronisation entre Postgres et Démarche Numérique
            'level': 'INFO',
            'class': 'logging.FileHandler',
            'filename': 'logs/synchronisation.log', 
            'formatter': 'verbose',
            'encoding': 'utf-8',
        },
        'console': {  # pour affichage en console
            'level': 'DEBUG',
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'loggers': {
        'backoffice': {'handlers': ['backoffice_file'], 'level': 'WARNING', 'propagate': False},
        # Les modules futurs utilisant getLogger(__name__) heritent de ce routage.
        'document_generation': {
            'handlers': ['generation_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'backoffice.views.documents': {
            'handlers': ['generation_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'backoffice.views.balises': {
            'handlers': ['generation_file'],
            'level': 'INFO',
            'propagate': False,
        },
        
        'LDAP_LOGS': {  # logger pour Active Directory
            'handlers': ['ldap_file', 'console'],
            'level': 'DEBUG',  # Permet de tout capturer (INFO, WARNING, ERROR, etc.)
            'propagate': False,
        },
        'API_DS': {  # logger pour API DS
            'handlers': ['apiDS_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'API_PG': {
            'handlers': ['apiPG_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'API_DM': {
            'handlers': ['apiDM_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'ORM_DJANGO': {
            'handlers': ['instruction_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'SYNCHRONISATION': {
            'handlers': ['synchro_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'APP': {
            'handlers': ['app_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'MAIL': {
            'handlers': ['mails_file'],
            'level': 'INFO',
            'propagate': False,
        }
    }
}

# Capturer aussi les erreurs des services appeles par le back-office, sans
# changer leurs destinations habituelles. Le filtre exclut les autres requetes.
for logger_config in LOGGING['loggers'].values():
    if 'backoffice_file' not in logger_config['handlers']:
        logger_config['handlers'].append('backoffice_file')

#Choix entre l'authentification LDAP ou classique via Django

# AUTHENTICATION_BACKENDS = ['authent.LDAP.ldap_backend.LDAPBackend', 'django.contrib.auth.backends.ModelBackend',]
AUTHENTICATION_BACKENDS = ['django.contrib.auth.backends.ModelBackend', 'authent.LDAP.ldap_backend.LDAPBackend'] #Si on veut verif les users locaux avant LDAP


#SWAGGER
ACCOUNT_LOGOUT_ON_GET= True

SWAGGER_SETTINGS = {
    'LOGIN_URL': '/login/',
    'LOGOUT_URL': '/swagger/logout/',
    'USE_SESSION_AUTH': True, # Active l'authentification basée sur la session
    'TRANSLATIONS': {
        'en': 'English',
        'fr': 'Français'
    },
    'SECURITY_DEFINITIONS': {
        'Token': {
            'type': 'apiKey',
            'name': 'Authorization',
            'in': 'header',
            'description': "Ajoutez '<votre_token>' dans l'en-tête",
        },
    },
}

# Parametrage de l'API Postgres
REST_FRAMEWORK = {

    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',  # Exige une authentification par défaut
    ],

    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.TokenAuthentication',  # Auth par token
        'rest_framework.authentication.SessionAuthentication', 
    ],

    'DEFAULT_FILTER_BACKENDS': ['django_filters.rest_framework.DjangoFilterBackend'],
}


# EMAIL CONFIG

EMAIL_BACKEND = "autorisations.backends.UnsafeEmailBackend"
EMAIL_HOST = os.environ.get("EMAIL_HOST", "localhost")
# EMAIL_HOST = "toto"
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", 25))
# EMAIL_PORT = 0
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "false").lower() == "true"
EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "false").lower() == "true"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL")
DEFAULT_FROM_EMAIL_DEMANDEUR = os.environ.get("DEFAULT_FROM_EMAIL_DEMANDEUR")
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", 10))
# EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
# EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
# EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
# EMAIL_SSL_CONTEXT = os.environ.get("EMAIL_SSL_CONTEXT", "")

# NOTIFICATIONS
NOTIFS_PROD = os.getenv("NOTIF_PROD", "false").lower() == "true"
EMAIL_NOTIF_TEST = os.getenv("EMAIL_NOTIF_TEST")
