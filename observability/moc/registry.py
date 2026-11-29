"""Identity of a profile, independently of execution and scientific admission."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType

from .contracts import Refusal, choice, digest, fields, fingerprint, token

SYNTHETIC = "SYNTHETIC"
PILOT = "kraken:spot:BTC/USDT"
FIXTURE_INSTRUMENTS = (PILOT, "kraken:spot:ETH/USDT")
PROFILES = MappingProxyType({
    "A01": ("Price & Structure Observer", "structure", "Structure"),
    "A02": ("Order Flow Observer", "flow", "Flux"),
    "A03": ("Liquidity Observer", "liquidity", "Liquidité"),
    "A04": ("Activity Observer", "activity", "Activité"),
    "A05": ("Volatility Observer", "volatility", "Volatilité"),
    "A06": ("Data Quality Observer", "quality", "Qualité"),
})


def partition_name(value: str) -> str:
    token(value)
    if not value.startswith("syn-") or not value[4:].isalnum() or len(value) > 40:
        raise Refusal("INPUT_REFUSED", "SYNTHETIC_PARTITION_REQUIRED")
    return value


@dataclass(frozen=True)
class Scope:
    partition: str
    instrument_id: str
    agent_id: str

    def __post_init__(self):
        partition_name(self.partition)
        choice(self.instrument_id, FIXTURE_INSTRUMENTS)
        choice(self.agent_id, PROFILES)

    def as_dict(self) -> dict:
        return {"partition": self.partition, "instrument_id": self.instrument_id,
                "agent_id": self.agent_id, "evidence_kind": SYNTHETIC}

    @classmethod
    def from_dict(cls, obj: dict) -> Scope:
        fields(obj, "partition instrument_id agent_id evidence_kind")
        choice(obj["evidence_kind"], (SYNTHETIC,))
        return cls(obj["partition"], obj["instrument_id"], obj["agent_id"])


@dataclass(frozen=True)
class Work:
    scope: Scope
    manifest_sha256: str

    def __post_init__(self):
        if not isinstance(self.scope, Scope):
            raise Refusal("INPUT_REFUSED", "SCOPE")
        digest(self.manifest_sha256)

    def as_dict(self) -> dict:
        return {"scope": self.scope.as_dict(), "manifest_sha256": self.manifest_sha256}

    @classmethod
    def from_dict(cls, obj: dict) -> Work:
        fields(obj, "scope manifest_sha256")
        return cls(Scope.from_dict(obj["scope"]), obj["manifest_sha256"])

    @property
    def task_id(self) -> str:
        return fingerprint(self.as_dict())
