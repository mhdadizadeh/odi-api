import pytest

from odiapi.db.guard import ReadOnlyViolation, assert_read_only

OK = [
    "SELECT 1",
    "SELECT * FROM SNP_MAPPING WHERE I_MAPPING = %s",
    "select a.x, b.y from A a join B b on a.i = b.i where a.n like 'x%' limit 10",
    "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = %s",
    "SELECT * FROM SNP_MAPPING WHERE I_PROJECT = %(project_id)s AND NAME LIKE %(n)s",
    "(SELECT 1) UNION (SELECT 2)",
]
BAD = [
    "INSERT INTO SNP_VAR VALUES (1)",
    "UPDATE SNP_VAR SET VAR_NAME = 'x'",
    "DELETE FROM SNP_VAR",
    "DROP TABLE SNP_VAR",
    "CREATE TABLE t (a int)",
    "ALTER TABLE SNP_VAR ADD c int",
    "TRUNCATE TABLE SNP_VAR",
    "SELECT 1; DROP TABLE SNP_VAR",
    "SELECT * FROM SNP_VAR INTO OUTFILE '/tmp/x'",
    "SELECT * FROM SNP_VAR FOR UPDATE",
    "SELECT SLEEP(100)",
    "SELECT LOAD_FILE('/etc/passwd')",
    "SELECT @a := 1",
    "SET GLOBAL read_only = 0",
    "CALL some_proc()",
    "GRANT ALL ON *.* TO 'x'",
    "",
    "   ",
    "SELEC * FRM",
]


@pytest.mark.parametrize("sql", OK)
def test_accepts_reads(sql):
    assert_read_only(sql)


@pytest.mark.parametrize("sql", BAD)
def test_rejects_everything_else(sql):
    with pytest.raises(ReadOnlyViolation):
        assert_read_only(sql)
