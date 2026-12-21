#!/bin/bash
# docker-push.sh — ai-chatbot 이미지 빌드 + 푸시
#
#   ./scripts/docker-push.sh [fe|be|all]            # 기본 all, 최신 태그 버전
#   VERSION=0.9.0 ./scripts/docker-push.sh be       # 버전 직접 지정
#   DRY_RUN=true ./scripts/docker-push.sh           # 실행할 명령만 보여 준다
#   LOCAL=true ./scripts/docker-push.sh             # 이 맥에서 빌드 (GitHub 장애 때)
#
# 기본은 GitHub Actions(.github/workflows/build-image.yml)에 빌드를 요청하고 끝날
# 때까지 기다린다. 이 저장소는 public 이라 Actions 사용량이 무료여서, 다른 앱처럼
# 이번 달 사용액을 보고 이 맥으로 넘기지 않는다.
# 어느 쪽이든 v<VERSION> 태그의 코드를 빌드하므로 make tag 를 먼저 실행한다.
# DOCKER_REGISTRY, DOCKER_USERNAME 환경변수는 LOCAL=true 일 때만 쓴다.
set -e

TARGET=${1:-all}
DRY_RUN=${DRY_RUN:-false}
LOCAL=${LOCAL:-false}
WORKFLOW=build-image.yml

case $TARGET in
  fe|be|all) ;;
  *) echo "Usage: $0 [fe|be|all]"; exit 1 ;;
esac
if [ "$DRY_RUN" != "true" ] && [ "$DRY_RUN" != "false" ]; then
  echo "error: DRY_RUN 은 true 또는 false 여야 합니다 (입력: $DRY_RUN)" >&2
  exit 1
fi
if [ "$LOCAL" != "true" ] && [ "$LOCAL" != "false" ]; then
  echo "error: LOCAL 은 true 또는 false 여야 합니다 (입력: $LOCAL)" >&2
  exit 1
fi

if [ -z "$VERSION" ]; then
  git fetch --tags >/dev/null 2>&1 || true
  VERSION=$(git describe --tags --abbrev=0 2>/dev/null || echo "v0.0.0")
fi
VERSION_NUM=${VERSION#v}
if [[ ! "$VERSION_NUM" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "error: 버전 형식은 X.Y.Z 이어야 합니다 (입력: $VERSION_NUM)" >&2
  exit 1
fi

# --- GitHub Actions 에서 빌드 (기본) ---
build_on_actions() {
  local args=(gh workflow run "$WORKFLOW" --ref "v${VERSION_NUM}"
              -f "version=${VERSION_NUM}" -f "target=${TARGET}")

  echo "GitHub Actions 에서 빌드합니다: ${VERSION_NUM} (${TARGET})"
  if [ "$DRY_RUN" = "true" ]; then
    echo "[dry-run] ${args[*]}"
    return
  fi

  local out url id result
  if ! out=$("${args[@]}" 2>&1); then
    echo "$out" >&2
    echo "error: 빌드를 요청하지 못했습니다. v${VERSION_NUM} 태그가 GitHub 에 있는지 확인하세요" >&2
    echo "       워크플로가 생기기 전의 태그(v0.8.6 이하)는 LOCAL=true 로만 빌드할 수 있습니다" >&2
    exit 1
  fi
  url=$(echo "$out" | grep -oE 'https://[^[:space:]]+/actions/runs/[0-9]+' | head -1 || true)
  if [ -z "$url" ]; then
    echo "$out" >&2
    echo "error: 빌드는 요청했지만 실행 주소를 받지 못했습니다. 'gh run list -w $WORKFLOW' 로 확인하세요" >&2
    exit 1
  fi
  id=${url##*/}
  echo "  $url"

  # watch 의 종료 코드만으로는 빌드 실패와 연결 끊김을 구분할 수 없어 결과를 따로 읽는다
  gh run watch "$id" --interval 10 >/dev/null 2>&1 || true
  result=$(gh run view "$id" --json status,conclusion -q '.status + " " + .conclusion' 2>/dev/null || true)
  case "$result" in
    "completed success")
      echo "빌드·푸시 완료" ;;
    completed*)
      echo "error: 빌드 실패 (${result#completed })" >&2
      echo "       로그      : gh run view $id --log-failed" >&2
      echo "       다시 빌드 : gh run rerun $id --failed" >&2
      exit 1 ;;
    *)
      echo "error: 결과를 확인하지 못했습니다 (연결 끊김 등). 빌드는 GitHub 에서 계속될 수 있습니다" >&2
      echo "       이어서 보기: gh run watch $id" >&2
      exit 1 ;;
  esac
}

if [ "$LOCAL" != "true" ]; then
  build_on_actions
  exit 0
fi

# --- 이 맥에서 빌드 (LOCAL=true) ---
echo "이 맥에서 빌드합니다: ${VERSION_NUM} (${TARGET})"
# Actions 와 같은 결과가 나오도록 작업 폴더가 아니라 태그의 코드를 빌드한다
if COMMIT=$(git rev-parse --short "v${VERSION_NUM}^{commit}" 2>/dev/null); then
  SRC_DIR=$(mktemp -d)
  trap 'rm -rf "$SRC_DIR"' EXIT
  git archive "v${VERSION_NUM}" | tar -x -C "$SRC_DIR"
  cd "$SRC_DIR"
elif [ "$DRY_RUN" = "true" ]; then
  COMMIT="<v${VERSION_NUM}>"   # make tag 의 dry-run 은 태그를 만들기 전에 여기까지 온다
else
  echo "error: v${VERSION_NUM} 태그가 없습니다. 'git fetch --tags' 로 받거나 태그를 먼저 만드세요" >&2
  exit 1
fi

MAJOR_MINOR=$(echo "$VERSION_NUM" | cut -d. -f1,2)

REGISTRY=${DOCKER_REGISTRY:-docker.io}
USERNAME=${DOCKER_USERNAME:-kenshin579}

build_and_push() {
  local name=$1
  local context=$2
  local build_args=${3:-}
  local image="${REGISTRY}/${USERNAME}/${name}"

  local args=(docker buildx build
    --platform linux/arm64
    ${build_args}
    --tag "${image}:${VERSION_NUM}"
    --tag "${image}:${MAJOR_MINOR}"
    --tag "${image}:latest"
    --push
    "${context}")

  if [ "$DRY_RUN" = "true" ]; then
    echo "[dry-run] ${args[*]}"
    return
  fi

  echo "Building and pushing ${image}..."
  "${args[@]}"

  echo "Successfully pushed ${image}"
}

case $TARGET in
  fe)  build_and_push "ai-chatbot-fe" "./frontend" ;;
  be)  build_and_push "ai-chatbot-be" "./backend" "--build-arg VERSION=${VERSION_NUM} --build-arg COMMIT=${COMMIT}" ;;
  all)
    build_and_push "ai-chatbot-be" "./backend" "--build-arg VERSION=${VERSION_NUM} --build-arg COMMIT=${COMMIT}"
    build_and_push "ai-chatbot-fe" "./frontend"
    ;;
esac
