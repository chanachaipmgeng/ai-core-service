"""Keep the most recently used detection models loaded, up to a fixed count.

A cascade alternates models on every frame (a person model, then a PPE model).
With one slot each switch reads the weights again, so the engines share this
least-recently-used cache instead.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from typing import Any, Callable

logger = logging.getLogger(__name__)


class LoadedModelCache:
    def __init__(self, max_models: int, *, on_evict: Callable[[], None] | None = None) -> None:
        self._max = max(1, int(max_models))
        self._on_evict = on_evict
        self._models: OrderedDict[str, Any] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._models)

    def keys(self) -> list[str]:
        """Loaded model keys, least recently used first."""
        with self._lock:
            return list(self._models)

    def get(
        self,
        key: str,
        *,
        prepare: Callable[[], Any],
        place: Callable[[Any], Any],
    ) -> Any:
        """Return the loaded model for ``key``, loading it when absent.

        ``prepare`` does the part that fails for a bad model id and uses no GPU
        memory. Only after it succeeds is the oldest model evicted, so an unknown
        id cannot push out a working one. ``place`` then puts the model on the
        device, with room already made for it.

        The lock covers the load, so two workers never load the same weights twice.
        A model evicted while another worker is predicting with it stays alive
        until that call returns.
        """
        with self._lock:
            if key in self._models:
                self._models.move_to_end(key)
                return self._models[key]
            prepared = prepare()
            evicted = False
            while len(self._models) >= self._max:
                old, _ = self._models.popitem(last=False)
                evicted = True
                logger.info("Evicted vision model %s (max loaded %d)", old, self._max)
            if evicted and self._on_evict is not None:
                self._on_evict()
            model = place(prepared)
            self._models[key] = model
            return model
