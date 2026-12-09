"""Rate limiting em memória (janela deslizante). Suficiente para 1 processo de API (padrão do BCK).
O bloqueio por conta (failed_logins/locked_until) fica no banco e vale mesmo com vários processos."""
import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import HTTPException, Request, status


class SlidingWindow:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def hit(self, key: str, limit: int, window_s: int) -> bool:
        now = time.monotonic()
        with self._lock:
            dq = self._hits[key]
            while dq and dq[0] <= now - window_s:
                dq.popleft()
            if len(dq) >= limit:
                return False
            dq.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindow()


def enforce(request: Request, bucket: str, limit: int, window_s: int) -> None:
    ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
        request.client.host if request.client else "?"
    )
    if not limiter.hit(f"{bucket}:{ip}", limit, window_s):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Muitas tentativas. Aguarde um pouco e tente novamente.",
            headers={"Retry-After": str(window_s)},
        )
