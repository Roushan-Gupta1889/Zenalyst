from app.config import load_env_file, parse_env_file


def test_parse_env_file():
    text = '# comment\n\nDATABASE_URL=postgresql://a@h/db\nexport BASE_URL="http://x:1"\nEMPTY=\nNOT A PAIR\n'
    assert parse_env_file(text) == {"DATABASE_URL": "postgresql://a@h/db", "BASE_URL": "http://x:1", "EMPTY": ""}


def test_the_callers_environment_wins_over_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("DATABASE_URL=from-file\nTEST_DATABASE_URL=test-from-file\n")
    environ = {"DATABASE_URL": "from-caller"}
    load_env_file(env_file, environ)
    assert environ == {"DATABASE_URL": "from-caller", "TEST_DATABASE_URL": "test-from-file"}


def test_missing_env_file_changes_nothing(tmp_path):
    environ = {"A": "1"}
    load_env_file(tmp_path / ".env", environ)
    assert environ == {"A": "1"}
