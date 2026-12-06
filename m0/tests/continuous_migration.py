"""Check complete v20 or v21 recovery against its own reader and an upgraded database."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from unittest.mock import patch

from aetheria_m0.store import Store, VERSION


def snapshot(db, tables):
    result = {}
    for table in tables:
        quoted = '"' + table.replace('"','""') + '"'
        digest = hashlib.sha256()
        count = 0
        for row in db.execute(f"SELECT rowid,* FROM {quoted} ORDER BY rowid"):
            data = repr(tuple(row)).encode()
            digest.update(len(data).to_bytes(8,"big")+data)
            count += 1
        result[table] = dict(rows=count,sha256=digest.hexdigest())
    return result


def verify_upgrade(upgraded, previous_version):
    with closing(sqlite3.connect(upgraded)) as db:
        schema = db.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY type,name").fetchall()
        tables = [name for kind,name,_ in schema if kind == "table"]
        expected = snapshot(db,tables)
    first = Path(__file__).resolve().parents[2] / "aetheria_m0" / "migrations" / f"{previous_version + 1:03d}.sql"
    sql = first.read_text()
    with patch.object(Path,"read_text",return_value=sql+"\nSELECT * FROM missing_upgrade_fixture;"):
        try:
            Store(upgraded)
        except sqlite3.OperationalError as e:
            assert "missing_upgrade_fixture" in str(e)
        else:
            raise AssertionError("fault did not abort migration")
    with closing(sqlite3.connect(upgraded)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == previous_version
        assert db.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY type,name").fetchall() == schema
        assert snapshot(db,tables) == expected
    with closing(Store(upgraded)) as store:
        current = store.db.execute("PRAGMA user_version").fetchone()[0]
        assert current == store.schema_version == VERSION
        assert snapshot(store.db,tables) == expected
        assert not store.db.execute("PRAGMA foreign_key_check").fetchall()
        assert store.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    return current, expected


def verify(source, old_runtime, out):
    out.mkdir(mode=0o700)
    restored = out/"restored.sqlite"
    upgraded = out/"upgrade.sqlite"
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True)) as src:
        previous = src.execute("PRAGMA user_version").fetchone()[0]
        assert previous in (20, 21)
        tables = [row[0] for row in src.execute("SELECT name FROM sqlite_schema WHERE type='table'")]
        original = snapshot(src, tables)
        backup = out/("a26-backup.sqlite" if previous == 20 else "v21-backup.sqlite")
        with closing(sqlite3.connect(backup)) as dest:
            src.backup(dest)
    with closing(sqlite3.connect(backup)) as src:
        for path in (restored,upgraded):
            with closing(sqlite3.connect(path)) as dest:
                src.backup(dest)
    current, expected = verify_upgrade(upgraded, previous)
    assert expected == original
    program = """from aetheria_m0.store import Store,VERSION
import sys
assert VERSION==int(sys.argv[3])
try:
    store=Store(sys.argv[1])
except Exception as exc:
    assert sys.argv[2]=='refuse' and str(exc)=='unsupported_version'
else:
    assert sys.argv[2]=='restore' and store.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    store.close()
"""
    for path,mode in ((upgraded,"refuse"),(restored,"restore")):
        subprocess.run([sys.executable,"-B","-c",program,str(path),mode,str(previous)],cwd=old_runtime,check=True,
                       env={"PYTHONDONTWRITEBYTECODE":"1"})
    with closing(sqlite3.connect(restored)) as db:
        assert snapshot(db,expected)==expected
    return dict(tables=expected,old_table_count=len(expected),old_rows=sum(r["rows"] for r in expected.values()),
                failed_migration_rolled_back=True,restored_with_a26=previous == 20,restored_with_schema=previous,old_reader_refused_upgrade=True,
                before=previous,after=current,foreign_key_errors=0,integrity="ok")


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("source","old-runtime","output"):
        cli.add_argument("--"+arg,type=Path,required=True)
    opts = cli.parse_args()
    result = verify(opts.source,opts.old_runtime,opts.output)
    (opts.output/"verified.json").write_text(json.dumps(result,indent=2))
