"""
Encryption utilities for storing sensitive data
"""
from cryptography.fernet import Fernet

from server_keys import encryption_key

cipher = Fernet(encryption_key().encode())


def encrypt_password(password: str) -> str:
    """Encrypt a password"""
    return cipher.encrypt(password.encode()).decode()


def decrypt_password(encrypted: str) -> str:
    """Decrypt a password"""
    return cipher.decrypt(encrypted.encode()).decode()
