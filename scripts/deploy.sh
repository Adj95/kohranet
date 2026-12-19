#!/usr/bin/env bash
# Build and deploy KohraNet to your AWS account, then publish the map and demo replays.
# Needs: AWS CLI v2 + credentials, AWS SAM CLI, Docker running, Python env with requirements-dev.txt.
#   STACK=kohranet AWS_REGION=ap-south-1 ALERT_EMAIL=you@example.com USE_AGENTS=1 ./scripts/deploy.sh
# New AWS accounts cannot create CloudFront distributions until AWS verifies them: set
# USE_CLOUDFRONT=0 to serve the map from S3 static website hosting instead.
set -euo pipefail
cd "$(dirname "$0")/.."
STACK=${STACK:-kohranet}
REGION=${AWS_REGION:-ap-south-1}
USE_AGENTS=${USE_AGENTS:-1}

[ -f models/meta.json ] || { echo "models/ missing: run scripts/train.py first"; exit 1; }

PARAMS=("UseAgents=$USE_AGENTS" "UseCloudFront=${USE_CLOUDFRONT:-1}")
[ -n "${ALERT_EMAIL:-}" ] && PARAMS+=("AlertEmail=$ALERT_EMAIL")

sam build
sam deploy --stack-name "$STACK" --region "$REGION" --resolve-s3 --resolve-image-repos \
  --capabilities CAPABILITY_IAM --no-confirm-changeset --no-fail-on-empty-changeset \
  --parameter-overrides "${PARAMS[@]}"

out() { aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
          --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
API=$(out ApiUrl); API=${API%/}
DATA=$(out DataBucketName); FE=$(out FrontendBucketName); DIST=$(out DistributionId)
FN=$(out NowcastFunctionName); WEB=$(out WebsiteUrl)

# Demo replays (with agent-written text when USE_AGENTS=1).
if [ -f data/processed/hourly.parquet ]; then
  if [ "$USE_AGENTS" = "1" ]; then AWS_REGION=$REGION python scripts/build_replays.py --agents; else python scripts/build_replays.py; fi
  aws s3 sync data/replay "s3://$DATA/replay/" --region "$REGION" --delete
fi

# Frontend with the API URL baked into config.js.
BUILD=$(mktemp -d)
rsync -a --exclude replay frontend/ "$BUILD/"
printf 'window.KOHRANET_API = "%s";\n' "$API" > "$BUILD/config.js"
aws s3 sync "$BUILD" "s3://$FE/" --region "$REGION" --delete
[ "$DIST" = "none" ] || aws cloudfront create-invalidation --distribution-id "$DIST" --paths "/*" >/dev/null

# First live run now instead of waiting for the hourly schedule.
RES=$(mktemp)
aws lambda invoke --function-name "$FN" --region "$REGION" --cli-read-timeout 900 "$RES" >/dev/null
echo "First nowcast run: $(cat "$RES")"

echo "Map:  $WEB"
echo "API:  $API"
