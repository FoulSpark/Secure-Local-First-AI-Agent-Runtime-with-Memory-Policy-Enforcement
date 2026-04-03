import sqlite3

conn = sqlite3.connect('spark.db')
cursor = conn.cursor()

# Get most recent runs
cursor.execute('SELECT run_id, status, warnings, code FROM agent_runs ORDER BY created_ts DESC LIMIT 10')
rows = cursor.fetchall()

print('Recent runs:')
for row in rows:
    print(f'Run ID: {row[0]}')
    print(f'Status: {row[1]}')
    print(f'Warnings: {row[2]}')
    if row[3]:
        print(f'Code has "..": {".." in row[3]}')
        if ".." in row[3]:
            print('Code snippet with "..":')
            lines = row[3].split('\n')
            for i, line in enumerate(lines):
                if '..' in line:
                    print(f'  Line {i+1}: {line}')
    print('---')

conn.close()
