import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

# Ключі WIF, розширені приватні ключі та BIP38 ніколи не мають потрапити в журнал.
_SECRET = re.compile(
    r"\b([5KL9c][1-9A-HJ-NP-Za-km-z]{50,51}|[xyztuv]prv[1-9A-HJ-NP-Za-km-z]{80,120}|6P[1-9A-HJ-NP-Za-km-z]{56})\b"
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if rid := request_id.get():
            out["request_id"] = rid
        out.update(getattr(record, "ctx", None) or {})
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return _SECRET.sub("[приховано]", json.dumps(out, ensure_ascii=False, default=str))


def setup_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers[:] = []
        lg.propagate = name != "uvicorn.access"
    # httpx пише в журнал повні URL; адреси, які досліджують, туди не потрапляють.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def log(name: str, msg: str, level: int = logging.INFO, **ctx) -> None:
    logging.getLogger(name).log(level, msg, extra={"ctx": ctx})
