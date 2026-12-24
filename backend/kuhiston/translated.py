"""Тексты на трёх языках, которые человек пишет только на своём."""


def set_translated(obj, field, value, language):
    before, russian = getattr(obj, f"{field}_{language}"), getattr(obj, f"{field}_ru")
    setattr(obj, f"{field}_{language}", value)
    # Русский — запасной вариант для всех языков. Если там копия этого же текста, обновляем и её.
    if not russian or russian == before:
        setattr(obj, f"{field}_ru", value)
