"""Point d'entrée du robot.

  python scripts/run.py collect   relève et croise les indicateurs
  python scripts/run.py brief     rédige la sélection de la semaine (sans attendre le jour prévu)
  python scripts/run.py build     construit le site dans _site/
  python scripts/run.py daily     chaque jour : chiffres, articles mis de côté, site ; le jour de la sélection
                                  (config/site.json, brief_weekday) rédige aussi la sélection et _report.md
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
        report.write({"anomalies": [], "changes": [], "errors": []}, r)
        print(r["brief"]["stats"])
    elif cmd == "build":
        site.build()
        print("_site/ construit")
    elif cmd == "daily":
        rc = collect.run()
        g = brief.gather()
        print(f"Articles lus : {g['articles_read']}, sur le textile : {g['relevant']}, en réserve : {g['pool']}")
        if brief.is_brief_day():
            rb = brief.run(g)
            report.write(rc, rb)
            print(open("_report.md", encoding="utf-8").read())
        site.build()
    elif cmd == "long":
        md = longform.run(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
        Path("_long.md").write_text(md, encoding="utf-8")
        print(md)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
