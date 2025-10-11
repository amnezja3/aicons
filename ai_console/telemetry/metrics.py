# -*- coding: utf-8 -*-
"""
telemetry.metrics — ultralekka biblioteka metryk w stylu Prometheus (bez zależności)

Cel:
- Proste liczniki/liczniki z etykietami (Counter), wskaźniki (Gauge) i histogram (Histogram).
- Wątko-bezpieczne inkrementacje.
- Render w formacie tekstowym Prometheus (exposition format 0.0.4).

Użycie:
    from .telemetry.metrics import metrics

    # liczniki
    req_total = metrics.counter("aicons_requests_total", "Liczba żądań")
    req_total.inc()

    # gauge
    backlog = metrics.gauge("aicons_bus_backlog", "Liczba oczekujących zdarzeń")
    backlog.set(42)

    # histogram
    lat = metrics.histogram("aicons_plan_latency_ms", "Latencja planu [ms]", buckets=[50, 100, 250, 500, 1000])
    lat.observe(120)

    # render do Prometheus text
    text = metrics.render()

Uwaga:
- Etykiety są opcjonalne; można deklarować je w momencie „pobrania” child:
    req_ok = req_total.labels(status="ok"); req_ok.inc()
- Nazwy metryk i etykiet powinny spełniać zalecenia Prometheus (ascii [a-zA-Z_:][a-zA-Z0-9_:]*).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Tuple


# --- Walidacje nazw ---------------------------------------------------------

def _is_valid_name(name: str) -> bool:
    if not name:
        return False
    # dopuszczamy znaki prom-owe + kropki (często spotykane)
    return name[0].isalpha() or name[0] in "_:"
    

def _labels_key(labels: Mapping[str, str]) -> Tuple[Tuple[str, str], ...]:
    return tuple(sorted((str(k), str(v)) for k, v in labels.items()))


# --- Bazowa metryka ---------------------------------------------------------

@dataclass
class _MetricChild:
    value: float = 0.0
    buckets: Optional[List[float]] = None
    bucket_counts: Optional[List[int]] = None  # dla Histogram: kumulatywne liczniki per bucket
    sum: float = 0.0
    count: int = 0

    def inc(self, amount: float = 1.0) -> None:
        self.value += amount

    def set(self, value: float) -> None:
        self.value = float(value)

    def observe(self, x: float) -> None:
        if self.buckets is None or self.bucket_counts is None:
            return
        self.sum += x
        self.count += 1
        # znajdź pierwszy kubeł >= x
        for i, b in enumerate(self.buckets):
            if x <= b:
                self.bucket_counts[i] += 1
                break
        else:
            # +Inf bucket
            self.bucket_counts[-1] += 1


@dataclass
class _Metric:
    name: str
    mtype: str
    help: str
    children: Dict[Tuple[Tuple[str, str], ...], _MetricChild] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    # Counter / Gauge
    def inc(self, amount: float = 1.0, **labels: str) -> None:
        with self.lock:
            child = self._child(labels)
            child.inc(amount)

    def set(self, value: float, **labels: str) -> None:
        with self.lock:
            child = self._child(labels)
            child.set(value)

    # Histogram
    def observe(self, x: float, **labels: str) -> None:
        with self.lock:
            child = self._child(labels)
            child.observe(x)

    def labels(self, **labels: str):
        return _BoundMetric(self, labels)

    def _child(self, labels: Mapping[str, str]) -> _MetricChild:
        key = _labels_key(labels)
        ch = self.children.get(key)
        if ch is None:
            ch = _MetricChild()
            # jeśli histogram — zainicjalizuj kubełki
            if self.mtype == "histogram":
                # domyślne kubełki
                buckets = getattr(self, "_buckets", [0.5, 1, 2.5, 5, 10])
                b = list(buckets) + [float("inf")]  # +Inf
                ch.buckets = b
                ch.bucket_counts = [0 for _ in b]
            self.children[key] = ch
        return ch

    def _render(self) -> str:
        # pomocnik do renderowania metryki (Prometheus text)
        lines: List[str] = []
        lines.append(f"# HELP {self.name} {self.help}")
        lines.append(f"# TYPE {self.name} {self.mtype}")

        if self.mtype in ("counter", "gauge"):
            for key, ch in self.children.items():
                labels = _format_labels(dict(key))
                lines.append(f"{self.name}{labels} {ch.value}")
            return "\n".join(lines) + "\n"

        if self.mtype == "histogram":
            for key, ch in self.children.items():
                base_labels = dict(key)
                assert ch.buckets is not None and ch.bucket_counts is not None
                cumulative = 0
                for b, cnt in zip(ch.buckets, ch.bucket_counts):
                    cumulative += cnt
                    labels = dict(base_labels)
                    labels["le"] = _format_bucket(b)
                    lines.append(f"{self.name}_bucket{_format_labels(labels)} {cumulative}")
                lines.append(f"{self.name}_count{_format_labels(base_labels)} {ch.count}")
                lines.append(f"{self.name}_sum{_format_labels(base_labels)} {ch.sum}")
            return "\n".join(lines) + "\n"

        return "\n".join(lines) + "\n"


class _BoundMetric:
    """Wygodny wrapper: wcześniej zdefiniowane etykiety, potem operacje."""

    def __init__(self, metric: _Metric, labels: Mapping[str, str]):
        self.metric = metric
        self.labels = dict(labels)

    # Counter/Gauge
    def inc(self, amount: float = 1.0) -> None:
        self.metric.inc(amount, **self.labels)

    def set(self, value: float) -> None:
        self.metric.set(value, **self.labels)

    # Histogram
    def observe(self, x: float) -> None:
        self.metric.observe(x, **self.labels)


# --- Pomocnicze formatowanie ------------------------------------------------

def _format_labels(labels: Mapping[str, str]) -> str:
    if not labels:
        return ""
    parts = []
    for k, v in labels.items():
        parts.append(f'{k}="{str(v).replace("\\\\", "\\\\\\\\").replace("\\n", "\\\\n")}"')
    return "{" + ",".join(parts) + "}"


def _format_bucket(b: float):
    if b == float("inf"):
        return "+Inf"
    # unikaj niepotrzebnych .0 przy liczbach całkowitych
    return str(int(b)) if int(b) == b else str(b)


# --- Rejestr (singleton) ----------------------------------------------------

class _Registry:
    def __init__(self) -> None:
        self._metrics: Dict[str, _Metric] = {}
        self._lock = threading.Lock()
        # predefiniowane, przydatne metryki bazowe
        self.start_time = time.time()

    def counter(self, name: str, help: str) -> _Metric:
        return self._get_or_create(name, "counter", help)

    def gauge(self, name: str, help: str) -> _Metric:
        return self._get_or_create(name, "gauge", help)

    def histogram(self, name: str, help: str, *, buckets: Optional[List[float]] = None) -> _Metric:
        m = self._get_or_create(name, "histogram", help)
        if buckets is not None:
            setattr(m, "_buckets", list(buckets))
        return m

    def _get_or_create(self, name: str, mtype: str, help: str) -> _Metric:
        if not _is_valid_name(name):
            raise ValueError(f"Nieprawidłowa nazwa metryki: {name!r}")
        with self._lock:
            m = self._metrics.get(name)
            if m is None:
                m = _Metric(name=name, mtype=mtype, help=help)
                self._metrics[name] = m
            else:
                if m.mtype != mtype:
                    raise ValueError(f"Metryka {name!r} już istnieje jako {m.mtype}, nie można utworzyć {mtype}")
        return m

    def render(self) -> str:
        """Zrzuć wszystkie metryki w formacie tekstowym Prometheus."""
        lines: List[str] = []
        with self._lock:
            for name in sorted(self._metrics.keys()):
                lines.append(self._metrics[name]._render().rstrip("\n"))
        # dodaj metrykę uptime jeśli ktoś nie dodał swojej
        uptime = time.time() - self.start_time
        lines.append("# HELP aicons_metrics_uptime_seconds Uptime procesu metrkowego")
        lines.append("# TYPE aicons_metrics_uptime_seconds gauge")
        lines.append(f"aicons_metrics_uptime_seconds {int(uptime)}")
        return "\n".join(lines) + "\n"


# Publiczny singleton
metrics = _Registry()

__all__ = ["metrics"]
