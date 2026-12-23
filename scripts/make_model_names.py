"""List the model names that rarely mean anything else, for masking.

A single-word name is distinctive when at least half of the narratives using the word are about
that make. FOCUS and ESCAPE fail this and are masked only in their own vehicle's complaints.
"""

import re

import duckdb

from precursor.config import ROOT, load_config

MIN_COMPLAINTS = 30


def main() -> None:
    con = duckdb.connect(str(load_config().ledger_path), read_only=True)
    names = con.execute(
        f"""SELECT family, list(DISTINCT make) FROM incident
        WHERE prod_type = 'V' AND family IS NOT NULL AND model_year >= 1995
        GROUP BY family HAVING count(*) >= {MIN_COMPLAINTS} ORDER BY family"""
    ).fetchall()
    single = {n: set(m) for n, m in names if re.fullmatch(r"[A-Z0-9-]*[A-Z][A-Z0-9-]*", n)}
    single = {n: m for n, m in single.items() if len(n) >= 3}
    several = [n for n, _ in names if " " in n and re.search(r"[A-Z]{3}", n)]
    con.execute("CREATE TEMP TABLE name AS SELECT unnest(?) AS word", [list(single)])
    used = con.execute(
        """WITH sample AS (
          SELECT i.make, upper(n.text) AS text FROM narrative n JOIN incident i USING (incident_key)
          WHERE hash(n.incident_key) % 5 = 0 AND i.make IS NOT NULL),
        words AS (
          SELECT make, unnest(list_distinct(regexp_split_to_array(text, '[^A-Z0-9-]+'))) AS word
          FROM sample)
        SELECT word, make, count(*) FROM words SEMI JOIN name USING (word) GROUP BY ALL"""
    ).fetchall()
    total: dict[str, int] = {}
    own: dict[str, int] = {}
    for word, make, n in used:
        total[word] = total.get(word, 0) + n
        own[word] = own.get(word, 0) + (n if make in single[word] else 0)
    distinctive = [w for w in single if total.get(w, 0) and own[w] / total[w] >= 0.5]
    target = ROOT / "refs" / "distinctive_models.txt"
    target.write_text("\n".join(sorted({*distinctive, *several})) + "\n")
    print(len(distinctive), "single words kept,", len(single) - len(distinctive), "too common")
    print("too common:", sorted(set(single) - set(distinctive))[:80])


if __name__ == "__main__":
    main()
