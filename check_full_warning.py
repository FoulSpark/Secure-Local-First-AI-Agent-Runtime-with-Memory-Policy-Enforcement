import sqlite3
import json

conn = sqlite3.connect('spark.db')
cursor = conn.cursor()

# Get the full warning details for the blocked run
cursor.execute('SELECT warnings FROM agent_runs WHERE run_id = "03c5df6fab7e"')
row = cursor.fetchone()

if row:
    warnings_json = row[0]
    print('Warnings from DB (raw):', warnings_json)
    print('Warnings type:', type(warnings_json))
    
    try:
        warnings = json.loads(warnings_json)
        print('Parsed warnings:', warnings)
        print('Warnings type:', type(warnings))
        
        # Check each warning
        for w in warnings:
            print(f'Warning: "{w}"')
            if 'Path traversal' in w:
                print('  -> Contains path traversal!')
            if 'Imports risky module: pathlib' in w:
                print('  -> Contains pathlib import')
                
    except json.JSONDecodeError as e:
        print('Failed to parse warnings JSON:', e)

conn.close()
