"""Планировщик поездки: какие места посетить, в каком порядке и по каким дням.

Чистая логика без Django и сети: на вход — места и матрица времени в пути,
на выход — расписание. Это задача «ориентирования» (orienteering problem):
собрать как можно больше ценности, уложившись в N дней.

Подход:
1. вставляем обязательные места туда, где они меньше всего удлиняют путь;
2. жадно добавляем остальные по отношению «ценность / добавленное время»;
3. после каждой вставки выпрямляем маршрут (2-opt + перестановки).

Точка с индексом 0 в матрицах — старт.
"""

from dataclasses import dataclass, field

DAY_MINUTES = {"relaxed": 6 * 60, "normal": 8 * 60, "intense": 10 * 60}
MIN_PARTIAL_DRIVE = 45  # меньше этого до конца дня ехать смысла нет — ночуем
SAME_CATEGORY_DECAY = 0.88  # пятая крепость подряд менее интересна, чем первое озеро


@dataclass(frozen=True)
class Candidate:
    id: int
    visit_minutes: int
    score: float = 10.0
    category: str = ""


@dataclass
class Event:
    kind: str  # "drive" | "visit"
    minutes: float
    km: float = 0.0
    node: int = 0  # куда едем / что смотрим
    arrives: bool = True  # False — ночёвка в пути, дорога продолжится завтра


@dataclass
class Day:
    events: list = field(default_factory=list)

    @property
    def drive_minutes(self):
        return sum(e.minutes for e in self.events if e.kind == "drive")

    @property
    def drive_km(self):
        return sum(e.km for e in self.events if e.kind == "drive")

    @property
    def visit_minutes(self):
        return sum(e.minutes for e in self.events if e.kind == "visit")


def build_schedule(order, visits, minutes, km, day_minutes, return_to_start=False):
    """Раскладывает порядок посещения по дням.

    order — индексы узлов (1..n), visits — минуты на посещение по индексу узла.
    """
    days = [Day()]
    left = float(day_minutes)

    def next_day():
        nonlocal left
        days.append(Day())
        left = float(day_minutes)

    def drive(origin, target):
        nonlocal left
        total = rest = minutes[origin][target]
        if total <= 0:
            return
        distance = km[origin][target]
        while rest > left + 1e-6:
            # Дорога помещается в целый день или вечером осталось мало времени —
            # лучше выехать утром. Иначе едем до вечера и ночуем в пути.
            if left < day_minutes and (rest <= day_minutes or left < MIN_PARTIAL_DRIVE):
                next_day()
                continue
            days[-1].events.append(Event("drive", left, distance * left / total, target, arrives=False))
            rest -= left
            next_day()
        days[-1].events.append(Event("drive", rest, distance * rest / total, target))
        left -= rest

    position = 0
    for node in order:
        drive(position, node)
        visit = min(float(visits[node]), float(day_minutes))
        if visit > left + 1e-6:
            next_day()
        days[-1].events.append(Event("visit", visit, node=node))
        left -= visit
        position = node
    if return_to_start and order:
        drive(position, 0)
    return days


def path_minutes(order, minutes, return_to_start):
    total, position = 0.0, 0
    for node in order:
        total += minutes[position][node]
        position = node
    if return_to_start and order:
        total += minutes[position][0]
    return total


