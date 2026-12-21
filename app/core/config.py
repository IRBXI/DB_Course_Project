from psycopg.conninfo import make_conninfo
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    database_url: SecretStr | None = None
    postgres_host: str = "127.0.0.1"
    postgres_port: int = Field(default=5432, gt=0, le=65535)
    postgres_db: str = "conferences"
    postgres_user: str = "conferences"
    postgres_password: SecretStr | None = None
    session_ttl_minutes: int = Field(default=60, gt=0, le=1440)
    cors_origins: list[str] = Field(default_factory=list)

    @property
    def conninfo(self) -> str:
        if self.database_url:
            return self.database_url.get_secret_value()
        return make_conninfo(
            host=self.postgres_host,
            port=self.postgres_port,
            dbname=self.postgres_db,
            user=self.postgres_user,
            password=self.postgres_password.get_secret_value() if self.postgres_password else None,
            connect_timeout=5,
        )
