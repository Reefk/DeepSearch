# Matmon (מטמון) — Roadmap

> חיפוש מקומי בקבצים לפי תוכן ומשמעות, בעברית ובאנגלית.
> השראה רעיונית: [Mesa](https://github.com/biantsh/mesa) (MIT). הקוד נכתב מאפס.
> `Matmon` הוא שם עבודה ואפשר להחליף אותו (חיפוש-והחלפה ב-ROADMAP, ב-CLAUDE.md ובפקודות).

## מטרות הפרויקט
1. **חיפוש היברידי** (משמעות + מילים) שעובד טוב באמת בעברית ובאנגלית, כולל חיפוש חוצה-שפות.
2. **חיפוש בהקלטות** לפי מה שנאמר בהן, עם קפיצה לשנייה המדויקת.
3. **מדידה:** כל שיפור מוכח במספרים, בטבלת ablation ב-README.
4. **פרויקט לתיק עבודות:** קוד נקי, בדיקות, CI/CD, תיעוד ודמו.

## עקרונות שלא משתנים
- הכול רץ מקומית: אין API בתשלום, והקבצים לא יוצאים מהמחשב.
- אין קוד מועתק מ-Mesa, רק רעיונות. קרדיט ב-README.
- אין תלויות ברישיון AGPL או GPL (למשל לא PyMuPDF). כל תלות נרשמת ב-`THIRD_PARTY.md`.
- קבצים אישיים, משקולות של מודלים וקבצי `.env` לא נכנסים ל-git אף פעם.
- שלב לא נגמר בלי בדיקות ירוקות ב-CI ובלי עדכון של ה-Vault.

## סטאק
| תחום | בחירה |
|---|---|
| שפה וכלים | Python 3.12, ‏`uv`, ‏`ruff`, ‏`pyright`, ‏`pytest`, ‏`hypothesis`, ‏`pre-commit` |
| אחסון | SQLite (מצב WAL, ‏FTS5), ‏numpy float16 לווקטורים |
| חילוץ | `pypdfium2`, ‏`python-docx`, ‏`charset-normalizer` |
| מודלים | `sentence-transformers`, ‏`faster-whisper`, ‏`llama-cpp-python` (שלב 8) |
| שרת וממשק | FastAPI, ‏Jinja2 + HTMX (בלי build של Node) |
| בדיקות E2E | Playwright (Python), ‏httpx |
| CI/CD | GitHub Actions: ‏Ubuntu + Windows, ‏cache למודלים, ‏nightly eval |

## מפת שלבים

| # | שלב | תוצר מרכזי | הערכה (חלקי) | סטטוס |
|---|---|---|---|---|
| 0 | תשתית | repo, ‏CI, מבנה, Vault, קורפוס בדיקה | 3–5 ימים | ⬜ |
| 1 | ליבה סמנטית | `matmon index` + ‏`matmon search` | 1–2 שבועות | ⬜ |
| 2 | מערך הערכה | `matmon eval` + שער איכות ב-CI | שבוע | ⬜ |
| 3 | שכבת עברית + חיפוש היברידי | BM25 + נרמול עברי + fusion | 1.5–2 שבועות | ⬜ |
| 4 | API + ממשק Web | FastAPI + UI עם RTL + ‏Playwright | 1–1.5 שבועות | ⬜ |
| 5 | אינדוקס אינקרמנטלי | worker, תור, watcher, מחיקות | שבוע | ⬜ |
| 6 | תמלול הקלטות | חיפוש בדיבור + קפיצה לשנייה | 1–1.5 שבועות | ⬜ |
| 7 | Reranker | דירוג מחדש + מדידת תרומה | שבוע | ⬜ |
| 8 | הבנת שאילתות | חוקים he/en + ‏LLM מקומי ל-JSON | 1–2 שבועות | ⬜ |
| 9 | תמונות ו-OCR (אופציונלי) | טקסט מתמונות וסריקות | 1–2 שבועות | ⬜ |
| 10 | ליטוש ושחרור | README, דמו, ביצועים, v1.0 | שבוע | ⬜ |

סטטוסים: ⬜ לא התחיל · 🚧 בעבודה · ✅ הושלם

> ההערכות הן לעבודה במקביל ללימודים. נקודת "יש מה להציג" ראשונה מגיעה אחרי שלב 3, ונקודה חזקה אחרי שלב 4.

---

## שלב 0 — תשתית
**מטרה:** שלד פרויקט שבו כל push עובר בדיקות אוטומטיות, והתיעוד ב-Vault מוכן.

**תוצרים**
- repo ב-GitHub עם `main`, ‏README בסיסי, ‏LICENSE (MIT) ו-`.gitignore`.
- מבנה תיקיות (ראה למטה), ‏`pyproject.toml` עם `uv`.
- CI ראשון: lint, ‏type-check ו-unit tests על Ubuntu ו-Windows.
- קורפוס בדיקה סינתטי קטן בעברית ובאנגלית.
- מבנה הפרויקט ב-Obsidian Vault.

**משימות**
- [ ] `git init`, ‏`gh repo create` (לשאול: ציבורי או פרטי), push ראשון.
- [ ] `pyproject.toml`: ‏Python 3.12, תלויות dev (‏ruff, ‏pyright, ‏pytest, ‏pytest-cov, ‏hypothesis, ‏pre-commit).
- [ ] מבנה תיקיות:
  ```
  src/matmon/{core,ingest,text,models,store,search,api,ui,cli}/
  tests/{unit,integration,e2e,fixtures/corpus}/
  eval/{queries,reports}/
  docs/adr/
  .github/workflows/
  ```
- [ ] `config.yaml.example` + טעינת config (תיקיות, החרגות, מודלים, device, נתיב DB).
- [ ] `.gitignore`: ‏`.env`, ‏`data/`, ‏`*.npy`, ‏`*.gguf`, ‏`*.safetensors`, ‏`*.bin`, ‏`models/cache/`, ‏`eval/private/`.
- [ ] `pre-commit`: ‏ruff (lint + format), בדיקת קבצים גדולים (מעל 1MB), זיהוי סודות.
- [ ] בדיקה ש-`sqlite3` של Python תומך ב-FTS5 על Windows ועל Ubuntu, כבדיקה אוטומטית ב-CI.
- [ ] קורפוס בדיקה: 20–30 מסמכים סינתטיים קצרים (TXT, ‏MD, ‏DOCX, ‏PDF) בעברית, באנגלית ומעורבים, כולל ניקוד, תחיליות, אותיות סופיות ומספרים. כולם נכתבים מאפס כדי שלא תהיה בעיית רישיון.
- [ ] `.github/workflows/ci.yml`: ‏matrix של ubuntu-latest + windows-latest, ‏`uv sync`, ‏ruff, ‏pyright, ‏`pytest -m "unit"`.
- [ ] `.github/workflows/license-check.yml`: ‏`pip-licenses` שנכשל על GPL ו-AGPL.
- [ ] `CHANGELOG.md`, ‏`THIRD_PARTY.md`, ‏`docs/adr/ADR-000-template.md`.
- [ ] Vault: יצירת `Projects/Matmon/` עם Overview, ‏Phases, ‏Decisions, ‏Learnings, ‏Log, ‏Metrics, ‏Research Radar ו-Interview Prep.

**בדיקות**
- Unit: טעינת config, בדיקת FTS5 זמין.
- E2E: אין עדיין, אבל `matmon --version` רץ מה-CLI (בדיקת smoke).

**Definition of Done:** CI ירוק בשתי מערכות ההפעלה, ‏tag ‏`v0.0.1`, ‏Vault מוכן.

**סיכונים:** הגדרות Windows (נתיבים, קידוד). לטפל בזה כבר עכשיו ולא בשלב 5.

---

## שלב 1 — ליבה סמנטית
**מטרה:** לאנדקס תיקייה של מסמכים ולחפש לפי משמעות מה-CLI.

**תוצרים:** ‏`matmon index <folder>` ו-`matmon search "<query>" [--top 10]`.

**משימות**
- [ ] **סכמת DB** (`store/schema.sql`), כולל migrations פשוטים לפי `meta.schema_version`:
  `files(id, path, ext, category, size, mtime, content_hash, lang, status, error, indexed_at, embed_model)`
  `chunks(id, file_id, ordinal, locator_kind, locator_start, locator_end, text, lang)`
  `meta(key, value)`
- [ ] **Scanner:** מעבר על תיקיות עם החרגות (`.git`, ‏`node_modules`, קבצים מוסתרים, מגבלת גודל) וסינון לפי סיומות.
- [ ] **Extractors** עם ממשק אחיד, `extract(path) -> list[Segment(text, locator)]`:
  - TXT ו-MD: זיהוי קידוד, כולל windows-1255.
  - DOCX: פסקאות וטבלאות.
  - PDF: ‏pypdfium2, טקסט לפי עמוד, וזיהוי טקסט עברי הפוך עם תיקון שלו.
- [ ] **זיהוי שפה לקטע** (`text/lang.py`): יחס אותיות עבריות ולטיניות, עם ערכים `he`, ‏`en` או `mixed`.
- [ ] **Chunker:** לפי פסקאות, עם איחוד עד כ-400 טוקנים, חפיפה של כ-50 טוקנים, ושמירת locator (עמוד).
- [ ] **Embedder** (`models/embedder.py`): ממשק `Embedder` עם שתי מימושים:
  - `SentenceTransformerEmbedder`: תחיליות `query:` ו-`passage:` לפי המודל, מנות, נרמול L2.
  - `FakeEmbedder`: וקטור דטרמיניסטי מ-hash, לבדיקות unit בלי מודל.
- [ ] **Model registry:** שם המודל, ממדים, תחיליות ורישיון. מודל ברירת המחדל הראשוני הוא `multilingual-e5-small` (קטן ומהיר), וההחלטה הסופית תהיה בשלב 2.
- [ ] **Vector store** (`store/vectors.py`): מטריצת float16 ב-`.npy` עם מיפוי ל-chunk_id, הוספה, מחיקה לוגית ו-compaction.
- [ ] **חיפוש סמנטי:** embedding לשאילתה, מכפלה פנימית, top-k קטעים, צבירה לקובץ לפי max, והחזרת locator של הקטע הכי טוב.
- [ ] **כתיבה בטרנזקציה** לכל קובץ (מחיקת הישן והכנסת החדש). אם קובץ נכשל, נרשמת שגיאה והאינדוקס ממשיך.
- [ ] **CLI** עם `typer`: ‏`index`, ‏`search` ו-`stats`, ופלט מעוצב עם `rich`.
- [ ] ADR-001: למה numpy ולא מסד וקטורים. ADR-002: בחירת chunking.

**בדיקות**
- Unit: chunker (גבולות, חפיפה, locator), זיהוי שפה, כל extractor על קבצי fixture, ‏vector store (הוספה, מחיקה, חיפוש), צבירה לקובץ.
- Integration: אינדוקס של קורפוס ה-fixture עם המודל הקטן האמיתי (מסומן `@pytest.mark.integration`, המודל ב-cache של CI).
- E2E: הרצה מלאה של `matmon index fixtures/` ואז `matmon search`, ובדיקה ששאילתה ידועה מחזירה את הקובץ הנכון ב-top 3, בעברית ובאנגלית.

**CI:** job ‏`integration` עם `actions/cache` לתיקיית HuggingFace, ו-job ‏`e2e-cli`.

**Definition of Done:** חיפוש בעברית ובאנגלית עובד על הקורפוס, כל הבדיקות ירוקות, ‏`v0.1.0`.

**סיכונים:** PDF עברי הפוך, וזמן הורדת המודל ב-CI (לכן cache ומודל קטן).

---

## שלב 2 — מערך הערכה
**מטרה:** כל שינוי בהמשך נמדד במספרים.

**תוצרים:** ‏`matmon eval --queries <file> [--config <variant>]`, דוח Markdown, ושער איכות ב-CI.

**משימות**
- [ ] פורמט `queries.jsonl`:
  ```json
  {"id": "he-012", "query": "סיכום הרצאה על רשתות נוירונים", "lang": "he",
   "type": "paraphrase", "relevant": {"lectures/nn_summary.pdf": 2, "notes/dl.md": 1}}
  ```
  סוגים: `keyword`, ‏`paraphrase`, ‏`cross_lingual`, ‏`filter`, ‏`audio` (מהשלב שבו נתמך).
- [ ] **מדדים** (`eval/metrics.py`): ‏Recall@k, ‏MRR@10, ‏nDCG@10 (עם רלוונטיות מדורגת), ‏p50 ו-p95 של זמן תגובה, בפילוח לפי שפה וסוג.
- [ ] **Runner:** מריץ את כל השאילתות מול תצורה נתונה ומפיק `eval/reports/<date>-<variant>.md` ו-JSON.
- [ ] **השוואה:** ‏`matmon eval compare A.json B.json` מציג דלתא לכל מדד.
- [ ] **שאילתות fixture:** כ-40 שאילתות על קורפוס ה-fixture (‏20 בעברית ו-20 באנגלית, מהן 8 חוצות שפה). נכנסות ל-git.
- [ ] **קורפוס פרטי** (מחוץ ל-git, ב-`eval/private/`): ‏300–500 קבצים שלך ו-100 שאילתות. ממנו מגיעים המספרים ל-README.
- [ ] **השוואת מודלי embedding** על הקורפוס הפרטי: ‏e5-small, ‏e5-base או large, ‏BGE-M3, ‏EmbeddingGemma. ההחלטה נרשמת ב-ADR-003.
- [ ] `eval/baseline.json`: מדדי הבסיס על קורפוס ה-fixture.

**בדיקות**
- Unit: המדדים מול חישובים ידניים, כולל מקרי קצה (אין רלוונטיים, רלוונטי יחיד, תיקו בציונים).
- Integration: ‏eval על ה-fixture מחזיר מבנה תקין.
- E2E: ‏`matmon eval` מהקצה לקצה מייצר דוח.

**CI:** job ‏`quality-gate` שמריץ eval על ה-fixture ונכשל אם nDCG@10 או Recall@10 יורדים ביותר מ-2 נקודות מול ה-baseline. עדכון baseline נעשה רק בכוונה, בקומיט נפרד עם הסבר.
**Nightly** (`schedule`): ‏eval מלא עם מודל הייצור, והדוח נשמר כ-artifact.

**Definition of Done:** דוח baseline, ‏ADR-003 על מודל ה-embedding, שער האיכות פעיל, ‏`v0.2.0`. ב-Vault: ‏`Metrics.md` עם הטבלה הראשונה.

---

## שלב 3 — שכבת עברית + חיפוש היברידי
**מטרה:** הוספת חיפוש מילולי שמבין עברית, ושילוב שלו עם החיפוש הסמנטי.

**משימות**
- [ ] **`text/hebrew.py`:**
  - הסרת ניקוד וטעמים (U+0591–U+05C7).
  - נרמול אותיות סופיות, מקף עברי, גרש וגרשיים.
  - **פיצול תחיליות:** ‏ו/ה/ב/כ/ל/מ/ש וצירופים עד 3 אותיות, כל עוד נשארות לפחות 2 אותיות. כל הגרסאות נכנסות לאינדקס.
  - רשימת חריגים למילים שהתחילית שלהן היא חלק מהשורש (למשל "משה", "בית"), שתורחב לפי המדידה.
- [ ] **`text/english.py`:** אותיות קטנות, ‏Snowball stemming ו-stopwords (אופציונלי, לפי מדידה).
- [ ] **מספרים ומזהים:** ‏`INV-2024-11` מאונדקס גם כרצף וגם כחלקים.
- [ ] **FTS5:** ‏`chunks_fts(norm_text)` עם `unicode61 remove_diacritics 2`, ונרמול סימטרי לשאילתה (כל מילה הופכת ל-OR של הגרסאות שלה).
- [ ] **Lexical search:** ‏BM25 על 200 הקטעים המובילים, וצבירה לקובץ.
- [ ] **Fusion** (`search/fusion.py`) עם ממשק אחיד ושלושה מימושים:
  - RRF (‏k=60).
  - z-score לפי קטגוריה, עם max בין הציון הסמנטי לבונוס מילולי (רעיון בהשראת Mesa).
  - שילוב משוקלל ליניארי, כקו בסיס.
- [ ] **Snippets:** חיתוך של כ-250 תווים סביב ההתאמה, והדגשה שמשתמשת באותו נרמול.
- [ ] **הסבר התאמה** לכל תוצאה: ‏`words`, ‏`meaning` או `both`.
- [ ] **Ablation:** semantic בלבד, BM25 בלבד, ‏BM25 בלי פיצול תחיליות, ‏hybrid עם RRF, ו-hybrid עם z-score. ההחלטה נרשמת ב-ADR-004.

**בדיקות**
- Unit + **property-based (hypothesis)** לנרמול: אידמפוטנטיות (‏`norm(norm(x)) == norm(x)`), עמידות לניקוד (‏`norm(עם ניקוד) == norm(בלי)`), אין קריסה על Unicode אקראי.
- Unit: מקרי עברית ידועים ("ובבית" מוצא "בית", "וכשהלכתי" מוצא "הלכתי"), טקסט מעורב עברית-אנגלית, מספרים.
- Unit: כל שיטת fusion על דוגמאות קטנות עם תוצאה ידועה.
- E2E: שאילתות שמצליחות רק בזכות BM25 (מזהה מדויק) ורק בזכות הסמנטיקה (ניסוח מחדש). שתיהן צריכות להופיע ב-top 3.

**CI:** עדכון ה-baseline בשער האיכות, בקומיט נפרד, אחרי שהשיפור הוכח.

**Definition of Done:** שיפור מדוד מול שלב 2, טבלת ablation ב-Vault וב-README, ‏`v0.3.0`.
**🎯 נקודת ציון:** מכאן אפשר כבר לשים את הפרויקט בקורות החיים.

---

## שלב 4 — API + ממשק Web
**מטרה:** ממשק נוח לדמו, ובדיקות E2E של ממשק המשתמש.

**משימות**
- [ ] **FastAPI:**
  ```
  POST /api/search        {query, filters?, top?, rerank?} → results[]
  GET  /api/files/{id}    → מטא-דאטה
  GET  /api/files/{id}/preview?locator=  → קטע עם הדגשה
  GET  /api/files/{id}/open → פתיחה באפליקציית ברירת המחדל (מקומי בלבד)
  POST /api/folders       {path}
  GET  /api/status        → התקדמות, שגיאות, מספר קבצים
  GET  /healthz
  ```
- [ ] מודלים של Pydantic לכל request ו-response, ‏OpenAPI אוטומטי.
- [ ] **אבטחה מקומית:** האזנה ל-`127.0.0.1` בלבד, ‏CORS סגור, ובדיקה שכל נתיב קובץ נמצא בתוך התיקיות המאונדקסות (הגנה מ-path traversal).
- [ ] **UI** (Jinja2 + HTMX): שדה חיפוש, תוצאות עם snippet, סיבת התאמה, מיקום וסינונים. ‏`dir="auto"` לכל טקסט, ובדיקה ידנית של ערבוב עברית ואנגלית.
- [ ] `matmon serve [--port]`.

**בדיקות**
- Unit: ולידציה של schemas והגנה מ-path traversal.
- Integration: ‏`TestClient` לכל endpoint.
- **E2E (Playwright):** פתיחת הדף, חיפוש בעברית, תוצאה נכונה ראשונה, snippet מודגש, כיוון RTL תקין, לחיצה על תוצאה שפותחת preview, וסינון לפי סוג.
- E2E API: שרת אמיתי שרץ ברקע ו-httpx מול כל זרימה.

**CI:** job ‏`e2e-ui` עם התקנת דפדפני Playwright ושמירת screenshots ו-traces כ-artifact כשבדיקה נכשלת.

**Definition of Done:** דמו מלא בדפדפן, ‏Playwright ירוק, ‏`v0.4.0`, וצילום מסך ב-README.

---

## שלב 5 — אינדוקס אינקרמנטלי
**מטרה:** האינדקס מתעדכן לבד כשקבצים נוספים, משתנים, זזים או נמחקים.

**משימות**
- [ ] טבלת `jobs(id, path, action, priority, attempts, last_error, created_at)`.
- [ ] **Diff:** סינון ראשון לפי גודל וזמן שינוי, ואם הם השתנו, אימות לפי hash של התוכן (xxhash או blake3).
- [ ] **Worker:** תהליך נפרד שמושך עבודות מהתור, עם ניסיונות חוזרים ו-backoff, וסימון `failed` אחרי 3 ניסיונות.
- [ ] **Watcher** (`watchdog`): המתנה של כ-3 שניות עד שהקובץ מתייצב, איחוד אירועים כפולים וזיהוי העברות. בנוסף סריקה תקופתית מלאה כגיבוי.
- [ ] **מחיקות:** הסרה של הקטעים, הווקטורים ושורות ה-FTS.
- [ ] **Compaction** תקופתי לקובץ הווקטורים.
- [ ] **עדיפות:** קבצים שנפתחו או השתנו לאחרונה קודם, וסימון של קבצים עם embedding ממודל ישן לאינדוקס מחדש.
- [ ] WAL והפרדה בין חיבור קריאה לחיבור כתיבה, כך שחיפוש עובד בזמן אינדוקס.
- [ ] `/api/status` מציג את מצב התור.

**בדיקות**
- Unit: ‏diff (שינוי תוכן מול שינוי זמן בלבד), איחוד אירועים, ‏backoff.
- Integration: תרחישים מלאים של הוספה, שינוי, שינוי שם ומחיקה. לבדוק שהחיפוש משקף כל אחד מהם ושאין "יתומים" ב-DB או בווקטורים.
- E2E: שרת רץ, יוצרים קובץ חדש בתיקייה, ותוך X שניות הוא מופיע בחיפוש דרך ה-API.
- **בדיקת עמידות:** הריגת ה-worker באמצע אינדוקס והפעלה מחדש. ה-DB צריך להישאר עקבי והעבודה להמשיך.

**Definition of Done:** כל התרחישים ירוקים בשתי מערכות ההפעלה, ‏`v0.5.0`.

---

## שלב 6 — תמלול הקלטות
**מטרה:** חיפוש בהקלטות ובסרטונים לפי מה שנאמר בהם.

**משימות**
- [ ] `models/transcriber.py`: ‏`faster-whisper` עם חותמות זמן לכל משפט, ובחירת מודל לפי שפה (מודל ivrit.ai לעברית, ו-Whisper רגיל לאנגלית). השפה מזוהה אוטומטית בשניות הראשונות.
- [ ] **Extractor לאודיו ווידאו:** mp3, ‏m4a, ‏wav, ‏ogg, ‏opus, ‏mp4 ו-mkv (רק פס הקול).
- [ ] **Chunking לתמלול:** איחוד משפטים לקטעים של 30–60 שניות, עם `locator_kind=seconds`.
- [ ] שמירת התמלול המלא ל-preview.
- [ ] **ביצועים:** תמלול הוא הצעד הכי כבד, ולכן הוא מקבל עדיפות נמוכה בתור, תמיכה ב-GPU אם יש, ואפשרות לכבות אותו.
- [ ] **UI:** נגן אודיו בתוך ה-preview שמתחיל מהשנייה הנכונה.
- [ ] שאילתות `audio` במערך ההערכה, ומדידת זמן תמלול לדקת הקלטה (ADR-005: בחירת המודל).

**בדיקות**
- Unit: איחוד משפטים לקטעים ו-locators.
- Integration: קובץ אודיו קצר (10–20 שניות) בעברית ובאנגלית ב-fixtures, עם משפט ידוע שמתומלל ומוצא.
- E2E (Playwright): חיפוש משפט שנאמר, לחיצה על התוצאה, ובדיקה שהנגן מתחיל בשנייה הנכונה (בטווח סביר).

**הערה לגבי fixtures:** הקלטה עצמית, או קטע בנחלת הכלל עם רישום המקור.
**CI:** מודל Whisper הקטן ביותר ב-CI (עם cache), ומודל מלא רק ב-nightly.

**Definition of Done:** חיפוש בדיבור עובד בשתי השפות, ‏`v0.6.0`.

---

## שלב 7 — Reranker
**משימות**
- [ ] `models/reranker.py`: ‏`CrossEncoder` רב-לשוני (מועמד ראשון: bge-reranker-v2-m3), שרץ על 30–50 הקטעים המובילים.
- [ ] ציון סופי לקובץ לפי max על הקטעים אחרי rerank, וסף מינימום.
- [ ] מתג `rerank` ב-API, ב-UI וב-config.
- [ ] מדידה של תרומת ה-reranker לפי סוג שאילתה, ושל עלות הזמן (p95), כולל ADR-006.
- [ ] cache לתוצאות rerank של שאילתות חוזרות.

**בדיקות:** ‏Unit עם `FakeReranker`. ‏Integration עם המודל האמיתי על ה-fixture. ‏E2E: מקרה שבו ה-reranker מתקן את הסדר (שאילתה עם שלילה או ניסוח מורכב).

**Definition of Done:** שיפור מדוד או החלטה מנומקת להשאיר אותו כבוי כברירת מחדל, ‏`v0.7.0`.

---

## שלב 8 — הבנת שאילתות
**מטרה:** שאילתה כמו "הסיכומים ששמרתי בחודש שעבר" או "PDFs from last summer about budgets" הופכת לסינונים ולטקסט.

**משימות**
- [ ] **מבנה פלט אחיד:**
  ```json
  {"text": "...", "category": "document|audio|image|null", "ext": ["pdf"],
   "date_from": "2026-11-01", "date_to": "2026-11-30", "lang": "he"}
  ```
- [ ] **שכבת חוקים** (`search/query_parser.py`): מילונים בעברית ובאנגלית לסוגי קבצים ("מצגת", "הקלטה", "slides"), תאריכים יחסיים ("אתמול", "לפני שבועיים", "בקיץ שעבר", "last month") ומוחלטים ("במרץ 2025"). הכול יחסית לתאריך שמוזרק, כדי שיהיה אפשר לבדוק.
- [ ] **שכבת LLM** (אופציונלית): ‏`llama-cpp-python` עם מודל GGUF קטן (1–3B) שתומך בעברית, ופלט לפי JSON schema או grammar. ‏fallback לחוקים אם הוא נכשל או איטי.
- [ ] סינונים לפי תאריך, סוג וסיומת ב-SQL לפני שלב הדירוג.
- [ ] ה-UI מציג מה הובן ("סוג: מסמך · תאריך: נובמבר 2026"), ואפשר לבטל כל סינון.
- [ ] ADR-007: חוקים מול LLM, לפי דיוק ועלות זמן.

**בדיקות**
- Unit: טבלה גדולה של מקרים (מעל 60) בעברית ובאנגלית, עם תאריך "היום" קבוע.
- Integration: ‏LLM על תת-קבוצה (מסומן `slow`).
- E2E: שאילתה עם תאריך מחזירה רק קבצים בטווח, וה-UI מציג את הסינון.

**Definition of Done:** דיוק מעל 90% על טבלת המקרים, ‏`v0.8.0`.

---

## שלב 9 — תמונות ו-OCR (אופציונלי)
- [ ] OCR (Tesseract עם heb+eng, או RapidOCR) לתמונות ול-PDF סרוקים, עם מגבלת עמודים.
- [ ] טקסט ה-OCR נכנס לאינדקס כמו מסמך.
- [ ] (מתקדם) embedding חזותי עם מודל רב-מודלי, לחיפוש "תמונה של כלב בחוף".
- [ ] בדיקות: תמונות fixture עם טקסט ידוע בשתי השפות.
- [ ] `v0.9.0`.

---

## שלב 10 — ליטוש ושחרור
- [ ] **README** סופי: מה זה, דמו (GIF או סרטון קצר), ארכיטקטורה (תרשים), טבלת ablation, התקנה, רישיונות וקרדיט ל-Mesa.
- [ ] **ביצועים:** ‏profiling לאינדוקס ולחיפוש, ויעדי זמן מתועדים.
- [ ] **התקנה:** ‏`uv tool install` או `pipx`, והורדת מודלים בהפעלה הראשונה עם progress.
- [ ] **תיעוד:** ‏`docs/architecture.md` ו-`docs/evaluation.md`.
- [ ] בדיקת אבטחה בסיסית: נתיבים, האזנה מקומית, ואין דליפת תוכן ללוגים.
- [ ] `v1.0.0` עם GitHub Release.
- [ ] Vault: סיכום פרויקט, ‏Interview Prep מלא ופוסט LinkedIn (טיוטה).

---

## אסטרטגיית בדיקות (לכל השלבים)

| שכבה | מה נבדק | מתי רץ | Marker |
|---|---|---|---|
| Unit | לוגיקה טהורה, בלי מודלים (Fake*) | כל push, ‏Ubuntu + Windows | `unit` |
| Integration | רכיבים אמיתיים, מודלים קטנים | כל push (עם cache) | `integration` |
| E2E CLI/API | זרימה מלאה על קורפוס fixture | כל push | `e2e` |
| E2E UI | Playwright בדפדפן | כל push מהשלב 4 | `e2e_ui` |
| Quality gate | מדדי eval מול baseline | כל push מהשלב 2 | — |
| Nightly | eval מלא, מודלים מלאים | פעם ביום | `slow` |
| License | אין GPL ו-AGPL | כל push | — |

**כיסוי:** יעד של 80% ומעלה ב-`text/`, ‏`search/` ו-`store/`, ו-70% ומעלה בסך הכול.

## Git
- עבודה ישירות על `main`, push רק כשהבדיקות המקומיות ירוקות.
- קומיטים בפורמט Conventional Commits: ‏`feat(search): add RRF fusion`.
- קומיט על כל משימה שהושלמה, או לכל היותר כל כ-300 שורות שינוי.
- סוף כל שלב: tag ‏`v0.<שלב>.0` ו-GitHub Release עם סיכום.
