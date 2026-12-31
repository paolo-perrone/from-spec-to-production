"""What compare.py reads in this folder, and from where. In our own copy this file also held the folders of our Mac, the model and the app's folders, for the
scripts that started the builds. They aren't here, and nothing the comparison uses was changed."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS, THROWN = HERE / "results", HERE / "thrown-away.txt"
ORDER = [line.split() for line in (HERE / "order.txt").read_text().splitlines() if line.strip()]


def thrown():
    """The counted builds that were thrown away: a line each in thrown-away.txt, the build and then why."""
    return [line.split()[0] for line in THROWN.read_text().splitlines() if line.strip()] if THROWN.exists() else []


def counted():
    """The 10 names that count, each thrown-away one replaced by its second try."""
    gone = thrown()
    return [[name + "-again" if name in gone else name, letter] for name, letter in ORDER]
