# Usage Guide: Testing DBEnrich from the Interface

## Preparation

1. **Start the app**:
   ```bash
   python app.py
   ```
   It will open at `http://localhost:7860`

## Option 1: Simple Test (without LLM)

### Step 1: Fill form
- **Original DB** (left):
  - File: Upload `test_data/exercises_base.seed.sql`
  - Source type: Select `supabase_seed_sql`
  - Table: `exercises`

- **Resources** (right):
  - Files: Upload `test_data/news_recursos.txt`
  - (Leave URLs empty)
  - (Leave Text empty)

- **Configuration**:
  - Use LLM: ❌ Disabled
  - (Temperature has no effect without LLM)

### Step 2: Analyze
- Click **1) Analyze matches**

**Expected result**:
- Schema: 4 columns (name, description, video_url, steps)
- Vector Summary: 
  - 3 existing rows
  - 7 resource fragments
  - 0-3 matches (depending on threshold)
  - 4-7 non-matches
  - 1-3 possible leftovers
- Operations: 4-7 suggested operations

### Step 3: Review
- Look at the operations JSON in `Proposed operations`
- You can manually edit it if you want to change inserts/deletes

### Step 4: Generate
- Click **3) Apply changes and generate file**

**Result**:
- Will download `exercises_base.seed_enriched.sql`
- Will contain the 3 original exercises + 2 new exercises (Bulgarian Split Squat, Burpees)

## Option 2: Test with LLM + Feedback

### Steps 1-2 (same as above, but enable LLM)
- Check **Use LLM**: ✅ Enabled
- Fill in `test_data/exercises_base.seed.sql` and resources

### Step 2.5: Refine (Optional)
Before applying, you can give feedback:

In **Feedback to refine operations**:
```
I want to:
- Keep the "Goblet Squat" update but without deleting it
- Add the "Romanian Deadlift" video if it doesn't have it
- Ignore "Inverted Row" for now
```

Click **2) Refine with feedback**

The LLM will adjust operations according to your feedback.

### Step 3: Apply
- Click **3) Apply changes and generate file**

## Option 3: With JSON file

### Configuration changes:
- **Original DB**:
  - File: Upload `test_data/exercises_base.json`
  - Type: Select `json` (or `auto`)

### The rest is identical

**Result**: Will download `exercises_base.json` with changes

## Validate Results

### From command line:
```bash
(Left) File generated at `outputs/{name}_enriched.{ext}`
```

### Inspect:
- **If .seed.sql**: Open in text editor
- **If .json**: Open in browser or JSON editor

## Troubleshooting

| Problem | Solution |
|----------|----------|
| "Must upload a base file" | Select the file in the left column |
| "No useful content found" | Upload a resource file or write something in Text |
| "Analysis didn't generate operations" | Try with `Use LLM` disabled |
| Vector summary very low | It's normal, threshold is ~0.3; you can edit JSON manually |

## Interpreting Results

### Vector Summary
```
Vector summary:
- Existing rows: 3               # Your DB has 3 exercises
- Resource fragments: 7          # Found 7 fragments in text
- Detected matches: 0            # None similar at threshold
- Detected non-matches: 7        # All different
- Possible leftover rows: 2      # Exercises with no matching
```

### Proposed Operations
```json
[
  {
    "action": "insert",
    "match": {"column": "name", "value": "Bulgarian Split Squat"},
    "reason": "Vector non-match score=0.1256"
  },
  {
    "action": "delete",
    "match": {"column": "name", "value": "Push-ups"},
    "reason": "Possible leftover by vector score=0.1656"
  }
]
```

### Edit JSON
You can change `action` to:
- `insert`: Add new row
- `update`: Update existing row (append in long fields)
- `upsert`: Insert if doesn't exist, Update if it does
- `delete`: Remove row

You can add more fields in `data`:
```json
{
  "action": "update",
  "match": {"column": "name", "value": "Goblet Squat"},
  "data": {
    "description": "New description",
    "video_url": "https://youtube.com/..."
  },
  "append_fields": ["description"]
}
```
