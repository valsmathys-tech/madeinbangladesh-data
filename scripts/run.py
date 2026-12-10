"""Point d'entrée du robot.

  python scripts/run.py collect   relève et croise les indicateurs
  python scripts/run.py brief     rédige le brief du jour
  python scripts/run.py build     construit le site dans _site/
  python scripts/run.py daily     les trois, et écrit le rapport de relecture (_report.md)
  python scripts/run.py long N    article long de la brève n° N du dernier brief (_long.md)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mib import brief, collect, longform, report, site  # noqa: E402


def main(cmd: str) -> None:
    if cmd == "collect":
        print(collect.run())
    elif cmd == "brief":
        r = brief.run()
        print(r["brief"]["stats"])
    elif cmd == "build":
        site.build()
        print("_site/ construit")
    elif cmd == "daily":
        rc = collect.run()
        rb = brief.run()
        report.write(rc, rb)
        site.build()
        print(open("_report.md", encoding="utf-8").read())
    elif cmd == "long":
        md = longform.run(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
        Path("_long.md").write_text(md, encoding="utf-8")
        print(md)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
