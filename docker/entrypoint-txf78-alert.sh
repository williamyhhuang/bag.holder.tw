#!/bin/bash
set -euo pipefail

SESSION="${SESSION:?SESSION must be day or night}"
STORE="${TXF78_STORE_FILE:-/tmp/txf78-60m-bars.json}"

exec python scripts/run_txf_strategy78_alert.py --session "${SESSION}" --store "${STORE}"
