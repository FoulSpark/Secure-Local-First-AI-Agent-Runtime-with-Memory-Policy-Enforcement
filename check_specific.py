import sqlite3

conn = sqlite3.connect('spark.db')
cursor = conn.cursor()

# Get the specific run that was blocked for pathlib
cursor.execute('SELECT run_id, status, warnings, code, error FROM agent_runs WHERE run_id = "03c5df6fab7e"')
row = cursor.fetchone()

if row:
    print('Run ID:', row[0])
    print('Status:', row[1])
    print('Warnings:', row[2])
    print('Error:', row[4])
    print('Code:')
    print(row[3] or 'None')
else:
    print('Run not found')

conn.close()
