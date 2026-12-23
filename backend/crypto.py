"""
Encryption utilities for storing sensitive data
"""
from cryptography.fernet import Fernet
import os
import base64

# Get encryption key. No silent fallback: a generated-on-the-fly key dies with
# the process, so anything encrypted under it (stored Garmin passwords) becomes
# unreadable on the next boot — a silent data-loss footgun. Fail loudly instead.
ENCRYPTION_KEY = os.getenv('ENCRYPTION_KEY')

if not ENCRYPTION_KEY:
    raise RuntimeError(
        "ENCRYPTION_KEY is not set — refusing to start (silent key generation "
        "corrupts stored Garmin credentials). Generate one with: "
        "python3 -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
    )

cipher = Fernet(ENCRYPTION_KEY.encode() if isinstance(ENCRYPTION_KEY, str) else ENCRYPTION_KEY)


def encrypt_password(password: str) -> str:
    """Encrypt a password"""
    return cipher.encrypt(password.encode()).decode()


def decrypt_password(encrypted: str) -> str:
    """Decrypt a password"""
    return cipher.decrypt(encrypted.encode()).decode()
