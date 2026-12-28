from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Config:
    data_dir: Path
    role: str = "hub"  # "hub" (a laptop in the village) or "cloud" (the internet copy)
    database_url: str = ""
    http_port: int = 8080
    https_port: int = 8443
    hostname: str = "growwell"  # served as <hostname>.local
    web_dir: Path = field(default_factory=lambda: Path(__file__).parent / "web")
    seed_dir: Path = field(default_factory=lambda: Path(__file__).parent.parent / "seed")
    # Non-interactive setup, for a cloud server that has no local screen.
    passcode: str = ""
    community_key: str = ""
    upstream_interval: float = 15.0
    max_upload: int = 100 * 1024 * 1024

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.database_url:
            self.database_url = f"sqlite:///{self.data_dir / 'growwell.db'}"
        # Supabase and Heroku hand out postgres:// URLs; SQLAlchemy needs a driver name.
        for prefix in ("postgres://", "postgresql://"):
            if self.database_url.startswith(prefix):
                self.database_url = "postgresql+psycopg://" + self.database_url[len(prefix):]

    @classmethod
    def from_env(cls) -> "Config":
        env = os.environ.get
        return cls(
            data_dir=Path(env("GROWWELL_DATA", "growwell-data")),
            role=env("GROWWELL_ROLE", "hub"),
            database_url=env("DATABASE_URL", ""),
            http_port=int(env("GROWWELL_HTTP_PORT", env("PORT", "8080"))),
            https_port=int(env("GROWWELL_HTTPS_PORT", "8443")),
            hostname=env("GROWWELL_HOSTNAME", "growwell"),
            passcode=env("GROWWELL_PASSCODE", ""),
            community_key=env("GROWWELL_COMMUNITY_KEY", ""),
        )
