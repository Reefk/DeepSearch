"""Do Excel, CSV and PowerPoint files push documents down? (ADR-029)

Makes a copy of the test corpus with 72 made-up tables and presentations in it, on the same topics
as the documents: the hardest case, since they hold the same words. Also writes 12 questions whose
answer is in a table or presentation of their own, and two evaluation settings for each model: their
text read, or only their names, as before v0.14.0. Then run, for each pair:

    python scripts/bench_tables.py <folder>
    python -m deepsearch eval --queries <folder>/en.jsonl --corpus <folder>/corpus \\
        --config <folder>/read.yaml --out <folder>/out
"""

import csv
import json
import random
import shutil
import sys
from pathlib import Path

import openpyxl
import pptx

REPO = Path(__file__).parents[1]
OLD_TYPES = "[txt, md, docx, pdf, jpg, jpeg, png, webp, heic, heif]"

TOPICS: list[tuple[str, list[str]]] = [
    ("family budget", ["Month", "Rent", "Groceries", "Electricity", "Insurance"]),
    ("invoice register", ["Invoice", "Client", "Amount", "VAT", "Due date"]),
    ("running training log", ["Date", "Distance km", "Pace", "Heart rate", "Notes"]),
    ("incident tracker", ["Incident", "Service", "Severity", "Minutes down", "Owner"]),
    ("garden planting plan", ["Plant", "Sow in", "Harvest in", "Water per week", "Bed"]),
    ("travel packing", ["Item", "Quantity", "Passport", "Visa", "Packed"]),
    ("lab enzyme results", ["Sample", "Temperature", "pH", "Rate", "Repeat"]),
    ("model experiments", ["Run", "Learning rate", "Batch", "Accuracy", "Loss"]),
    ("salary bands", ["Role", "Level", "Salary min", "Salary max", "Bonus"]),
    ("volunteer shifts", ["Name", "Shift", "Food bank", "Phone", "Hours"]),
    ("bike maintenance", ["Part", "Changed on", "Price", "Km", "Shop"]),
    ("recipe costs", ["Recipe", "Flour g", "Sugar g", "Eggs", "Cost"]),
    ("תקציב משפחתי", ["חודש", "שכר דירה", "קניות", "חשמל", "ביטוח"]),
    ("חשבוניות לקוחות", ["חשבונית", "לקוח", "סכום", "מע״מ", "תאריך"]),
    ("ועד בית", ["דירה", "שם", "תשלום", "חודש", "הערות"]),
    ("ציונים בסטטיסטיקה", ["סטודנט", "תרגיל", "ציון", "מבחן", "סופי"]),
    ("טיפולי רכב", ["תאריך", "טיפול", "מחיר", "מוסך", "קילומטרים"]),
    ("מתכונים", ["מתכון", "קמח", "סוכר", "ביצים", "דקות"]),
]
ANSWERS: list[tuple[str, list[list[str]], str, str]] = [
    ("contacts/plumbers.xlsx", [["Trade", "Name", "Phone"], ["Plumber", "Avi Golan", "555-0142"],
     ["Locksmith", "Tom Reed", "555-0177"]], "phone number of the locksmith", "en"),
    ("trip/hotels.csv", [["City", "Hotel", "Nights"], ["Lisbon", "Casa Azul", "3"],
     ["Porto", "Ribeira Inn", "2"]], "which hotel are we staying at in Porto", "en"),
    ("pets/vaccines.xlsx", [["Pet", "Vaccine", "Next date"], ["Luna", "Rabies", "2027-02-11"]],
     "when is the cat's next rabies shot", "en"),
    ("wedding/tables.csv", [["Guest", "Table", "Meal"], ["Noa Levi", "7", "Vegan"],
     ["Omer Katz", "3", "Fish"]], "who asked for a vegan meal at the wedding", "en"),
    ("devices.xlsx", [["Device", "Serial", "Warranty until"],
     ["Dishwasher", "DW-88213", "2028-05-30"]], "DW-88213", "en"),
    ("pitch.pptx", [["Launch plan"], ["We open the first bakery in Haifa in April"]],
     "slides about opening the first bakery", "en"),
    ("course.pptx", [["Volcanoes"], ["Magma rises through cracks in the crust and erupts as lava"]],
     "how does lava get to the surface", "en"),
    ("אנשי קשר.xlsx", [["תפקיד", "שם", "טלפון"], ["אינסטלטור", "אבי גולן", "555-0142"],
     ["מנעולן", "תום רז", "555-0177"]], "הטלפון של המנעולן", "he"),
    ("חיסונים.csv", [["חיית מחמד", "חיסון", "תאריך הבא"], ["לונה", "כלבת", "2027-02-11"]],
     "מתי החיסון הבא של החתולה", "he"),
    ("חתונה.xlsx", [["אורח", "שולחן", "מנה"], ["נועה לוי", "7", "טבעוני"]],
     "מי ביקש מנה טבעונית בחתונה", "he"),
    ("מצגת גיוס.pptx", [["תוכנית השקה"], ["נפתח את המאפייה הראשונה בחיפה באפריל"]],
     "מצגת על פתיחת מאפייה", "he"),
    ("אחריות.csv", [["מכשיר", "מספר סידורי", "אחריות עד"], ["מדיח", "DW-77120", "2028-05-30"]],
     "עד מתי האחריות על המדיח", "he"),
]  # fmt: skip


