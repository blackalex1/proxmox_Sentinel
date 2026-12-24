import os
import logging
import re
import importlib
from logging.handlers import RotatingFileHandler

class SafeLogRecord(logging.LogRecord):
    """Безопасный LogRecord: не падает на %-форматировании, если переданы ключи логов с аргументами без LocalizedFormatter."""

    def getMessage(self) -> str:
        msg = str(self.msg)
        if not self.args:
            return msg
        try:
            return msg % self.args
        except (TypeError, ValueError):
            args_tuple = self.args if isinstance(self.args, tuple) else (self.args,)
            return f"{msg} ({', '.join(str(a) for a in args_tuple)})"


def install_safe_log_record_factory() -> None:
    """Устанавливает SafeLogRecord как фабрику записей logging по умолчанию."""
    logging.setLogRecordFactory(SafeLogRecord)


class LocalizedFormatter(logging.Formatter):
    """Кастомный форматировщик, который локализует логи перед выводом."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.exact_map = {}
        self.combined_pattern = None
        try:
            from core.config import settings
            lang = getattr(settings, "bot_language", "ru").lower().strip()
            if lang not in ("ru", "en"):
                lang = "ru"
            try:
                if lang == "en":
                    from core.messages.locales.en import logs as module
                else:
                    from core.messages.locales.ru import logs as module
                translation_dict = getattr(module, "translation", {})
                self.exact_map = translation_dict
                if translation_dict:
                    sorted_keys = sorted(translation_dict.keys(), key=len, reverse=True)
                    self.combined_pattern = re.compile(
                        r'\b(' + '|'.join(re.escape(k) for k in sorted_keys) + r')\b'
                    )
            except ModuleNotFoundError:
                pass
        except Exception:
            # Предотвращает падения при раннем импорте во время сборки/тестирования
            pass

    def format(self, record: logging.LogRecord) -> str:
        if not getattr(record, "localized", False):
            if isinstance(record.msg, str):
                if record.msg in self.exact_map:
                    record.msg = self.exact_map[record.msg]
                elif self.combined_pattern is not None:
                    record.msg = self.combined_pattern.sub(
                        lambda m: self.exact_map[m.group(1)], record.msg
                    )
            record.localized = True
        
        # Сбрасываем предварительно отформатированное сообщение, если оно есть,
        # чтобы super().format(record) пересобрал его с новым record.msg.
        if hasattr(record, "message"):
            delattr(record, "message")
            
        try:
            return super().format(record)
        except Exception:
            try:
                if record.args:
                    args_str = ", ".join(str(a) for a in (record.args if isinstance(record.args, (tuple, list)) else [record.args]))
                    record.message = f"{record.msg} ({args_str})"
                else:
                    record.message = str(record.msg)
                return super().format(record)
            except Exception:
                return str(record.msg)


def setup_logging():
    """Настраивает асинхронно-совместимое логирование с записью в консоль, общий лог и отдельный лог варнингов."""
    install_safe_log_record_factory()
    current_dir = os.path.dirname(os.path.abspath(__file__))
    log_dir = os.path.abspath(os.path.join(current_dir, '../config'))
    os.makedirs(log_dir, exist_ok=True)
    
    log_file = os.path.join(log_dir, 'bot.log')
    warnings_file = os.path.join(log_dir, 'warnings.log')

    log_formatter = LocalizedFormatter(
        '%(asctime)s [%(levelname)s] %(name)s: %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    # Определяем уровень логирования из настроек или DEBUG по умолчанию
    target_level = logging.DEBUG
    try:
        from core.config import settings
        level_str = getattr(settings, "log_level", "DEBUG")
        if isinstance(level_str, str):
            target_level = getattr(logging, level_str.upper(), logging.DEBUG)
    except Exception:
        target_level = logging.DEBUG

    # 1. Общий ротируемый файловый хэндлер (макс 10 МБ на файл, храним до 5 бэкапов)
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=10 * 1024 * 1024,  # 10 MB
        backupCount=5,
        encoding='utf-8'
    )
    file_handler.setFormatter(log_formatter)
    file_handler.setLevel(target_level)

    # 2. Выделенный ротируемый файловый хэндлер для ВАРНИНГОВ и АЛЕРТОВ (макс 50 МБ на файл)
    # Записывает логи уровней WARNING, ERROR и CRITICAL
    warnings_handler = RotatingFileHandler(
        warnings_file,
        maxBytes=50 * 1024 * 1024,  # 50 MB
        backupCount=1,  # Храним 1 бэкап при переполнении (старые строки удаляются)
        encoding='utf-8'
    )
    warnings_handler.setFormatter(log_formatter)
    warnings_handler.setLevel(logging.WARNING)

    # 3. Консольный хэндлер
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(log_formatter)
    console_handler.setLevel(target_level)

    # Настраиваем корневой логгер
    root_logger = logging.getLogger()
    root_logger.setLevel(target_level)
    
    # Очищаем старые хэндлеры, чтобы избежать дублирования записей при перезапуске
    root_logger.handlers = []
    
    root_logger.addHandler(file_handler)
    root_logger.addHandler(warnings_handler)
    root_logger.addHandler(console_handler)

    # Настраиваем уровень логирования для сторонних библиотек (asyncssh, asyncio),
    # чтобы не забивать логи отладочными сообщениями каналов и ложными warning-ами sigchld.
    logging.getLogger('asyncssh').setLevel(logging.WARNING)
    logging.getLogger('asyncio').setLevel(logging.ERROR)

    logging.info("logging_general_logging_initialized_5x10mb", log_file)
    logging.info("logging_dedicated_warning_log_initialized_max", warnings_file)

