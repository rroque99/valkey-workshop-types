#!/bin/sh
# Starts Tanzu Valkey with the bundled modules listed in $VALKEY_MODULES.
# Module binaries ship inside the Tanzu Valkey image at /etc/tanzu-valkey/valkey-modules.
set -e

MODULE_DIR=/etc/tanzu-valkey/valkey-modules
ARGS=""

for m in ${VALKEY_MODULES:-json bloom search}; do
  so="$MODULE_DIR/valkey_${m}.so"
  if [ -f "$so" ]; then
    echo "workshop: loading module $m ($so)"
    ARGS="$ARGS --loadmodule $so"
  else
    echo "workshop: WARNING module '$m' not found at $so - skipping"
  fi
done

# Local workshop settings: listen on all interfaces inside the container
# (docker-compose publishes the host port on 127.0.0.1 only).
exec valkey-server /etc/tanzu-valkey/valkey.conf \
  --bind 0.0.0.0 \
  --protected-mode no \
  $ARGS
