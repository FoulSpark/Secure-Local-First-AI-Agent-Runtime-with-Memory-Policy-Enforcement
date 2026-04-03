$ErrorActionPreference = "Stop"

function Assert($cond, $msg) {
  if (-not $cond) { throw $msg }
}

# --- basic health
$st = irm "http://127.0.0.1:8787/status"
Assert ($st.db_path) "status missing db_path"

# --- deterministic hello (single)
$r = irm -Method Post "http://127.0.0.1:8787/agent/run" -ContentType "application/json" -Body '{"prompt":"Write Python that prints hello"}'
Assert ($r.status -eq "success") "Expected success"
Assert ($r.stdout -eq "hello`n") "Expected stdout hello\n"

# --- deterministic code prompt
$r = irm -Method Post "http://127.0.0.1:8787/agent/run" -ContentType "application/json" -Body '{"prompt":"print(123)"}'
Assert ($r.status -eq "success") "Expected success"
Assert ($r.stdout -eq "123`n") "Expected stdout 123\n"

# --- multi-candidate winner fields
$r = irm -Method Post "http://127.0.0.1:8787/agent/run" -ContentType "application/json" -Body '{"prompt":"Write Python that prints hello","candidates":3}'
Assert ($r.status -eq "success") "Expected success"
Assert ($r.stdout -eq "hello`n") "Expected stdout hello\n"
Assert ($r.candidates_total -eq 3) "Expected candidates_total=3"
Assert ($null -ne $r.winner_candidate) "Expected winner_candidate"
Assert ($null -ne $r.winner_score) "Expected winner_score"

$runId = $r.run_id

# --- history must have >=3 attempts for candidates=3
$h = irm "http://127.0.0.1:8787/agent/history/$runId"
Assert ($h.attempts.Count -ge 3) "Expected >=3 attempt rows"

# --- capabilities: revoke_all + list active
$rev = irm -Method Post "http://127.0.0.1:8787/capabilities/revoke_all"
Assert ($rev.ok -eq $true) "Expected revoke_all ok:true"
$caps = irm "http://127.0.0.1:8787/capabilities"
Assert ($caps.active.Count -eq 0) "Expected no active capability grants"

# --- fs gating: should NEEDS without grant
$r = irm -Method Post "http://127.0.0.1:8787/agent/run" -ContentType "application/json" -Body '{"prompt":"from pathlib import Path`nPath(\"a.txt\").write_text(\"x\")`nprint(\"done\")"}'
Assert ($r.status -eq "needs_approval") "Expected needs_approval for fs"
Assert ($r.missing_capabilities -contains "fs") "Expected missing fs"

# --- fs grant then success
$g = irm -Method Post "http://127.0.0.1:8787/capabilities/grant" -ContentType "application/json" -Body '{"capability":"fs","ttl_minutes":60,"reason":"smoke test"}'
Assert ($g.ok -eq $true) "Expected grant ok:true"

$r2 = irm -Method Post "http://127.0.0.1:8787/agent/run" -ContentType "application/json" -Body '{"prompt":"from pathlib import Path`nPath(\"a.txt\").write_text(\"x\")`nprint(\"done\")"}'
Assert ($r2.status -eq "success") "Expected success after fs grant"
Assert ($r2.stdout -eq "done`n") "Expected stdout done\n"

"SMOKE OK"
