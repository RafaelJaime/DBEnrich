#!/usr/bin/env python3
"""
Test runner for DBEnrich
Loads test database and resources and executes the complete workflow
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))

from app import analyze_resources, apply_final_changes


def main():
    test_dir = Path(__file__).parent
    
    # Load test files
    db_file = test_dir / "exercises_base/exercises_base.seed.sql"
    news_file = test_dir / "exercises_base/news_recursos.txt"
    
    if not db_file.exists() or not news_file.exists():
        print("❌ Test files missing")
        return False
    
    news_content = news_file.read_text(encoding="utf-8", errors="ignore")
    
    print("=" * 70)
    print("🧪 TEST DBEnrich - Complete Workflow")
    print("=" * 70)
    
    # Step 1: Analyze
    print("\n▶ Step 1: Analyzing matches (vector store)...")
    base = SimpleNamespace(name=str(db_file))
    
    try:
        schema, vector_summary, matches, non_matches, ops_json, summary, state = analyze_resources(
            base_dataset_file=base,
            source_kind="supabase_seed_sql",
            table_name="exercises",
            files=[],
            urls="",
            free_text=news_content,
            use_llm=False,
            model_name="gpt-4o-mini",
            temperature=0.1,
        )
        print(f"✓ Analysis successful")
        print(f"  - Proposed operations: {len(json.loads(ops_json))}")
        print(f"  - Matches: {len(json.loads(json.dumps(matches)) if isinstance(matches, list) else [])}")
        print(f"  - Non-matches: {len(json.loads(json.dumps(non_matches)) if isinstance(non_matches, list) else [])}")
        print(f"\n📊 Vector summary:\n{vector_summary}")
    except Exception as e:
        print(f"❌ Analysis error: {e}")
        return False
    
    # Step 2: Review operations
    print("\n▶ Step 2: Reviewing proposed operations...")
    ops = json.loads(ops_json)
    print(f"  Generated operations: {len(ops)}")
    for i, op in enumerate(ops[:5], 1):
        print(f"    {i}. [{op.get('action')}] {op.get('reason', '')}")
    if len(ops) > 5:
        print(f"    ... and {len(ops) - 5} more")
    
    # Step 3: Apply changes
    print("\n▶ Step 3: Applying changes...")
    try:
        summary_applied, rows_after, output_file = apply_final_changes(
            base_dataset_file=base,
            source_kind="supabase_seed_sql",
            table_name="exercises",
            operations_json=ops_json,
            analysis_state=state,
        )
        print(f"✓ Changes applied successfully")
        print(f"  - Generated file: {output_file}")
        print(f"  - Final rows: {len(rows_after)}")
        print(f"\n📋 Application summary:\n{summary_applied}")
    except Exception as e:
        print(f"❌ Error applying changes: {e}")
        return False
    
    # Validation
    print("\n" + "=" * 70)
    print("✅ TEST COMPLETED SUCCESSFULLY")
    print("=" * 70)
    print(f"\n📁 Output file: {output_file}")
    if output_file and Path(output_file).exists():
        size = Path(output_file).stat().st_size
        print(f"📊 Size: {size} bytes")
        print("\n📝 First lines of generated file:")
        content = Path(output_file).read_text(encoding="utf-8", errors="ignore")
        for line in content.split("\n")[:20]:
            print(f"   {line}")
    
    return True


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
