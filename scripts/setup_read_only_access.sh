#!/bin/bash
# Create an account for the agent that can only read the energy dataset.
#
# No key file is created. Your own Google sign-in asks for short-lived access
# as this account. Safe to run more than once.
set -euo pipefail
cd "$(dirname "$0")/.."

PROJECT_ID="${GCP_PROJECT_ID:-electricity-forecast-518920}"
DATASET="energy"
ACCOUNT_NAME="ask-data-reader"
ACCOUNT="$ACCOUNT_NAME@$PROJECT_ID.iam.gserviceaccount.com"
GCLOUD="${GCLOUD:-$HOME/google-cloud-sdk/bin/gcloud}"
ERROR_FILE="$(mktemp)"
trap 'rm -f "$ERROR_FILE"' EXIT

gc() { "$GCLOUD" --project="$PROJECT_ID" --quiet "$@"; }

# New accounts and permissions can take a few minutes to become active
retry() {
  local attempt
  for attempt in $(seq 1 12); do
    if "$@" 2>"$ERROR_FILE"; then return 0; fi
    sleep "${RETRY_WAIT:-15}"
  done
  cat "$ERROR_FILE" >&2
  return 1
}

USER_EMAIL="$(gc config get-value account 2>/dev/null)"
if [ -z "$USER_EMAIL" ]; then
  echo "Sign in first: gcloud auth login" >&2
  exit 1
fi

echo "1/5 Creating the account"
gc services enable iam.googleapis.com iamcredentials.googleapis.com
gc iam service-accounts describe "$ACCOUNT" >/dev/null 2>&1 ||
  gc iam service-accounts create "$ACCOUNT_NAME" --display-name="Ask your data (read only)"

echo "2/5 Allowing it to run queries"
retry gc projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$ACCOUNT" --role="roles/bigquery.jobUser" --condition=None >/dev/null

echo "3/5 Allowing it to read only the $DATASET dataset"
python - "$PROJECT_ID" "$DATASET" "$ACCOUNT" <<'PY'
import sys
import time

from google.api_core.exceptions import BadRequest
from google.cloud import bigquery

project, dataset_id, account = sys.argv[1:]
client = bigquery.Client(project=project)
dataset = client.get_dataset(dataset_id)
entry = bigquery.AccessEntry("READER", "userByEmail", account)
if entry not in dataset.access_entries:
    dataset.access_entries = [*dataset.access_entries, entry]
    for attempt in range(12):
        try:
            client.update_dataset(dataset, ["access_entries"])
            break
        except BadRequest as error:
            # A new account can take a few minutes to become visible
            if "does not exist" not in str(error) or attempt == 11:
                raise
            time.sleep(15)
PY

echo "4/5 Allowing $USER_EMAIL to use it"
retry gc iam service-accounts add-iam-policy-binding "$ACCOUNT" \
  --role="roles/iam.serviceAccountTokenCreator" --member="user:$USER_EMAIL" >/dev/null

echo "5/5 Testing it (this can take up to 3 minutes)"
export READER_SERVICE_ACCOUNT="$ACCOUNT"
retry python scripts/test_read_only.py

touch .env
if ! grep -q '^READER_SERVICE_ACCOUNT=' .env; then
  # Start on a new line even if the file does not end with one
  [ -z "$(tail -c 1 .env)" ] || echo >> .env
  echo "READER_SERVICE_ACCOUNT=$ACCOUNT" >> .env
fi
echo
echo "Done. The agent now uses the read-only account."
