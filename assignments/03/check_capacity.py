"""Calculate HTTP, telemetry and combined SCADA capacity for practice 03."""

import sys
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
     (12, 240, 136.40, 740, 9.12, 6, 4, "S1", 1.74, 1.98)),
    ("Массовые тревоги", (40, 20, 10, 30), 200,
     (25, 400, 132.00, 2840, 41.92, 11, 6, "S2", 3.29, 3.17)),
    ("Уточнённый", (55, 20, 10, 15), 160,
     (17.2, 320, 134.64, 1580, 22.24, 8, 5, "S2", 2.57, 2.75)),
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
    reads = per_second((1, 0, 1, 2)) * 0.2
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



# Site model. Each machine sends one row of eight readings every second.
SCREENS = 100
MACHINES = SCREENS * 12
CHANNELS = MACHINES * 8
PACKET_BYTES = 8 * 32
SHIFT_SECONDS = 12 * 3600


def site_load(rates):
    """Assume one close, acknowledgment and successful delivery per new episode."""
    cards, _, journals, q = rates
    sql_reads = cards + journals + 3 * q
    # PostgreSQL: state changes, alarm open/close, ack + event, delivery result.
    sql_writes = MACHINES / 60 + 5 * q
    reads, writes = sql_reads * 0.2, sql_writes * 2
    ops = reads + writes
    mb_s = (8 * reads + 16 * writes) / 1000
    nodes = ceil(max(ops / 3500, mb_s / 56))
    return sql_reads, sql_writes, ops, mb_s, nodes


def archive_load(rates, catchup=0):
    """TSDB read requests, returned values and incoming points per second."""
    cards, charts, _, _ = rates
    points_per_chart = 2 * 900 // 5
    return cards + charts, cards * 8 + charts * points_per_chart, (MACHINES + catchup) * 8


def site_report():
    print("Показаний/с:", CHANNELS, "Пакетов за смену:", MACHINES * SHIFT_SECONDS)
    daily = MACHINES * PACKET_BYTES * 86400 / 1e9
    print("Бессрочный архив, ГБ/сутки на одну копию:", daily)
    print("Лет (по 365 суток) | ТБ до сжатия | ТБ с репликой")
    for years in (1, 5, 10):
        tb = daily * 365 * years / 1000
        print(years, round(tb, 2), round(2 * tb, 2), sep=" | ")
    backlog = MACHINES * 60
    extra = backlog / 120
    print("Буфер одной очереди, МБ:", backlog * PACKET_BYTES / 1e6)
    ingress = MACHINES * PACKET_BYTES * 8.8 / 1e6
    print("Вход и две очереди, Мбит/с:", round(ingress, 2), round(2 * ingress, 2))
    print("За 15 минут, пакетов / значений:", MACHINES * 900, CHANNELS * 900)
    shift = (MACHINES / 10, SCREENS / 5, SCREENS / 10, MACHINES * 3 / SHIFT_SECONDS)
    print("HTTP за смену по операциям:", [round(rate * SHIFT_SECONDS) for rate in shift])
    print("PostgreSQL | SQL чт./с | SQL зап./с | IOPS | МБ/с | основные узлы S2")

    def report(name, rates):
        result = site_load(rates)
        print(name, *(round(x, 2) for x in result), sep=" | ")
        print("TSDB: запросов чтения, значений на выходе и точек записи в секунду:", *archive_load(rates))

    report("Смена", shift)
    peaks = [[2000 * share / 100 for share in shares] for _, shares, _, _ in PROFILES]
    for (name, _, _, _), rates in zip(PROFILES, peaks):
        report(name, rates)
        q = rates[-1]
        # Rotate disjoint groups. The previous group returns to normal on each tick.
        period, remainder = divmod(CHANNELS, q)
        if remainder or period < 2:
            raise ValueError("Для заданного потока нужны равные группы и пауза между превышениями")
        print("Период, с:", int(period), "Эпизодов за 15 мин:", int(q * 900))
    burst = max(peaks, key=lambda rates: site_load(rates)[2])
    _, _, ops, mb_s, nodes = site_load(burst)
    print("PostgreSQL на основной узел, IOPS / МБ/с:", round(ops / nodes, 2), round(mb_s / nodes, 2))
    print("Запас PostgreSQL, IOPS / МБ/с:", nodes * 3500 - ops, round(nodes * 56 - mb_s, 2))
    print("TSDB при разборе очереди, точек/с:", archive_load(burst, extra)[2])
    q = burst[-1]
    packets = MACHINES + extra
    cpu = (packets + q * 0.5) / 1000
    ram = 2 + packets * 4 / 1e6 + q * 0.2 / 1000
    net = (packets * 4 + q * 2) * 0.0088
    workers = 1 + ceil(max(cpu / 2.6, (ram - 2) / (3 - 2), net / 110))
    api = max(capacity(shares, ms)[6] for _, shares, ms, _ in PROFILES)
    print("Фоновые задачи, vCPU / ГБ / Мбит/с:", cpu, ram, net)
    print("ВМ Б / ВМ A / диски S2:", api, workers, 2 * nodes)
    print("Частичная стоимость без TSDB, у. е./ч:", round(api * 0.42 + workers * 0.24 + 2 * nodes * 0.65, 2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--site"]:
        site_report()
        sys.exit(0)
    if SIZES != (1237, 27361, 7261, 109):
        raise SystemExit(f"Изменились размеры ответов в байтах: {SIZES}")
    print("Карточка, график, журнал, квитирование (байт):", SIZES)
    print("API | vCPU | L | Мбит/с | IOPS PostgreSQL | МБ/с | N(A) | N(Б) | диск | цена A | цена Б")
    for name, shares, mean_ms, expected in PROFILES:
        actual = capacity(shares, mean_ms)
        print(name, *actual, sep=" | ")
        if actual != expected:
            raise SystemExit(f"{name}: расхождение с расчётами отчёта {expected}")
    site_report()
