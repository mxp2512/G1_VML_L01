#!/usr/bin/env bash
set -euo pipefail

# Benchmark Knative Serverless vs Deployment Always-on tren Azure VM (k3d + Knative).
# Luu log tho rieng vao deploy/azure-seminar/benchmark_results/ (khong de len log GKE).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VFL_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
OUT_DIR="${SCRIPT_DIR}/benchmark_results"
mkdir -p "$OUT_DIR"

NS="virtual-farm-lab"
KSVC="vfl-faas-telemetry-worker"
TRAD="vfl-traditional-worker"
IMAGE="vfl-app:azure-local"
PAYLOAD='{"zone_id":"Z-01","soil_moisture_pct":18.2,"air_temp_c":34.5}'
KNATIVE_URL="http://${KSVC}.${NS}.127.0.0.1.sslip.io:8088"
TRAD_URL="http://127.0.0.1:8089"
PF_PID=""

cleanup() {
  if [[ -n "$PF_PID" ]]; then
    kill "$PF_PID" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

knative_pod_lines() {
  kubectl -n "$NS" get pods -l "serving.knative.dev/service=${KSVC}" --no-headers 2>/dev/null || true
}

wait_for_zero_pods() {
  local label="${1:-}"
  echo "[Wait] Cho Knative '${KSVC}' scale ve 0 Pod${label:+ ($label)}..."
  for _ in $(seq 1 45); do
    if [[ -z "$(knative_pod_lines)" ]]; then
      echo "  -> Da ve 0 Pod."
      return 0
    fi
    sleep 3
  done
  echo "CANH BAO: Het thoi gian cho ve 0 Pod:" >&2
  knative_pod_lines >&2
  return 1
}

run_burst_20() {
  local tag="$1"
  local url="$2"
  local out_file="$3"
  local tmp_dir
  local pids=()
  tmp_dir="$(mktemp -d)"

  for i in $(seq 1 20); do
    (
      curl -s -o /dev/null \
        -w "${tag} req=$(printf '%02d' "$i") HTTP=%{http_code} time=%{time_total}s\n" \
        -X POST "${url}/faas/telemetry-ingest" \
        -H "Content-Type: application/json" \
        -d "$PAYLOAD" > "${tmp_dir}/${i}.txt"
    ) &
    pids+=("$!")
  done
  wait "${pids[@]}"

  for i in $(seq 1 20); do
    cat "${tmp_dir}/${i}.txt" >> "$out_file"
  done
  rm -rf "$tmp_dir"
}

echo "=== [0] Kiem tra dich vu & mo port-forward cho Traditional ==="
kubectl -n "$NS" wait --for=condition=Ready ksvc/"$KSVC" --timeout=120s
kubectl -n "$NS" rollout status "deployment/${TRAD}" --timeout=120s

if ! curl -sf "${TRAD_URL}/health" >/dev/null 2>&1; then
  kubectl -n "$NS" port-forward "svc/${TRAD}" 8089:80 >/tmp/vfl-azure-trad-pf.log 2>&1 &
  PF_PID="$!"
  for _ in $(seq 1 15); do
    if curl -sf "${TRAD_URL}/health" >/dev/null 2>&1; then
      break
    fi
    sleep 1
  done
fi

echo "  Knative URL:     $KNATIVE_URL"
echo "  Traditional URL: $TRAD_URL"

# ------------------------------------------------------------------
# TEST 1: Cold Start vs Warm Start
# ------------------------------------------------------------------
wait_for_zero_pods "truoc Test 1"
{
  echo "# Azure VM (k3d + Knative) Benchmark Test 1 - $(date -Iseconds)"
  echo "# Knative URL: $KNATIVE_URL | Traditional URL: $TRAD_URL"
  echo "=== KNATIVE COLD START (from 0 pods) ==="
  curl -s -w "\nHTTP:%{http_code} | TIME:%{time_total}s\n" \
    -X POST "${KNATIVE_URL}/faas/telemetry-ingest" \
    -H "Content-Type: application/json" \
    -d "$PAYLOAD"

  echo "=== KNATIVE WARM START (10 requests) ==="
  for i in $(seq 1 10); do
    curl -s -o /dev/null -w "req=$i HTTP=%{http_code} time=%{time_total}s\n" \
      -X POST "${KNATIVE_URL}/faas/telemetry-ingest" \
      -H "Content-Type: application/json" \
      -d "$PAYLOAD"
  done

  echo "=== TRADITIONAL ALWAYS-ON (10 requests) ==="
  for i in $(seq 1 10); do
    curl -s -o /dev/null -w "req=$i HTTP=%{http_code} time=%{time_total}s\n" \
      -X POST "${TRAD_URL}/faas/telemetry-ingest" \
      -H "Content-Type: application/json" \
      -d "$PAYLOAD"
  done
} | tee "${OUT_DIR}/test1_cold_warm.log"

# ------------------------------------------------------------------
# TEST 2: Scale-to-Zero observation
# ------------------------------------------------------------------
echo "=== [Test 2] Theo doi Scale-to-Zero (toi da 120s) ==="
{
  echo "# Azure VM Scale-to-Zero log - $(date -Iseconds)"
  for sec in $(seq 0 5 120); do
    lines="$(knative_pod_lines)"
    if [[ -z "$lines" ]]; then
      printf "[t=%3ds] pods=0 (Scaled to zero)\n" "$sec"
      break
    fi
    count="$(printf '%s\n' "$lines" | wc -l)"
    summary="$(printf '%s\n' "$lines" | awk '{printf "%s(%s) ", $1, $3}')"
    printf "[t=%3ds] pods=%d | %s\n" "$sec" "$count" "$summary"
    sleep 5
  done
} | tee "${OUT_DIR}/test2_scale_to_zero.log"

# ------------------------------------------------------------------
# TEST 3: Burst 20 concurrent requests
# ------------------------------------------------------------------
wait_for_zero_pods "truoc Test 3"
echo "=== [Test 3] Ban Burst 20 request dong thoi ==="
BURST_POD_LOG="${OUT_DIR}/test3_burst_pods.log"
BURST_HTTP_LOG="${OUT_DIR}/test3_burst_http.log"
echo "# Azure VM Burst 20 Pods timeline - $(date -Iseconds)" > "$BURST_POD_LOG"

(
  seen_nonzero=0
  for sec in $(seq 0 110); do
    lines="$(knative_pod_lines)"
    if [[ -z "$lines" ]]; then
      printf "[t=%3ds] pods=0\n" "$sec" >> "$BURST_POD_LOG"
      if [[ "$seen_nonzero" -eq 1 ]]; then
        break
      fi
    else
      seen_nonzero=1
      count="$(printf '%s\n' "$lines" | wc -l)"
      running="$(printf '%s\n' "$lines" | grep -c "Running" || true)"
      term="$(printf '%s\n' "$lines" | grep -c "Terminating" || true)"
      printf "[t=%3ds] pods=%d running=%d terminating=%d\n" "$sec" "$count" "$running" "$term" >> "$BURST_POD_LOG"
    fi
    sleep 1
  done
) &
WATCH_PID=$!

{
  echo "# Azure VM Burst 20 HTTP results - $(date -Iseconds)"
  echo "=== KNATIVE BURST 20 ==="
} > "$BURST_HTTP_LOG"
run_burst_20 "knative" "$KNATIVE_URL" "$BURST_HTTP_LOG"

echo "=== TRADITIONAL BURST 20 ===" >> "$BURST_HTTP_LOG"
run_burst_20 "trad" "$TRAD_URL" "$BURST_HTTP_LOG"

echo "Cho Pod Knative scale ve 0 sau burst..."
wait "$WATCH_PID" || true
cat "$BURST_HTTP_LOG"

# ------------------------------------------------------------------
# TEST 4: Uptime contrast
# ------------------------------------------------------------------
wait_for_zero_pods "truoc Test 4"
echo "=== [Test 4] So sanh Uptime (/health) truoc va sau Scale-to-Zero ==="
{
  echo "# Azure VM Uptime comparison - $(date -Iseconds)"
  echo "=== T0 ==="
  echo -n "Traditional: "; curl -s "${TRAD_URL}/health"; echo ""
  echo -n "Knative:     "; curl -s "${KNATIVE_URL}/health"; echo ""
} | tee "${OUT_DIR}/test4_uptime.log"

wait_for_zero_pods "giua T0 va T1 trong Test 4"
{
  echo "=== T1 (Sau khi Knative ve 0 va goi lai) ==="
  echo -n "Traditional: "; curl -s "${TRAD_URL}/health"; echo ""
  echo -n "Knative:     "; curl -s "${KNATIVE_URL}/health"; echo ""
} | tee -a "${OUT_DIR}/test4_uptime.log"

# ------------------------------------------------------------------
# TEST 5: End-to-end closed-loop simulation -> Knative on Azure VM
# ------------------------------------------------------------------
wait_for_zero_pods "truoc Test 5"
echo "=== [Test 5] Chay mo phong han han (144 buoc) ket noi Knative ==="
mkdir -p "${VFL_DIR}/data"
docker run --rm --network host -v "${VFL_DIR}/data:/app/data" \
  "$IMAGE" \
  python -m main --scenario drought --steps 144 --faas-url "$KNATIVE_URL" \
  2>&1 | tee "${OUT_DIR}/test5_closed_loop_drought.log"

# ------------------------------------------------------------------
# Tong hop ket qua
# ------------------------------------------------------------------
python3 - "$OUT_DIR" <<'PYEOF' | tee "${OUT_DIR}/summary.txt"
import re
import statistics
import sys
from pathlib import Path

out_dir = Path(sys.argv[1])

def parse_times(text: str, prefix: str) -> list[float]:
    pat = re.compile(rf"^{re.escape(prefix)}\s+.*?HTTP=(\d+)\s+time=([0-9.]+)s", re.M)
    return [float(m.group(2)) for m in pat.finditer(text)]

t1 = (out_dir / "test1_cold_warm.log").read_text()
cold_m = re.search(r"HTTP:(\d+)\s*\|\s*TIME:([0-9.]+)s", t1)
exec_m = re.search(r'"execution_time_ms":([0-9.]+)', t1)

k_warm_sec = t1.split("=== KNATIVE WARM START")[1].split("=== TRADITIONAL ALWAYS-ON")[0]
t_warm_sec = t1.split("=== TRADITIONAL ALWAYS-ON")[1]
k_warm = [float(x) for x in re.findall(r"HTTP=200 time=([0-9.]+)s", k_warm_sec)]
t_warm = [float(x) for x in re.findall(r"HTTP=200 time=([0-9.]+)s", t_warm_sec)]

t3_http = (out_dir / "test3_burst_http.log").read_text()
k_burst = parse_times(t3_http, "knative")
t_burst = parse_times(t3_http, "trad")

t3_pods = (out_dir / "test3_burst_pods.log").read_text()
pod_counts = [int(x) for x in re.findall(r"pods=(\d+)", t3_pods)]

def stats_str(vals: list[float]) -> str:
    if not vals:
        return "n/a"
    s = sorted(vals)
    p95 = s[min(len(s) - 1, int(0.95 * (len(s) - 1)))]
    return f"n={len(s)} min={s[0]:.3f}s avg={statistics.mean(s):.3f}s p50={statistics.median(s):.3f}s p95={p95:.3f}s max={s[-1]:.3f}s"

print("=== AZURE VM (K3D + KNATIVE) BENCHMARK SUMMARY ===")
if cold_m:
    print(f"Test 1 - Knative Cold Start: HTTP={cold_m.group(1)} total={float(cold_m.group(2)):.3f}s (func_exec={exec_m.group(1) if exec_m else '?'}ms)")
print(f"Test 1 - Knative Warm (10):  {stats_str(k_warm)}")
print(f"Test 1 - Trad Warm (10):     {stats_str(t_warm)}")
print(f"Test 3 - Knative Burst (20): {stats_str(k_burst)} | max_pods={max(pod_counts) if pod_counts else 0}")
print(f"Test 3 - Trad Burst (20):    {stats_str(t_burst)} | max_pods=1")
PYEOF

echo "Hoan tat! Tat ca log Azure Seminar da luu tai: ${OUT_DIR}"
