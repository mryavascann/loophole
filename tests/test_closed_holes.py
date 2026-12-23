"""The count of closed holes in the texts is the count in the list."""

from collections import Counter
import csv
from pathlib import Path
import unittest


class ClosedHoles(unittest.TestCase):
    def test_every_number_in_the_texts_is_in_the_list(self):
        with open("evidence/closed-holes.csv", encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file))
        subnets = {row["subnet"] for row in rows}
        live = {row["subnet"] for row in rows if row["rule_was_live"] == "yes"}
        self.assertEqual(len({row["source"] for row in rows}), len(rows))
        self.assertTrue(all(row["source"].startswith("https://github.com/") for row in rows))
        self.assertTrue(all("2025-12-23" <= row["closed"] <= "2026-12-22" for row in rows))
        for path in ("README.md", "docs/closed-holes.md", "docs/go-to-market.md"):
            self.assertIn(f"at least {len(subnets)} of the 119", Path(path).read_text(encoding="utf-8").lower(), path)
        again = sum(count > 1 for count in Counter(row["subnet"] for row in rows).values())
        for path in ("README.md", "docs/closed-holes.md", "docs/go-to-market.md", "docs/economics.md"):
            self.assertIn(f"{again} of the {len(subnets)}", Path(path).read_text(encoding="utf-8"), path)
        text = Path("docs/closed-holes.md").read_text(encoding="utf-8")
        self.assertIn(f"On {len(live)} of them", text)
        self.assertIn(f"in {len(rows)} changes", text)
        for line in text.splitlines():
            if line.startswith("| ["):
                self.assertIn(line.split("](")[1].split(")")[0], {row["source"] for row in rows})


if __name__ == "__main__":
    unittest.main()
