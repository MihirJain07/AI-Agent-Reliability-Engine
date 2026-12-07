from sqlalchemy import create_engine, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.database.models import Base, FixtureRecord
from app.tools.registry import LookupArgs


class Database:
    def __init__(self, url: str, tool_timeout_seconds: float = 2) -> None:
        dialect = make_url(url).get_backend_name()
        options = {"connect_timeout": 3} if dialect == "postgresql" else {}
        self.engine = create_engine(url, pool_pre_ping=True, connect_args=options)
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)
        self.tool_timeout_ms = max(1, int(tool_timeout_seconds * 1000))

    def initialize(self) -> None:
        Base.metadata.create_all(self.engine)
        insert = pg_insert if self.engine.dialect.name == "postgresql" else sqlite_insert
        row = insert(FixtureRecord).values(key="acct-demo", tier="sandbox", currency="USD")
        with self.sessions.begin() as session:
            session.execute(row.on_conflict_do_nothing(index_elements=[FixtureRecord.key]))

    def health(self) -> None:
        with self.engine.connect() as connection:
            connection.execute(select(1))

    def lookup(self, args: LookupArgs) -> dict[str, str]:
        with self.sessions() as session:
            if self.engine.dialect.name == "postgresql":
                session.execute(text("SET TRANSACTION READ ONLY"))
                session.execute(select(func.set_config(
                    "statement_timeout", str(self.tool_timeout_ms), True)))
            row = session.get(FixtureRecord, args.key)
            if row is None:
                raise LookupError("Fixture record unavailable")
            return {"key": row.key, "tier": row.tier, "currency": row.currency}
