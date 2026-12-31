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
#   SERVICE=llm-gateway-new deploy/cloud-run.sh narrow PROJECT_ID
#                                           a second service, already deployed, gets an account of its own that may call a
#                                           model and nothing else. 4 calls try it twice, the log shows which version gave
#                                           the last 4, and any end but OK puts the service back. The way back is also
#                                           written to a file, NARROW_LOG, for when the window is gone
#   SERVICE=llm-gateway-new deploy/cloud-run.sh widen PROJECT_ID
#                                           back to the account every service here shares, with roles/aiplatform.user
#                                           narrow and widen have run on stand-ins only, never on Google Cloud (2026-12-27):
#                                           whether that one permission is enough isn't known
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

usage() { sed -n '9,30p' "$0" >&2; exit 2; }
cmd="${1:-}"
PROJECT="${2:-}"
[ -n "$cmd" ] && [ -n "$PROJECT" ] || usage

REGION="${REGION:-us-central1}"
SERVICE="${SERVICE:-llm-gateway}"
SA="llm-gateway@${PROJECT}.iam.gserviceaccount.com"

OWN="${SERVICE}@${PROJECT}.iam.gserviceaccount.com"   # what narrow makes, for one service alone
OWN_NAME="only a model call, for ${SERVICE}"
ROLE_ID=llmGatewayModelCall
ROLE="projects/${PROJECT}/roles/${ROLE_ID}"

