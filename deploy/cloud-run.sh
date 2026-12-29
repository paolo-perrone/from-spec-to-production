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
#   deploy/cloud-run.sh undo   PROJECT_ID   delete the service, its account and the account's role; gcloud asks first
#   DRY_RUN=1 deploy/cloud-run.sh ...       print the commands, run none
#
# With no variable set, it deploys what the baseline ran on. To change a value, export it first: REGION, FAST_MODEL,
# STRONG_MODEL, FAST_PRICE_IN, FAST_PRICE_OUT, STRONG_PRICE_IN, STRONG_PRICE_OUT, MODEL_TIMEOUT_S, FAST_THINKING,
# STRONG_THINKING, THINKING_ALLOWANCE_TOKENS, AUTO_STRONG_ABOVE_TOKENS, CACHE_TTL_SECONDS, RETRY_WITHIN_S, RETRY_WAIT_S,
# the 2 of the third call (SPEC.md, section 2, rule 5), and CONCURRENCY, how many requests one instance takes at once.
# The benchmark reads the same 4 price variables, so prices exported once are the same in both.
# SERVICE names the service, so 2 versions can run side by side: SERVICE=llm-gateway-new.
#
# Each deploy labels the service with the commit of this folder, and with "-changed" after it when files differ from it.
#
# Billing: Cloud Run, Cloud Build and Gemini need a billing account on the project, even inside
# Cloud Run's free tier.
# Prices: the 4 prices are the ones the baseline ran with, USD per million input and output tokens
# from Google's price list on 2026-12-10. Read Google's pricing page on the day you deploy.
set -euo pipefail

usage() { sed -n '9,23p' "$0" >&2; exit 2; }
cmd="${1:-}"
PROJECT="${2:-}"
[ -n "$cmd" ] && [ -n "$PROJECT" ] || usage

REGION="${REGION:-us-central1}"
SERVICE="${SERVICE:-llm-gateway}"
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
      --member="serviceAccount:${SA}" --role=roles/aiplatform.user --condition=None
    # Role 2: on a new project the account that builds the container cannot read the uploaded
    # code until it has Cloud Run Builder. Part 4's first deploy failed in 21 seconds without it.
    if [ -n "${DRY_RUN:-}" ]; then number=PROJECT_NUMBER; else
      number="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"; fi
    run gcloud projects add-iam-policy-binding "$PROJECT" \
      --member="serviceAccount:${number}-compute@developer.gserviceaccount.com" \
      --role=roles/run.builder --condition=None
    ;;
  deploy)
    cd "$(dirname "$0")/.."
    if [ "${FAST_MODEL:-gemini-4-hydrogen}" = "${STRONG_MODEL:-gemini-4-neon}" ]; then
      echo "FAST_MODEL and STRONG_MODEL are the same model. The gateway would price every answer at the STRONG_ prices, and" >&2
      echo "its fallback would ask the model that just failed. To send every \"auto\" request to the fast model, keep 2 models" >&2
      echo "and export AUTO_STRONG_ABOVE_TOKENS=8000, the longest prompt the gateway takes." >&2
      exit 2
    fi
    commit="$(git rev-parse --short HEAD 2>/dev/null || echo none)"
    [ -z "$(git status --porcelain --untracked-files=no 2>/dev/null)" ] || commit="${commit}-changed"
    # MODEL_TIMEOUT_S=90: the code's default is 20 seconds, and at 20 the first eval screening
    # lost 588 of 1,222 requests, most to model calls that ran out of time.
    # The 3 GOOGLE_* settings send the SDK to Gemini Enterprise Agent Platform through the
    # service account, at the global endpoint (SPEC.md, section 7, rule 9). No API key.
    settings="FAST_MODEL=${FAST_MODEL:-gemini-4-hydrogen},STRONG_MODEL=${STRONG_MODEL:-gemini-4-neon}"
    settings+=",FAST_PRICE_IN=${FAST_PRICE_IN:-1.5},FAST_PRICE_OUT=${FAST_PRICE_OUT:-7.5}"
    settings+=",STRONG_PRICE_IN=${STRONG_PRICE_IN:-3},STRONG_PRICE_OUT=${STRONG_PRICE_OUT:-15}"
    settings+=",MODEL_TIMEOUT_S=${MODEL_TIMEOUT_S:-90}"
    for name in FAST_THINKING STRONG_THINKING THINKING_ALLOWANCE_TOKENS AUTO_STRONG_ABOVE_TOKENS CACHE_TTL_SECONDS RETRY_WITHIN_S RETRY_WAIT_S; do
      [ -z "${!name:-}" ] || settings+=",${name}=${!name}"
    done
    # With no thinking variable exported, the levels the code holds are the ones that run (SPEC.md, section 8).
    run gcloud run deploy "$SERVICE" --source . --project="$PROJECT" --region="$REGION" \
      --service-account="$SA" \
      --no-allow-unauthenticated \
      --max-instances=20 --concurrency="${CONCURRENCY:-80}" --cpu=1 --memory=512Mi --timeout=300 --cpu-boost \
      --labels="commit=${commit}" \
      --set-env-vars="${settings},GOOGLE_GENAI_USE_VERTEXAI=true,GOOGLE_CLOUD_PROJECT=${PROJECT},GOOGLE_CLOUD_LOCATION=global"
    ;;
  undo)
    run gcloud run services delete "$SERVICE" --project="$PROJECT" --region="$REGION"
    if [ "$SERVICE" != llm-gateway ]; then
      echo "Kept the service account and its role, because llm-gateway uses them. Without SERVICE, undo deletes those too." >&2
      exit 0
    fi
    run gcloud projects remove-iam-policy-binding "$PROJECT" \
      --member="serviceAccount:${SA}" --role=roles/aiplatform.user --condition=None
    run gcloud iam service-accounts delete "$SA" --project="$PROJECT"
    echo "Left in place, because other services of the project may use them: the container images, in the Artifact Registry" >&2
    echo "repository cloud-run-source-deploy; the uploaded code, in Cloud Storage; and the build account's Cloud Run Builder role." >&2
    ;;
  *) usage ;;
esac
