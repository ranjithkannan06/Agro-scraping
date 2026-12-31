import firebase_admin
from firebase_admin import credentials, messaging
import os
import logging

logger = logging.getLogger(__name__)

from pathlib import Path

root = Path("/app") if Path("/.dockerenv").exists() else Path(__file__).resolve().parents[3]
SERVICE_ACCOUNT_PATH = root / os.getenv("GOOGLE_CREDENTIALS_FILE", "firebase-service-account.json")


def init_firebase():
    if firebase_admin._apps:
        return
    if SERVICE_ACCOUNT_PATH.is_file():
        try:
            cred = credentials.Certificate(str(SERVICE_ACCOUNT_PATH))
            firebase_admin.initialize_app(cred)
            logger.info(f"Firebase Admin initialized successfully using key: {SERVICE_ACCOUNT_PATH}")
        except Exception as e:
            logger.error("Firebase initialization failed (%s)", type(e).__name__)
    else:
        logger.warning(f"Firebase Service Account key not found at {SERVICE_ACCOUNT_PATH}. Push notifications will not work.")

def send_push_notification(token: str, title: str, body: str):
    if not firebase_admin._apps:
        logger.warning("Cannot send notification. Firebase is not initialized.")
        return False
        
    try:
        message = messaging.Message(
            notification=messaging.Notification(
                title=title,
                body=body,
            ),
            token=token,
        )
        response = messaging.send(message)
        logger.info(f"Successfully sent message: {response}")
        return True
    except Exception as e:
        logger.error(f"Error sending push notification: {e}")
        return False
