from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo


def lr_day_bounds(
    tz_name: str | None, start_date: date, end_date: date
) -> tuple[datetime, datetime]:
    """Convierte [start_date, end_date) locales a UTC naive.

    Los modelos de Odoo guardan Datetime en UTC naive; los limites de dia
    en la zona del usuario se convierten aqui una sola vez.
    """
    tz = ZoneInfo(tz_name or "UTC")
    start = datetime.combine(start_date, time.min, tzinfo=tz)
    end = datetime.combine(end_date, time.min, tzinfo=tz)
    return (
        start.astimezone(UTC).replace(tzinfo=None),
        end.astimezone(UTC).replace(tzinfo=None),
    )