def write(path: Path, rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".csv":
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            csv.writer(file).writerows(rows)
    elif path.suffix == ".xlsx":
        book = openpyxl.Workbook()
        sheet = book.worksheets[0]
        for row in rows:
            sheet.append(row)
        book.save(path)
    else:
        deck = pptx.Presentation()
        for row in rows:
            slide = deck.slides.add_slide(deck.slide_layouts[5])
            assert slide.shapes.title is not None
            slide.shapes.title.text = "\n".join(row)
        deck.save(str(path))


def main(out: Path) -> None:
    corpus = out / "corpus"
    if corpus.exists():
        sys.exit(f"{corpus} exists: give a new folder")
    shutil.copytree(REPO / "tests/fixtures/corpus", corpus)
    chance = random.Random(14)
    for topic, columns in TOPICS:
        for number, (suffix, size) in enumerate(
            [(".xlsx", 30), (".xlsx", 400), (".csv", 60), (".pptx", 4)], start=1
        ):
            words = [word for word in columns if not word.isascii() or len(word) > 3]
            rows = [
                [f"{chance.choice(words)} {row}", *(str(chance.randint(1, 9999)) for _ in "abc")]
                for row in range(size)
            ]
            name = f"tables/{topic} {2020 + number}{suffix}"
            write(
                corpus / name, [[topic], columns, *rows] if suffix == ".pptx" else [columns, *rows]
            )
    questions: list[str] = []
    for number, (name, rows, query, lang) in enumerate(ANSWERS, start=1):
        write(corpus / "tables" / name, rows)
        line = {"id": f"{lang}-{900 + number}", "query": query, "lang": lang, "type": "keyword",
                "author": "claude", "relevant": {f"tables/{name}": 2}}  # fmt: skip
        questions.append(json.dumps(line, ensure_ascii=False))
    (out / "tables.jsonl").write_text("\n".join(questions) + "\n", encoding="utf-8")
    # The English questions name files under en/: point them there, to use one corpus for all.
    english: list[str] = []
    for text in (REPO / "eval/queries/fixture-en.jsonl").read_text(encoding="utf-8").splitlines():
        line = json.loads(text)
        line["relevant"] = {f"en/{path}": grade for path, grade in line["relevant"].items()}
        english.append(json.dumps(line, ensure_ascii=False))
    (out / "en.jsonl").write_text("\n".join(english) + "\n", encoding="utf-8")
    shutil.copy(REPO / "eval/queries/fixture-he.jsonl", out / "he.jsonl")
    small = "models:\n  embedder: intfloat/multilingual-e5-small\n"
    for model, text in (("", ""), ("-small", small)):
        (out / f"read{model}.yaml").write_text(text + "index: {}\n", encoding="utf-8")
        (out / f"names{model}.yaml").write_text(
            f"{text}index:\n  extensions: {OLD_TYPES}\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
