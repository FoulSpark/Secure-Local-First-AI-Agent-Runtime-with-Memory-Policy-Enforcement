import sqlite3
import json

conn = sqlite3.connect('spark.db')
cursor = conn.cursor()

# Get all policy_blocked runs and their details
cursor.execute('''
    SELECT run_id, status, warnings, code, error, created_ts 
    FROM agent_runs 
    WHERE status = "policy_blocked" 
    ORDER BY created_ts DESC 
    LIMIT 10
''')
rows = cursor.fetchall()

print('All policy_blocked runs:')
for row in rows:
    run_id, status, warnings_json, code, error, created_ts = row
    print(f'\\nRun ID: {run_id}')
    print(f'Created: {created_ts}')
    print(f'Status: {status}')
    print(f'Warnings: {warnings_json}')
    print(f'Error: {error}')
    
    # Try to parse warnings
    try:
        warnings = json.loads(warnings_json)
        print(f'Parsed warnings ({len(warnings)}):')
        for w in warnings:
            print(f'  - {w}')
            if '..' in w:
                print('    ^ Contains ".." - path traversal!')
    except:
        print('  Failed to parse warnings JSON')
    
    # Check if code has any problematic patterns
    if code:
        has_dots = '..' in code
        has_tilde = '~' in code
        print(f'Code has "..": {has_dots}')
        print(f'Code has "~": {has_tilde}')
        if has_dots:
            lines = code.split('\\n')
            for i, line in enumerate(lines[:20]):  # Check first 20 lines
                if '..' in line:
                    print(f'  Line {i+1}: {line[:100]}')

conn.close()
