import sqlite3

conn = sqlite3.connect('spark.db')
cursor = conn.cursor()

# Check for blocked runs
cursor.execute('SELECT run_id, status, warnings, code FROM agent_runs WHERE status = "blocked" ORDER BY created_ts DESC LIMIT 5')
rows = cursor.fetchall()

if not rows:
    print('No blocked runs found')
else:
    for row in rows:
        print('Run ID:', row[0])
        print('Status:', row[1])
        print('Warnings:', row[2])
        print('Code (first 500 chars):', row[3][:500] if row[3] else 'None')
        print('---')

# Also check for attempts table
cursor.execute('SELECT run_id, status, warnings, code FROM agent_attempts WHERE status = "blocked" ORDER BY created_ts DESC LIMIT 5')
rows = cursor.fetchall()

if not rows:
    print('No blocked attempts found')
else:
    for row in rows:
        print('Attempt Run ID:', row[0])
        print('Status:', row[1])
        print('Warnings:', row[2])
        print('Code (first 500 chars):', row[3][:500] if row[3] else 'None')
        print('---')

conn.close()