second_service_only() {  # every service here runs as $SA, so nothing below may touch it
  if [ "$SERVICE" = llm-gateway ]; then
    echo "$cmd works on a second service, never on llm-gateway: name it, such as SERVICE=llm-gateway-new" >&2; exit 2
  fi
  if ! [[ "$SERVICE" =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ ]]; then
    echo "the account is named after the service, and Google wants 6 to 30 small letters, digits and hyphens: $SERVICE" >&2; exit 2
  fi
}
made_by_narrow() {  # an account of that name that narrow didn't make is somebody else's
  [ "$(gcloud iam service-accounts describe "$OWN" --project="$PROJECT" --format='value(displayName)' 2>/dev/null)" = "$OWN_NAME" ]
}
newest_serves_as() {  # Google's own word that the newest version runs as account $1 and takes every request; its name goes in NEWEST
  local try why
  for try in 1 2 3 4 5 6; do
    [ "$try" = 1 ] || sleep "${TRY_AGAIN_S:-10}"
    why="$(gcloud run services describe "$SERVICE" --project="$PROJECT" --region="$REGION" --format=json | python3 -c '
import json, sys
d, want = json.load(sys.stdin), sys.argv[1]
status, newest = d["status"], d["status"].get("latestCreatedRevisionName")
runs_as = d["spec"]["template"]["spec"].get("serviceAccountName")
shares = {t.get("revisionName"): t.get("percent") or 0 for t in status.get("traffic") or [] if t.get("percent")}
if d["metadata"].get("generation") != status.get("observedGeneration") or newest != status.get("latestReadyRevisionName"):
    print("the newest version is not ready")
elif runs_as != want:
    print(f"the newest version runs as {runs_as}")
elif shares != {newest: 100}:
    print(f"the newest version, {newest}, should take every request, and the traffic is: {shares}")
else:
    print(f"good: {newest}")' "$1")" || why="Google's answer can't be read"
    case "$why" in "good: "*) NEWEST="${why#good: }"; return 0 ;; esac
  done
  echo "$why" >&2; return 1
}
run_as() { run gcloud run services update "$SERVICE" --project="$PROJECT" --region="$REGION" --service-account="$1"; }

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
  narrow)
    second_service_only
    url=""
    if [ -z "${DRY_RUN:-}" ]; then
      url="$(gcloud run services describe "$SERVICE" --project="$PROJECT" --region="$REGION" --format='value(status.url)')" \
        || { echo "no service $SERVICE to narrow: deploy it first" >&2; exit 1; }
    fi
    # The role: one permission, named by Google's access control page as the example of a narrow role (read 2026-12-24).
    what=create
    if [ -z "${DRY_RUN:-}" ] && deleted="$(gcloud iam roles describe "$ROLE_ID" --project="$PROJECT" --format='value(deleted)' 2>/dev/null)"; then
      what=update
      [ "$deleted" != True ] || run gcloud iam roles undelete "$ROLE_ID" --project="$PROJECT"
    fi
    run gcloud iam roles "$what" "$ROLE_ID" --project="$PROJECT" --title="LLM gateway: call a model" \
      --permissions=aiplatform.endpoints.predict --stage=GA
    if [ -z "${DRY_RUN:-}" ] && gcloud iam service-accounts describe "$OWN" --project="$PROJECT" >/dev/null 2>&1; then
      made_by_narrow || { echo "the account $OWN exists and this script didn't make it: nothing changed on it" >&2; exit 1; }
    else
      run gcloud iam service-accounts create "$SERVICE" --project="$PROJECT" --display-name="$OWN_NAME"
    fi
    run gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:${OWN}" --role="$ROLE" --condition=None
    if [ -z "${DRY_RUN:-}" ]; then
      holds="$(gcloud projects get-iam-policy "$PROJECT" --flatten='bindings[].members' \
        --filter="bindings.members:serviceAccount:${OWN}" --format='value(bindings.role)')"
      [ "$holds" = "$ROLE" ] || { echo "the account should hold $ROLE alone, and it holds: ${holds:-nothing}. $SERVICE is unchanged" >&2; exit 1; }
    fi
    if [ -n "${DRY_RUN:-}" ]; then
      run_as "$OWN"
      echo "then: python3 deploy/try_models.py THE_SERVICE_URL ${WAIT_MIN:-12} $PROJECT $SERVICE THE_NEWEST_VERSION, and when it doesn't end well: $0 widen"; exit 0
    fi
    LOG="${NARROW_LOG:-${TMPDIR:-/tmp}/narrow-${SERVICE}.log}"
    { : >>"$LOG"; } 2>/dev/null || { echo "can't write $LOG, where the way back is written down. $SERVICE is unchanged" >&2; exit 1; }
    echo "The way back, if it is needed, is also written to $LOG"
    # From here on the service runs as the new account, so every way out but success puts it back: a refusal, a stop, a closed window, an
    # error of this script. Only a kill -9 can't be caught: then run widen by hand. The calls run beside this script, so that a stop is
    # heard at once, and they end by themselves when this script is gone.
    asking=""
    back() {  # the window may be gone: nothing here may end because a line can't be printed, and PUT BACK is said after the move, never before
      trap - EXIT; trap '' HUP INT QUIT TERM PIPE; set +e
      if [ -n "$asking" ]; then kill -9 "$asking"; wait "$asking"; fi 2>/dev/null   # no more questions
      { : >>"$LOG"; } 2>/dev/null || LOG=/dev/null
      tell() { echo "$(date '+%F %T') $1" >>"$LOG"; echo "$1" >&2; }
      tell "Moving $SERVICE to the shared account, which can take a minute. Not done yet"
      if run_as "$SA" </dev/null >>"$LOG" 2>&1; then
        tell "PUT BACK: $SERVICE runs as the shared account, $SA"
      else
        tell "NOT PUT BACK. Run: SERVICE=$SERVICE $0 widen $PROJECT"
      fi
      exit 1
    }
    trap '' PIPE; trap back HUP INT QUIT TERM EXIT
    run_as "$OWN" || back
    newest_serves_as "$OWN" || back
    tried="$NEWEST"
    (trap '' HUP INT QUIT TERM; exec python3 "$(dirname "$0")/try_models.py" "$url" "${WAIT_MIN:-12}" "$PROJECT" "$SERVICE" "$tried") &
    asking=$!
    ended=0; wait "$asking" || ended=$?
    asking=""
    if [ "$ended" = 3 ]; then
      echo "NOT PROVEN: all 4 came twice, and the log doesn't show that $tried gave the last 4. This says nothing about the permission." >&2
      back
    elif [ "$ended" != 0 ]; then
      echo "NOT ENOUGH: $SERVICE can't answer on one permission, or Google turned its calls away. The gateway's log says which," >&2
      echo "in the errors of each line, where ClientError 403 is a refusal:" >&2
      echo "  gcloud logging read 'resource.labels.service_name=\"$SERVICE\" AND jsonPayload.request_id:*' --project=$PROJECT --freshness=20m --limit=20 --format='value(jsonPayload.errors)'" >&2
      back
    fi
    newest_serves_as "$OWN" || back   # and it still does, after the last answer
    [ "$NEWEST" = "$tried" ] || { echo "NOT PROVEN: $NEWEST came during the calls, and they tried $tried" >&2; back; }
    # One print, with the traps still set: when nobody can read the OK, the service goes back.
    printf '%s\n' "A later deploy of $SERVICE puts it back on the shared account: run narrow again after it." \
      "OK: $SERVICE runs as $OWN, which holds one permission, aiplatform.endpoints.predict. $tried gave the last 4 answers."
    trap - HUP INT QUIT TERM EXIT
    ;;
  widen)
    second_service_only
    run_as "$SA"
    ;;
  undo)
    run gcloud run services delete "$SERVICE" --project="$PROJECT" --region="$REGION"
    if [ "$SERVICE" != llm-gateway ]; then
      if [ -z "${DRY_RUN:-}" ] && made_by_narrow; then
        run gcloud projects remove-iam-policy-binding "$PROJECT" --member="serviceAccount:${OWN}" --role="$ROLE" --condition=None
        run gcloud iam service-accounts delete "$OWN" --project="$PROJECT"
        echo "Left in place: the role $ROLE_ID, which gives nobody anything by itself." >&2
      fi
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
