# Before/after comparison of a fresh CBERS-4A screen through the API (port 8001, a new process per run so
# every in-memory cache starts empty). Run from backend\:  powershell -File bench\run_api_bench.ps1
$py = ".venv\Scripts\python.exe"
$runs = @(
  @{ name = "antes (multirange paralelo, 6 leituras, 1 host)"; env = @{ YBY_GDAL_HTTP_MULTIRANGE = "YES"; YBY_CBERS_MAX_CONCURRENT = "6" }; hosts = "http://localhost:8001/api" },
  @{ name = "depois (serial + cache compartilhado, 12 leituras, 2 hosts)"; env = @{ YBY_GDAL_HTTP_MULTIRANGE = "SERIAL"; YBY_CBERS_MAX_CONCURRENT = "12" }; hosts = "http://localhost:8001/api,http://127.0.0.1:8001/api" },
  @{ name = "depois, 1 host apenas (limite de 6 do navegador)"; env = @{ YBY_GDAL_HTTP_MULTIRANGE = "SERIAL"; YBY_CBERS_MAX_CONCURRENT = "12" }; hosts = "http://localhost:8001/api" }
)
foreach ($r in $runs) {
  foreach ($k in $r.env.Keys) { Set-Item "env:$k" $r.env[$k] }
  $api = Start-Process $py -ArgumentList "-m uvicorn app.main:app --port 8001 --log-level warning" -PassThru -WindowStyle Hidden
  Start-Sleep -Seconds 4
  Write-Output "== $($r.name)"
  & $py -m bench.bench_api_tiles $r.hosts 2>&1 | Where-Object { $_ -notmatch "Warning" }
  Stop-Process -Id $api.Id -Force
  Start-Sleep -Seconds 1
}
