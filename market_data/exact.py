"""
market_data/exact.py — Nombres decimaux exacts.

Un flottant garde 15 chiffres significatifs. Au-dela, deux nombres distincts
peuvent devenir le meme flottant : le texte recu fait donc foi, et une perte est
signalee ou refusee, jamais silencieuse.
"""

from __future__ import annotations

from decimal import (
    Clamped,
    Context,
    Decimal,
    DivisionByZero,
    Inexact,
    InvalidOperation,
    Overflow,
    Rounded,
    Subnormal,
    Underflow,
)
from typing import Optional, Union

# Un resultat est exact ou leve une exception : jamais arrondi en silence.
EXACT = Context(
    prec=1000,
    Emax=999_999,
    Emin=-999_999,
    traps=[
        Inexact,
        Rounded,
        InvalidOperation,
        DivisionByZero,
        Overflow,
        Underflow,
        Subnormal,
        Clamped,
    ],
)

# Domaine accepte. Hors de ces bornes un nombre est refuse avec un motif : un
# exposant demesure rendrait son ecriture decimale illimitee.
MAX_DIGITS = 60
MAX_EXPONENT = 40


class LossyFloat(float):
    """Flottant qui ne redonne pas le nombre recu."""


def parse_json_float(text: str) -> Union[float, Decimal]:
    """
    ``parse_float`` de json.loads. Jusqu'a 15 chiffres le flottant redonne
    exactement le texte ; au-dela, ou avec un exposant, garde le decimal.
    """
    if len(text) <= 16 and "e" not in text and "E" not in text:
        return float(text)
    return Decimal(text)


def exact_decimal(value: object) -> Optional[Decimal]:
    """Decimal exact d'un nombre recu ; None s'il est illisible ou hors domaine."""
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (int, float, str, Decimal)):
        return None
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite():
        return None
    if number and abs(number.adjusted()) > MAX_EXPONENT:
        return None
    _, digits, exponent = number.as_tuple()
    if len(digits) > MAX_DIGITS or abs(exponent) > MAX_DIGITS + MAX_EXPONENT:
        return None
    return number


def exact_text(value: Decimal) -> str:
    return format(value, "f")


def is_lossless(number: float, exact: Decimal) -> bool:
    """Le flottant redonne-t-il le nombre exact ?"""
    return Decimal(repr(float(number))) == exact


def to_float(exact: Decimal) -> float:
    """Flottant, marque ``LossyFloat`` s'il ne redonne pas le nombre exact."""
    number = float(exact)
    return number if is_lossless(number, exact) else LossyFloat(number)
