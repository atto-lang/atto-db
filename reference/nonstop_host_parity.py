"""Compare Java host admission with the SQLite reference; not compiler parity."""
import subprocess
import tempfile
from pathlib import Path
from nonstop_install import open_db, image, digest, install


def main():
    lines = []
    with tempfile.TemporaryDirectory() as temp:
        db = open_db(Path(temp) / 'db')
        try:
            db.execute('INSERT INTO authority VALUES(?,?,?,?)', ('a', 2, 3, digest(image('a', 2, 3, 7))))
            for e in range(1, 4):
                for v in range(2, 5):
                    for val in range(6, 9):
                        for old in range(2, 5):
                            db.execute('DELETE FROM projection')
                            db.execute('INSERT INTO projection VALUES(?,?,?,?)', ('a', 2, old, image('a', 2, old, 7)))
                            status = install(db, 'a', e, v, image('a', e, v, val))
                            lines.append(f'{e},{v},{val},{old},{status}')
        finally:
            db.close()
        java = Path(__file__).with_name('NonStopAdmission.java')
        subprocess.run(['javac', '-d', temp, str(java)], check=True)
        actual = subprocess.check_output(['java', '-cp', temp, 'NonStopAdmission'], text=True).splitlines()
        if actual != lines:
            raise AssertionError('host admission mismatch')
    print(f'PASS: {len(lines)} Java/SQLite host admission vectors')


if __name__ == '__main__':
    main()