def improve_order(order, minutes, return_to_start):
    """2-opt и перенос одиночных точек, пока это сокращает дорогу.

    Считаем только изменение длины, а не весь путь заново: на поездке в 40 мест
    это разница между миллисекундами и секундами.
    """
    best = list(order)
    size = len(best)
    while size > 1:
        # None в конце — «возвращаться не нужно», дорога туда стоит ноль.
        path = [0, *best, 0 if return_to_start else None]

        def cost(a, b):
            return 0.0 if path[b] is None else minutes[path[a]][path[b]]

        forward, backward = [0.0], [0.0]
        for k in range(1, size + 1):
            forward.append(forward[-1] + cost(k - 1, k))
            backward.append(backward[-1] + cost(k, k - 1))

        gain, change = 1e-6, None
        for i in range(1, size):
            for j in range(i + 1, size + 1):  # развернуть отрезок i..j
                before = cost(i - 1, i) + forward[j] - forward[i] + cost(j, j + 1)
                after = cost(i - 1, j) + backward[j] - backward[i] + cost(i, j + 1)
                if before - after > gain:
                    gain, change = before - after, ("reverse", i, j)
        for i in range(1, size + 1):  # переставить точку i между k и k+1
            freed = cost(i - 1, i) + cost(i, i + 1) - cost(i - 1, i + 1)
            for k in range(size + 1):
                if k in (i - 1, i):
                    continue
                saved = freed - (cost(k, i) + cost(i, k + 1) - cost(k, k + 1))
                if saved > gain:
                    gain, change = saved, ("move", i, k)
        if change is None:
            break
        kind, i, target = change
        if kind == "reverse":
            best[i - 1:target] = best[i - 1:target][::-1]
        else:
            node = best.pop(i - 1)
            best.insert(target - 1 if target > i else target, node)
    return best


def plan_order(candidates, minutes, km, days, day_minutes, return_to_start=False, must=()):
    """Выбирает и упорядочивает места.

    candidates[i] соответствует узлу i+1. must — id обязательных мест, важные раньше.
    Возвращает (order, skipped): узлы и id обязательных мест, которые не поместились.
    """
    visits = [0] + [c.visit_minutes for c in candidates]
    rank = {pk: number for number, pk in enumerate(must)}

    def fits(order):
        # Быстрый отсев: суммарно не влезает — раскладывать по дням незачем.
        total = path_minutes(order, minutes, return_to_start) + sum(min(visits[n], day_minutes) for n in order)
        if total > days * day_minutes + 1e-6:
            return False
        schedule = build_schedule(order, visits, minutes, km, day_minutes, return_to_start)
        return len(schedule) <= days

    def insertions(order, node):
        """(сколько минут дороги добавит, позиция) для каждого места в порядке."""
        path = [0, *order]
        for position, before in enumerate(path):
            added = minutes[before][node]
            if position < len(order):
                added += minutes[node][order[position]] - minutes[before][order[position]]
            elif return_to_start:
                added += minutes[node][0] - (minutes[before][0] if order else 0)
            yield added, position

    def insert(order, node, position):
        return order[:position] + [node] + order[position:]

    def place_all(nodes):
        order, skipped = [], []
        for node in nodes:
            for _, position in sorted(insertions(order, node)):
                variant = improve_order(insert(order, node, position), minutes, return_to_start)
                if fits(variant):
                    order = variant
                    break
            else:
                skipped.append(candidates[node - 1].id)
        return order, skipped

    required = [i + 1 for i, c in enumerate(candidates) if c.id in rank]
    # Дальние обязательные места задают «скелет» маршрута, поэтому идут первыми.
    order, skipped = place_all(sorted(required, key=lambda n: -minutes[0][n]))
    if skipped:  # все не поместились: тогда важнее те, что названы раньше
        order, skipped = place_all(sorted(required, key=lambda n: rank[candidates[n - 1].id]))

    remaining = [i + 1 for i, c in enumerate(candidates) if c.id not in rank]
    while remaining:
        seen = {}
        for node in order:
            category = candidates[node - 1].category
            seen[category] = seen.get(category, 0) + 1
        options = []
        for node in remaining:
            candidate = candidates[node - 1]
            value = candidate.score * SAME_CATEGORY_DECAY ** seen.get(candidate.category, 0)
            for added, position in insertions(order, node):
                # +30 минут: парковка, билеты, фото — чтобы не гнаться за мелочью рядом.
                options.append((value / (max(added, 0) + candidate.visit_minutes + 30), node, position))
        options.sort(key=lambda option: -option[0])
        for _, node, position in options:
            variant = insert(order, node, position)
            if fits(variant):
                order = improve_order(variant, minutes, return_to_start)
                if not fits(order):  # короче по дороге, но хуже ложится на дни
                    order = variant
                remaining.remove(node)
                break
        else:
            break
    return order, skipped
