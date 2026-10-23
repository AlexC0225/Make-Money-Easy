from hashlib import scrypt
from hmac import compare_digest
from secrets import token_hex


def hash_password(password: str) -> str:
    salt = token_hex(16)
    digest = scrypt(password.encode('utf-8'), salt=bytes.fromhex(salt), n=2**17, r=8, p=1,
                    maxmem=256 * 1024 * 1024, dklen=32)
    return f'scrypt_v1${salt}${digest.hex()}'


def verify_password(password: str, hashed_password: str) -> bool:
    try:
        scheme, salt, digest = hashed_password.split('$')
        if scheme != 'scrypt_v1':
            return False
        actual = scrypt(password.encode('utf-8'), salt=bytes.fromhex(salt), n=2**17, r=8, p=1,
                        maxmem=256 * 1024 * 1024, dklen=32)
        return compare_digest(actual.hex(), digest)
    except (ValueError, TypeError):
        return False
