import logging
import os
import socket
import ssl
from typing import Tuple
from core import sentinel_core_bridge
from core.config import settings, base_dir


DEFAULT_CERTS_DIR = os.path.join(base_dir, "config", "certs")
DEFAULT_CERT_PATH = os.path.join(DEFAULT_CERTS_DIR, "deck_api_cert.pem")
DEFAULT_KEY_PATH = os.path.join(DEFAULT_CERTS_DIR, "deck_api_key.pem")


def get_local_ip() -> str:
    """Определяет локальный IP-адрес машины в домашней сети"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def ensure_self_signed_cert(
    cert_path: str = "",
    key_path: str = ""
) -> Tuple[str, str]:
    """
    Проверяет наличие SSL-сертификата и приватного ключа и выпускает
    самоподписанный X.509 сертификат напрямую через Go-ядро sentinel_core.
    """
    if cert_path and key_path and os.path.exists(cert_path) and os.path.exists(key_path):
        return cert_path, key_path

    target_cert = cert_path or DEFAULT_CERT_PATH
    target_key = key_path or DEFAULT_KEY_PATH

    if os.path.exists(target_cert) and os.path.exists(target_key):
        return target_cert, target_key

    os.makedirs(os.path.dirname(os.path.abspath(target_cert)), exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(target_key)), exist_ok=True)

    res = sentinel_core_bridge.ensure_self_signed_cert(
        cert_path=target_cert,
        key_path=target_key,
        server_domain="SentinelDeckServer",
        server_ip=get_local_ip(),
        snis=[],
        valid_days=3650,
    )
    if not (isinstance(res, dict) and res.get("success") and os.path.exists(target_cert) and os.path.exists(target_key)):
        err_detail = res.get("error") if isinstance(res, dict) else "sentinel_core returned empty response"
        raise RuntimeError(f"[Deck API Security] Failed to ensure TLS certificate via sentinel_core: {err_detail}")

    if os.name != 'nt':
        try:
            os.chmod(target_key, 0o600)
            os.chmod(target_cert, 0o644)
        except Exception:
            pass

    logging.info(f"✓ [Deck API Security] TLS Certificate ensured via sentinel_core: {target_cert}")
    return target_cert, target_key


def get_strict_ssl_context() -> ssl.SSLContext:
    """
    Создает строго HTTPS/WSS SSL-контекст.
    Если сертификата нет — автоматически выпускает самоподписанный.
    Откат к незашифрованному HTTP категорически запрещен.
    """
    configured_cert = getattr(settings, 'deck_api_ssl_cert', '').strip()
    configured_key = getattr(settings, 'deck_api_ssl_key', '').strip()

    cert_path, key_path = ensure_self_signed_cert(configured_cert, configured_key)

    if not os.path.exists(cert_path) or not os.path.exists(key_path):
        raise RuntimeError(
            f"[Deck API Security] Fatal: Cannot locate or generate SSL certificate: cert='{cert_path}', key='{key_path}'"
        )

    # Строгий TLS-серверный контекст (TLSv1.2 минимум, современные шифры)
    ssl_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ssl_ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)

    return ssl_ctx
