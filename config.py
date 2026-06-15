import os
from dotenv import load_dotenv

load_dotenv()

# Google Photos API config
CLIENT_SECRET_FILE = "secret-token.json"
API_NAME = "photoslibrary"
API_VERSION = "v1"
SCOPES = ["https://www.googleapis.com/auth/photoslibrary"]

# Immich config
IMMICH_SERVER_URL = os.getenv("IMMICH_SERVER_URL", "")
IMMICH_API_KEY = os.getenv("IMMICH_API_KEY", "")

# Pipeline config
BATCH_SIZE = int(os.getenv("BATCH_SIZE", "50"))
DOWNLOAD_DIR = os.getenv("DOWNLOAD_DIR", "photos")
STATE_FILE = os.getenv("STATE_FILE", "pipeline_state.json")
LOG_FILE = os.getenv("LOG_FILE", "pipeline.log")
