"""Which containers the tool looks at: the chosen warehouses' own, plus the
ones with no warehouse yet that sail to the same ports."""

from pfa_tools.tools.transit.models import Container


def in_scope(containers: list[Container], warehouses: list[str]) -> list[Container]:
    if not warehouses:
        return list(containers)
    wanted = {w.lower() for w in warehouses}
    ports = {c.destination.lower() for c in containers if c.warehouse.lower() in wanted and c.destination}
    return [
        c for c in containers
        if c.warehouse.lower() in wanted or (not c.warehouse and c.destination.lower() in ports)
    ]
