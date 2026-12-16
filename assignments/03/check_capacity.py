"""Recalculate the four HTTP classes in the order used by practice 03."""

from datetime import datetime, timedelta
from json import dumps
from math import ceil


def response_sizes():
    """UTF-8 bytes in compact, uncompressed SCADA fixtures, in FR-01/02/06/03 order."""
    def timestamp(seconds):
        return (datetime(2026, 1, 1, 10) + timedelta(seconds=seconds)).isoformat() + 'Z'

    card = dict(machine='M-01', state='running', observedAt=timestamp(900),
                readings=[dict(tag=f'T-{i:02}', value=74.25, unit='°C', quality='good',
                               observedAt=timestamp(900), name=f'Температура контура {i}')
                          for i in range(1, 9)])
    trend = [dict(tag=f'T-{i:02}', time=timestamp(t), value=74.25, quality='good')
             for i in (1, 2) for t in range(0, 900, 5)]
    alarms = [dict(id=f'A-{i:04}', machine='M-01', tag='T-01', startedAt=timestamp(40*i),
                   endedAt=timestamp(40*i+30), severity='high', threshold=80, value=83.25,
                   unit='°C', message='Превышение температуры в контуре охлаждения',
                   acknowledgedBy='dispatcher-01', acknowledgedAt=timestamp(40*i+15),
                   delivery='pending') for i in range(20)]
    ack = {key: alarms[0][key] for key in ('id', 'acknowledgedBy', 'acknowledgedAt', 'delivery')}
    return tuple(len(dumps(body, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
                 for body in (card, trend, alarms, ack))


SIZES = response_sizes()
RESPONSE_KB = tuple(ceil(size / 1000) for size in SIZES)

# Name, shares (%), mean response time (ms), published results.
# Results: CPU, concurrency, Mbps, IOPS, MB/s, N_A, N_B, disk, costs A and B.
PROFILES = (
    ("Обычный", (65, 20, 10, 5), 120,
     (12, 240, 136.40, 900, 10.40, 6, 4, "S1", 1.74, 1.98)),
    ("Массовые тревоги", (40, 20, 10, 30), 200,
     (25, 400, 132.00, 3000, 43.20, 11, 6, "S2", 3.29, 3.17)),
    ("Уточнённый", (55, 20, 10, 15), 160,
     (17.2, 320, 134.64, 1740, 23.52, 8, 5, "S2", 2.57, 2.75)),
)


def capacity(shares, mean_ms):
    if len(shares) != 4 or min(shares) < 0 or sum(shares) != 100:
        raise ValueError("Expected four shares totalling 100%")
    rates = [2000 * share / 100 for share in shares]

    def per_second(coefficients):
        return sum(rate * cost for rate, cost in zip(rates, coefficients))

    cpu = per_second((4, 7, 5, 30)) / 1000
    concurrency = sum(rates) * mean_ms / 1000
    mbps = per_second(RESPONSE_KB) * 1.10 * 8 / 1000
    reads = per_second((1, 2, 1, 2)) * 0.2
    writes = per_second((0, 0, 0, 2)) * 2
    iops = reads + writes
    throughput = (8 * reads + 16 * writes) / 1000

    def replicas(cores, ram_gb, egress):
        # All constraints apply to the survivors. Add one spare only once.
        return 1 + max(
            ceil(cpu / (0.65 * cores)),
            ceil(concurrency * 0.01 / (0.75 * ram_gb - 2)),
            ceil(mbps / egress),
        )

    a = replicas(4, 4, 110)
    b = replicas(8, 8, 220)
    for disk, ops, bandwidth, price in (("S1", 2000, 30, 0.30), ("S2", 5000, 80, 0.65)):
        if iops <= ops * 0.70 and throughput <= bandwidth * 0.70:
            return (cpu, concurrency, round(mbps, 2), iops, throughput, a, b, disk,
                    round(a * 0.24 + price, 2), round(b * 0.42 + price, 2))
    raise ValueError("Neither disk satisfies both limits")


if __name__ == "__main__":
    if SIZES != (1237, 27361, 7261, 109):
        raise SystemExit(f"Изменились размеры ответов в байтах: {SIZES}")
    print("Карточка, график, журнал, квитирование (байт):", SIZES)
    print("Профиль | vCPU | L | Мбит/с | IOPS | МБ/с | N(A) | N(Б) | диск | цена A | цена Б")
    for name, shares, mean_ms, expected in PROFILES:
        actual = capacity(shares, mean_ms)
        print(name, *actual, sep=" | ")
        if actual != expected:
            raise SystemExit(f"{name}: расхождение с расчётами отчёта {expected}")
