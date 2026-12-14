"""Finite-buffer reference simulation of two synchronized factory endpoints.

One FIFO entry represents a raw pair, with one ion in each endpoint's Z2.
A full Z2 stalls the completed herald in Z1. Z3 consumes two entries on a
325 us clock. Z4 can run concurrently and publishes its result 300 us after
Z3 finishes. A bounded output store reserves a slot before Z3 starts.
"""
from __future__ import annotations

import math
import random
from collections import deque

from .factory import CYCLE_NS, branches, raw_cycles


def pipeline(seconds: float, seed: int, *, raw_capacity: int = 4,
             output_capacity: int = 4, consume_every_us: float | None = 0) -> dict:
    """A zero consumer period means immediate demand, None means no demand."""
    if (not math.isfinite(seconds) or seconds <= 0 or type(raw_capacity) is not int
            or raw_capacity < 2 or type(output_capacity) is not int or output_capacity < 1):
        raise ValueError("positive horizon, at least two raw slots and one output slot required")
    if consume_every_us is not None and (not math.isfinite(consume_every_us) or consume_every_us < 0):
        raise ValueError("invalid consumer period")
    rng = random.Random(seed)
    end = seconds * 1e6
    tick = 325.0
    next_consumer = consume_every_us or math.inf

    def raw_interval():
        return raw_cycles(rng) * CYCLE_NS / 1000 + 50  # Table III buffer exchange

    next_raw = raw_interval()
    raw = output = admitted = delivered = consumed = skipped = backpressure = 0
    pending = deque()
    accept = dict(branches((1, 1))[0])[(1, 1)]
    while True:
        finish = pending[0][0] if pending else math.inf
        now = min(next_consumer, finish, tick, next_raw)
        if now > end:
            break
        # At equal timestamps, publish and drain before admitting new work.
        if finish == now:
            _, success = pending.popleft()
            if success:
                delivered += 1
                output += 1
                if consume_every_us == 0:
                    output -= 1
                    consumed += 1
        if next_consumer == now:
            if output:
                output -= 1
                consumed += 1
            next_consumer += consume_every_us
        if next_raw == now:
            if raw < raw_capacity:
                raw += 1
                next_raw = now + raw_interval()
            else:
                next_raw = math.inf  # one completed herald is held at Z1
        if tick == now:
            tick += 325
            if output + len(pending) >= output_capacity:
                backpressure += 1
            elif raw < 2:
                skipped += 1
            else:
                raw -= 2
                admitted += 1
                pending.append((now + 325 + 300, rng.random() < accept))
                if next_raw == math.inf:
                    raw += 1
                    next_raw = now + raw_interval()
    ticks = admitted + skipped + backpressure
    return {"model": "finite-buffer-reference", "seed": seed, "seconds": seconds,
            "raw_capacity": raw_capacity, "output_capacity": output_capacity,
            "consume_every_us": consume_every_us, "ticks": ticks, "distillations": admitted,
            "starved_ticks": skipped, "output_blocked_ticks": backpressure,
            "starved_fraction": skipped / ticks if ticks else None,
            "delivered": delivered, "consumed": consumed, "output_stock": output,
            "raw_stock": raw, "held_at_emitter": next_raw == math.inf, "in_flight": len(pending),
            "delivered_pairs_per_second": delivered / seconds}
