"""`calmcards db`: create missing tables (run on every deploy) and export.

`create-tables` runs the installed CLI against a throwaway SQLite file in a
subprocess, the same way scripts/deploy.sh does, so the app under test is
untouched.
"""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from typer.testing import CliRunner

from calmcards_cli.commands import cli
from src.extensions import db

REPO_ROOT = Path(__file__).resolve().parents[2]
CALMCARDS = Path(sys.executable).parent / 'calmcards'

runner = CliRunner()


def _create_tables(db_path):
    env = {
        **os.environ,
        'DATABASE_URL': f'sqlite:///{db_path}',
        'FLASK_SKIP_DOTENV': '1',
        'TESTING': '1',
    }
    result = subprocess.run(
        [str(CALMCARDS), 'db', 'create-tables'],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr


def _tables(db_path):
    with sqlite3.connect(db_path) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]


def test_create_tables_creates_every_model_table(tmp_path):
    db_path = tmp_path / 'calmcards.db'
    _create_tables(db_path)
    assert set(db.metadata.tables) <= _tables(db_path)


def test_create_tables_is_safe_to_rerun_on_existing_data(tmp_path):
    db_path = tmp_path / 'calmcards.db'
    _create_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO user (username, created_at, card_style) VALUES ('alice', '2026-01-01', 'sans')")
        conn.execute('DROP TABLE media')  # e.g. a table added by a newer release

    _create_tables(db_path)

    assert 'media' in _tables(db_path)
    with sqlite3.connect(db_path) as conn:
        assert conn.execute('SELECT username FROM user').fetchall() == [('alice',)]


def test_export_writes_one_jsonl_file_per_table(seed_cards, single_user, tmp_path):
    out_dir = tmp_path / 'export'

    result = runner.invoke(cli, ['db', 'export', str(out_dir)])

    assert result.exit_code == 0, result.output
    assert {p.stem for p in out_dir.glob('*.jsonl')} == set(db.metadata.tables)
    assert f'Exported {len(db.metadata.tables)} tables' in result.output

    cards = _read_jsonl(out_dir / 'card.jsonl')
    assert [c['id'] for c in cards] == [seed_cards['card1_id'], seed_cards['card2_id']]
    assert cards[0]['front'] == 'What is a list comprehension?'
    assert cards[0]['user_id'] == single_user['user_id']
    assert 'next_due' in cards[0]  # every column, scheduling state included
    assert isinstance(cards[0]['created_at'], str)  # datetimes as ISO 8601

    tags = {t['id']: t['name'] for t in _read_jsonl(out_dir / 'tag.jsonl')}
    links = _read_jsonl(out_dir / 'card_tags.jsonl')
    assert sorted(tags[link['tag_id']] for link in links if link['card_id'] == seed_cards['card2_id']) == [
        'ml', 'python',
    ]
    assert (out_dir / 'review.jsonl').read_text() == ''


def test_export_refuses_a_non_empty_directory(single_user, tmp_path):
    (tmp_path / 'keep.txt').write_text('old backup')

    result = runner.invoke(cli, ['db', 'export', str(tmp_path)])

    assert result.exit_code == 2
    assert 'is not empty' in result.output
    assert sorted(p.name for p in tmp_path.iterdir()) == ['keep.txt']
