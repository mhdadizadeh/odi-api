"""Integration tests: prove that writes are impossible even if the guard is bypassed."""
import pymysql
import pytest

from odiapi.config import RepositorySettings
from odiapi.db.guard import ReadOnlyViolation
from odiapi.db.reader import RepositoryReader, RowLimitExceeded

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def settings():
    try:
        return RepositorySettings.load()
    except RuntimeError:
        pytest.skip("repository settings not available")


def raw_connection(s):
    return pymysql.connect(host=s.host, port=s.port, user=s.user, password=s.password,
                           database=s.database, autocommit=True)


def test_reader_reads(settings):
    with RepositoryReader(settings) as r:
        rows = r.query("SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = %s",
                       (settings.database,))
    assert rows[0]["n"] > 0


def test_reader_blocks_write_in_guard(settings):
    with RepositoryReader(settings) as r, pytest.raises(ReadOnlyViolation):
        r.query("DELETE FROM SNP_VAR")


@pytest.mark.parametrize("stmt", [
    "DELETE FROM SNP_VAR",
    "UPDATE SNP_VAR SET VAR_NAME = VAR_NAME",
    "INSERT INTO SNP_VAR SELECT * FROM SNP_VAR",
    "DROP TABLE SNP_VAR",
    "CREATE TABLE zz_should_not_exist (a int)",
    "TRUNCATE TABLE SNP_VAR",
])
def test_db_account_cannot_write_even_without_guard(settings, stmt):
    conn = raw_connection(settings)
    try:
        with conn.cursor() as cur, pytest.raises(pymysql.err.MySQLError) as err:
            cur.execute(stmt)
        assert err.value.args[0] in (1142, 1044, 1143, 1227)  # privilege-denied family
    finally:
        conn.close()


def test_row_cap(settings):
    with RepositoryReader(settings) as r, pytest.raises(RowLimitExceeded):
        r.query("SELECT * FROM information_schema.columns", max_rows=5)
