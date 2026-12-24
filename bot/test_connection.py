import os
import time
import json
import sys

def load_env(env_path):
    """Парсит .env файл стандартными средствами Python (без python-dotenv)."""
    from core.env_utils import read_env_file
    if not os.path.exists(env_path):
        print(f"[WARNING] Файл конфигурации не найден по пути: {env_path}")
        return {}
    try:
        return read_env_file(env_path)
    except Exception as e:
        print(f"[WARNING] Ошибка при чтении .env: {e}")
        return {}

def run_test():
    # Находим путь к .env файлу внутри config/
    base_dir = os.path.dirname(os.path.abspath(__file__))
    env_path = os.path.join(base_dir, 'config', '.env')
    
    print("=" * 75)
    print("АВТОНОМНЫЙ ТЕСТ ПОДКЛЮЧЕНИЯ TELEGRAM BOT (БЕЗ ДЕПЕНДЕНСИЙ)")
    print("=" * 75)
    
    # Загружаем настройки
    env = load_env(env_path)
    
    token = env.get("BOT_TOKEN")
    api_server = env.get("TELEGRAM_API_SERVER")
    proxy_url = env.get("PROXY_URL")
    
    if not token or token == "your_telegram_bot_token_here":
        print("[ERROR] BOT_TOKEN не задан или имеет шаблонное значение в config/.env!")
        return
        
    print(f"[+] Успешно загружен BOT_TOKEN из конфигурации.")
    
    # 1. Тестируем подключение через Cloudflare Worker (если задан)
    if api_server:
        api_server = api_server.rstrip('/')
        print(f"[*] Обнаружен реверс-прокси: {api_server}")
        target_url = f"{api_server}/bot{token}/getMe"
        
        print(f"[*] Выполняем тестовый запрос через Cloudflare Worker...")
        start_time = time.monotonic()
        try:
            if not target_url.startswith(('https://', 'http://')):
                raise ValueError(f'Invalid test URL scheme: {target_url}')
            import requests
            resp = requests.get(target_url, headers={'User-Agent': 'Python-Telegram-CF-Test'}, timeout=8)
            latency = (time.monotonic() - start_time) * 1000
            status = resp.status_code
            response_data = resp.text

            print("-" * 75)
            print(f"          Время ответа (пинг): {latency:.1f} мс")
            print(f"          HTTP Статус: {status}")

            try:
                data = json.loads(response_data)
            except Exception:
                data = {}

            if status == 200 and isinstance(data, dict) and data.get("ok"):
                print(f"[SUCCESS] Подключение через Cloudflare Worker УСПЕШНО выполнено!")
                bot_info = data.get("result", {})
                print(f"          Подключенный бот: @{bot_info.get('username')} (ID: {bot_info.get('id')})")
                print("\n[ВЫВОД]: Все системы работают отлично! Бот готов к работе на сервере.")
                return
            else:
                print(f"[-] [ОШИБКА API / HTTP] Код: {status}")
                print(f"          Ответ: {response_data[:200]}")

        except requests.HTTPError as e:
            latency = (time.monotonic() - start_time) * 1000
            code = getattr(getattr(e, "response", None), "status_code", "unknown")
            print(f"[-] [ОШИБКА АВТОРИЗАЦИИ] Код: {code}")
        except Exception as e:
            latency = (time.monotonic() - start_time) * 1000
            print(f"[-] [СБОЙ КАНАЛА] Не удалось связаться с Cloudflare Worker ({latency:.1f} мс).")
            print(f"    Детали: {e}")
            print("\n    Проверьте правильность ссылки TELEGRAM_API_SERVER в файле .env.")
            
    # 2. Если воркер не задан, но задан прокси / VPN URI — проверяем напрямую через sentinel_core
    elif proxy_url:
        print("[!] TELEGRAM_API_SERVER не задан в .env.")
        print(f"[*] Проверка доступности api.telegram.org через прокси ({proxy_url.split('@')[-1]})...")
        from core import sentinel_core_bridge
        probe = sentinel_core_bridge.rotator_probe_proxy(
            proxy_url,
            target_host="api.telegram.org",
            target_port=443,
            timeout_ms=5000,
        )
        if isinstance(probe, dict) and probe.get("success"):
            latency = float(probe.get("latencyMs", 0.0))
            print(f"[SUCCESS] Канал через прокси доступен ({latency:.1f} мс)!")
        else:
            err = probe.get("error") if isinstance(probe, dict) else "unknown error"
            print(f"[-] [СБОЙ ПРОКСИ] Не удалось связаться с api.telegram.org через прокси: {err}")

    # 3. Если ничего не настроено
    else:
        print("[!] В файле config/.env не настроен ни прокси, ни Cloudflare Worker.")
        print("    Проверяем прямое подключение к официальному серверу Telegram...")
        from core import sentinel_core_bridge
        ping = sentinel_core_bridge.ping_host("api.telegram.org", port=443, timeout_ms=4000)
        if not (isinstance(ping, dict) and ping.get("success")):
            print(f"[-] [БЛОКИРОВКА] TCP api.telegram.org:443 недоступен ({ping.get('error', 'timeout')}).")

        target_url = f"https://api.telegram.org/bot{token}/getMe"
        start_time = time.monotonic()
        try:
            if not target_url.startswith(('https://', 'http://')):
                raise ValueError(f'Invalid test URL scheme: {target_url}')
            import requests
            resp = requests.get(target_url, headers={'User-Agent': 'Python-Telegram-CF-Test'}, timeout=5)
            latency = (time.monotonic() - start_time) * 1000
            if resp.status_code == 200 and resp.json().get("ok"):
                print(f"[SUCCESS] Прямое подключение к Telegram успешно ({latency:.1f} мс)!")
            else:
                print(f"[-] [ОШИБКА] Telegram API вернул статус HTTP {resp.status_code} ({latency:.1f} мс): {resp.text[:200]}")
        except Exception as e:
            latency = (time.monotonic() - start_time) * 1000
            print(f"[-] [БЛОКИРОВКА] Прямой доступ к api.telegram.org закрыт ({latency:.1f} мс).")
            print(f"    Детали: {e}")

if __name__ == "__main__":
    try:
        run_test()
    except KeyboardInterrupt:
        print("\n[INFO] Тест прерван.")
