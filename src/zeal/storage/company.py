"""The company's own settings, kept in the server's database and never in the code: its
drop rules first. Each change is a new version, so who changed what, and when, stays."""

from __future__ import annotations

from datetime import UTC
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from zeal.drops import DropRules
from zeal.storage.db import SettingRow

DROP_RULES = "drop_rules"


class CompanySettings:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    def _latest(self, name: str) -> SettingRow | None:
        with self.sessions() as session:
            return session.scalars(
                select(SettingRow).where(SettingRow.name == name).order_by(SettingRow.id.desc())
            ).first()

    def drop_rules(self) -> tuple[DropRules, dict[str, Any] | None]:
        """The drop rules in force, and which version they are (none set: no rules)."""
        row = self._latest(DROP_RULES)
        if row is None:
            return DropRules(), None
        return DropRules.model_validate(row.value), _version(row)

    def set_drop_rules(self, rules: DropRules, user: str | None) -> dict[str, Any]:
        """Save new drop rules as the next version; the earlier ones are kept."""
        row = SettingRow(name=DROP_RULES, value=rules.model_dump(mode="json"), user_name=user)
        with self.sessions.begin() as session:
            session.add(row)
            session.flush()
            return _version(row)

    def history(self, name: str = DROP_RULES) -> list[dict[str, Any]]:
        """Every version of a setting, newest first, with who saved it and when."""
        with self.sessions() as session:
            rows = session.scalars(
                select(SettingRow).where(SettingRow.name == name).order_by(SettingRow.id.desc())
            ).all()
            return [{**_version(r), "value": r.value} for r in rows]


def _version(row: SettingRow) -> dict[str, Any]:
    at = row.created_at  # SQLite gives it back without its zone: it was saved in UTC
    at = at if at.tzinfo else at.replace(tzinfo=UTC)
    return {"version": row.id, "by": row.user_name, "at": at.isoformat()}


__all__ = ["DROP_RULES", "CompanySettings"]
