#!/bin/sh
set -eu
python -m app.document_search build "${1:-pilot-output}"
