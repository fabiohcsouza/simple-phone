#!/usr/bin/env bash
# The documentation site, in its own environment: it neither installs the project nor builds PJSIP.
#   bash scripts/docs.sh                        serve at http://localhost:8000 and follow the changes
#   bash scripts/docs.sh serve -a 127.0.0.1:8765
#   bash scripts/docs.sh build                  write it to build/site, failing on any warning
source "$(dirname "$0")/common.sh"
require_uv
(($#)) || set -- serve
UV_PROJECT_ENVIRONMENT="$ROOT/build/docs-venv" exec uv run --python ">=3.12" --only-group docs --locked python scripts/docs.py "$@"
