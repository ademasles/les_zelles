"""A data folder from before the product was named Zeal keeps its database."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from sqlalchemy import text

from zeal.storage.db import make_engine


def test_an_old_database_is_renamed_and_kept(tmp_path: Path) -> None:
    old = tmp_path / "zelles.db"
    db = sqlite3.connect(old)
    with db:  # commits; closing is apart, or Windows keeps the file locked
        db.execute("create table kept (x integer)")
        db.execute("insert into kept values (7)")
    db.close()
    engine = make_engine(f"sqlite:///{tmp_path / 'zeal.db'}")
    with engine.connect() as conn:
        assert conn.execute(text("select x from kept")).scalar() == 7
    engine.dispose()
    assert not old.exists()


def test_a_new_folder_starts_its_own_database(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'zeal.db'}")
    with engine.connect() as conn:
        conn.execute(text("select 1"))
    engine.dispose()
    assert (tmp_path / "zeal.db").exists()
    assert not (tmp_path / "zelles.db").exists()
