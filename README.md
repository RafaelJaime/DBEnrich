# DBEnrich

**Python + Gradio** tool for enriching a dataset from external resources:
- PDF
- Excel/CSV/JSON
- News/posts/tutorials (URL)
- Free text

Supported targets:
- SQLite (`.db`, `.sqlite`)
- JSON (`.json`)
- Supabase seed SQL (`.sql`, `.seed`)

The app analyzes resources and proposes operations on target rows:
- `insert`
- `update`
- `upsert`
- `delete`

Advanced workflow:
- Detects matches and non-matches using local vector search.
- Proposes changes using LLM.
- Allows manual editing of operations or feedback to refine them with LLM.
- Generates a **downloadable final file** with changes (without modifying the original).

## 1) Installation

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 2) LLM Configuration (optional)

If you want to use OpenAI for smarter decisions:

```bash
cp .env.example .env
# Edit OPENAI_API_KEY
```

If you don't configure an API key, you can disable "Use LLM" in the interface and use local heuristics.

## 3) Run

```bash
python app.py
```

It will open at `http://localhost:7860`

## 3.5) Testing (Optional)

To quickly test the app with sample data:

```bash
# View available test data
ls test_data/

# Run automated test
python test_data/test_runner.py

# Or use test data from the interface (see TESTING.md)
python app.py
# Upload files from test_data/
```

See [TESTING.md](TESTING.md) for complete testing guide from the web interface.

## 4) Recommended workflow

1. Upload the target base file (`.db`, `.json`, `.sql`, `.seed`) and define table name.
2. Choose source type (`auto`, `sqlite`, `json`, `supabase_seed_sql`).
3. Upload resources + URLs + text.
4. Click **1) Analyze matches** to generate initial proposal.
5. Review/edit the operations JSON.
6. (Optional) Add feedback and click **2) Refine with feedback**.
7. Click **3) Apply changes and generate file**.
8. Download the final file from the app output.

## 5) Synchronization plan (Mermaid)

```mermaid
flowchart TD
	A[Resource input<br>PDF/Excel/CSV/JSON/URL/Text] --> B[Content parser<br>normalizes corpus]
	B --> C[Local vector search<br>matches/non-matches]
	C --> D{Use LLM?}
	D -- Yes --> E[Initial operations proposal]
	D -- No --> F[Local heuristics]
	E --> G[User edits JSON<br>or provides feedback]
	F --> G
	G --> H[Final operations refinement]
	H --> I[Apply changes to copy<br>of base file]
	I --> J[Downloadable final file]
```

## 6) Default schema

If the table doesn't exist, it's automatically created with:
- `id` (PK)
- `name` (UNIQUE)
- `video_url`
- `description`
- `steps`
- `tags`
- `source`
- `updated_at`

You can target an existing table/collection; the app detects its schema and tries to use only those columns.

## 7) Supabase seed support

- If target is `.sql` or `.seed`, the system looks for `INSERT INTO public.<table> (...) VALUES (...)`.
- Loads those rows, applies operations (`insert/update/upsert/delete`) and regenerates the SQL seed for that table.
- In `.sql/.seed`, the generated output preserves the full original file and only replaces the `INSERT ... VALUES ...` block of the selected table (keeping other statements like `ON CONFLICT`, extra `UPDATE`s, comments, etc.).
- The original file is not modified; changes are applied to a downloadable final copy.

## 8) Quick example

Input text:

```text
Exercise: Goblet Squat
Video: https://www.youtube.com/watch?v=MeIiIdhvXT4
The goblet squat improves squatting pattern technique and helps the core.
Step 1: Feet shoulder-width apart.
Step 2: Keep chest up.
Step 3: Lower to parallel and rise controlled.
```

Expected result:
- If `Goblet Squat` doesn't exist: creates row.
- If exists: appends description/steps without deleting previous content (append in those fields).
