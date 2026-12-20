import os
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

raw_url = os.getenv("TEST_DATABASE_URL", "")
DATABASE_URL = (
    raw_url.replace("postgresql://", "postgresql+psycopg2://", 1)
    if raw_url.startswith("postgresql://")
    else raw_url
)
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL не задан")


def test_check_constraint_publish_year():
    engine = create_engine(DATABASE_URL)
    Session = sessionmaker(bind=engine)
    with Session() as session:
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO edition (title, publish_year, publisher_id) "
                    "VALUES ('Bad', 1200, 1);"
                )
            )
            session.commit()
        session.rollback()
