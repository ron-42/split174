"""Settings from the environment, checked once at startup."""

import os
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from app.agents.standin import FAULTS


class BadSettings(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    mode: str = "test"
    data_dir: Path = Path("data")
    password: str = ""
    github_token: str = ""
    api_keys: dict[str, str] = field(default_factory=dict)  # key -> owner name
    fault: str = ""
    standin_seconds: float = 0
    cost_budget: Decimal = Decimal("1.00")
    public_url: str = "http://localhost:8080"

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        pairs = [pair.split(":", 1) for pair in env.get("API_KEYS", "").split(",") if ":" in pair]
        settings = cls(
            mode=env.get("APP_MODE") or "test",
            data_dir=Path(env.get("DATA_DIR") or "data"),
            password=env.get("DEMO_PASSWORD", ""),
            github_token=env.get("GITHUB_TOKEN", ""),
            api_keys={key.strip(): owner.strip() for owner, key in pairs if key.strip()},
            fault=env.get("FAULT", ""),
            standin_seconds=float(env.get("STANDIN_SECONDS") or 1.2),
            cost_budget=Decimal(env.get("COST_BUDGET_USD") or "1.00"),
            public_url=(env.get("PUBLIC_URL") or "http://localhost:8080").rstrip("/"),
        )
        settings.check(has_ai_key=bool(env.get("ANTHROPIC_API_KEY")))
        return settings

    def check(self, has_ai_key: bool) -> None:
        if self.mode not in ("live", "test"):
            raise BadSettings("APP_MODE must be live or test.")
        if self.fault and self.fault not in FAULTS:
            raise BadSettings(f"FAULT must be one of: {', '.join(sorted(FAULTS))}.")
        if self.mode == "live":
            if self.fault:
                raise BadSettings(
                    "FAULT breaks things on purpose, so it can't be set in live mode."
                )
            if not has_ai_key:
                raise BadSettings("Live mode needs ANTHROPIC_API_KEY.")
            if len(self.password) < 8:
                raise BadSettings("Live mode needs a DEMO_PASSWORD of 8 or more characters.")
        if any(len(key) < 24 for key in self.api_keys):
            raise BadSettings("Every key in API_KEYS must have 24 or more characters.")
