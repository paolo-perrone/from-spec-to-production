#!/usr/bin/env bash
# Deploy the gateway privately to Cloud Run, with the settings Part 4's baseline ran on.
#
# Every value below was read from the live service on 2026-12-10 with
#   gcloud run services describe llm-gateway --region=us-central1 --format=export
# and from the project's IAM policy. Part 5's guards refuse a change to this file and to the
# Dockerfile (SPEC.md, section 10, guard 3): these are "the deploy settings".
#
# Usage:
#   deploy/cloud-run.sh setup  PROJECT_ID   once per project: turn on the APIs, make the service
#                                           account, grant the 2 roles
#   deploy/cloud-run.sh deploy PROJECT_ID   build this repo's Dockerfile and deploy it, private
#   DRY_RUN=1 deploy/cloud-run.sh ...       print the commands, run none
#
# Billing: Cloud Run, Cloud Build and Gemini need a billing account on the project, even inside
# Cloud Run's free tier.
# Prices: the 4 prices are the ones the baseline ran with, USD per million input and output tokens
# from Google's price list on 2026-12-10. Read Google's pricing page on the day you deploy.
set -euo pipefail

usage() { sed -n '9,13p' "$0" >&2; exit 2; }
cmd="${1:-}"
PROJECT="${2:-}"
[ -n "$cmd" ] && [ -n "$PROJECT" ] || usage

REGION=us-central1
SERVICE=llm-gateway
SA="llm-gateway@${PROJECT}.iam.gserviceaccount.com"

run() {
  if [ -n "${DRY_RUN:-}" ]; then printf '%q ' "$@"; echo; else "$@"; fi
}

case "$cmd" in
  setup)
    run gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
      artifactregistry.googleapis.com aiplatform.googleapis.com iam.googleapis.com \
      --project="$PROJECT"
    # A setup that stopped halfway can run again: an account that exists is kept, and the roles still get granted.
    if [ -z "${DRY_RUN:-}" ] && gcloud iam service-accounts describe "$SA" --project="$PROJECT" >/dev/null 2>&1; then
      echo "service account $SA exists; not creating it again"
    else
      run gcloud iam service-accounts create llm-gateway --project="$PROJECT" \
        --display-name="llm-gateway on Cloud Run"
    fi
    # Role 1: the service's own account may call Gemini on Gemini Enterprise Agent Platform.
    run gcloud projects add-iam-policy-binding "$PROJECT" \
      --member="serviceAccount:${SA}" --role=roles/aiplatform.user
    # Role 2: on a new project the account that builds the container cannot read the uploaded
    # code until it has Cloud Run Builder. Part 4's first deploy failed in 21 seconds without it.
    if [ -n "${DRY_RUN:-}" ]; then number=PROJECT_NUMBER; else
      number="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"; fi
    run gcloud projects add-iam-policy-binding "$PROJECT" \
      --member="serviceAccount:${number}-compute@developer.gserviceaccount.com" \
      --role=roles/run.builder
    ;;
  deploy)
    cd "$(dirname "$0")/.."
    # MODEL_TIMEOUT_S=90: the code's default is 20 seconds, and at 20 the first eval screening
    # lost 588 of 1,222 requests, most to model calls that ran out of time.
    # The 3 GOOGLE_* settings send the SDK to Gemini Enterprise Agent Platform through the
    # service account, at the global endpoint (SPEC.md, section 7, rule 9). No API key.
    # No thinking variables: the levels the code holds are the ones that run (SPEC.md, section 8).
    run gcloud run deploy "$SERVICE" --source . --project="$PROJECT" --region="$REGION" \
      --service-account="$SA" \
      --no-allow-unauthenticated \
      --max-instances=20 --concurrency=80 --cpu=1 --memory=512Mi --timeout=300 --cpu-boost \
      --set-env-vars="FAST_MODEL=gemini-4-hydrogen,STRONG_MODEL=gemini-4-neon,FAST_PRICE_IN=1.5,FAST_PRICE_OUT=7.5,STRONG_PRICE_IN=3,STRONG_PRICE_OUT=15,MODEL_TIMEOUT_S=90,GOOGLE_GENAI_USE_VERTEXAI=true,GOOGLE_CLOUD_PROJECT=${PROJECT},GOOGLE_CLOUD_LOCATION=global"
    ;;
  *) usage ;;
esac
