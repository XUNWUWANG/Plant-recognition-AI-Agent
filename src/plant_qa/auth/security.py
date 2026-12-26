"""密码哈希:PBKDF2-HMAC-SHA256 + 随机 salt(不存明文、不可逆)。"""

import hashlib
import hmac
import secrets

ITERATIONS = 120_000
ALGO = "pbkdf2_sha256"


def hash_password(password, salt=None, iterations=ITERATIONS):
    if password is None:
        password = ""
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                             salt.encode("utf-8"), iterations)
    return f"{ALGO}${iterations}${salt}${dk.hex()}"


def verify_password(password, stored):
    try:
        algo, iters, salt, hexhash = (stored or "").split("$")
    except ValueError:
        return False
    if algo != ALGO:
        return False
    try:
        dk = hashlib.pbkdf2_hmac("sha256", (password or "").encode("utf-8"),
                                 salt.encode("utf-8"), int(iters))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(dk.hex(), hexhash)


def generate_password(length=12):
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))
