RELEASE_SHA="$(git rev-parse HEAD)"

for service in gateway checkout inventory; do
  IMAGE="ghcr.io/thms0x/relay-demo-${service}:${RELEASE_SHA}"
  docker build \
    --label "org.opencontainers.image.source=https://github.com/thms0x/relay" \
    --label "org.opencontainers.image.revision=${RELEASE_SHA}" \
    -t "$IMAGE" "./demo-application/${service}"
  docker push "$IMAGE"
done
