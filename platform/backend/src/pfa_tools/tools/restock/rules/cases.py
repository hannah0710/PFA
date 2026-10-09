"""Case arithmetic shared by the playbook rules.

Transfers and locks move in whole cases, and the two directions mean different
things: a *gap* rounds up so an action closes it, while a *supply* rounds down so
an action never exceeds what's there or breaks a case.
"""

import math
from typing import Optional


def round_up_to_cases(quantity: float, case_pack: float) -> tuple[Optional[int], float]:
    """Round a requirement up, so acting on it closes the gap."""
    if not case_pack or case_pack <= 0:
        return None, round(quantity, 2)
    cases = math.ceil(quantity / case_pack)
    return cases, float(cases * case_pack)


def round_down_to_cases(quantity: float, case_pack: float) -> tuple[Optional[int], float]:
    """Round an available pool down, so acting on it never exceeds the pool."""
    if not case_pack or case_pack <= 0:
        return None, round(quantity, 2)
    cases = math.floor(quantity / case_pack)
    return cases, float(cases * case_pack)
