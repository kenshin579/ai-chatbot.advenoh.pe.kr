#!/bin/bash
# 태그 + GitHub Release 를 만든 뒤 그 태그로 fe/be 이미지를 빌드·푸시한다(scripts/docker-push.sh).
# DRY_RUN=true 를 주면 새 버전과 이미지 빌드 명령만 보여 주고 아무것도 실행하지 않는다.
set -e

VERSION_TYPE=${1:-minor}
DRY_RUN=${DRY_RUN:-false}
if [ "$DRY_RUN" != "true" ] && [ "$DRY_RUN" != "false" ]; then
  echo "error: DRY_RUN 은 true 또는 false 여야 합니다 (입력: $DRY_RUN)" >&2
  exit 1
fi

# 최신 태그 가져오기
git fetch --tags
LATEST_TAG=$(git describe --tags --abbrev=0 2>/dev/null || echo "v0.0.0")
CURRENT_VERSION=${LATEST_TAG#v}

# 버전 파싱
IFS='.' read -r MAJOR MINOR PATCH <<< "$CURRENT_VERSION"

# 버전 범프
case $VERSION_TYPE in
  major) MAJOR=$((MAJOR + 1)); MINOR=0; PATCH=0 ;;
  minor) MINOR=$((MINOR + 1)); PATCH=0 ;;
  patch) PATCH=$((PATCH + 1)) ;;
  *) echo "Usage: $0 [patch|minor|major]"; exit 1 ;;
esac

NEW_VERSION="v${MAJOR}.${MINOR}.${PATCH}"

echo "Current version: $LATEST_TAG"
echo "New version: $NEW_VERSION"

if [ "$DRY_RUN" = "true" ]; then
  echo "[dry-run] 태그와 GitHub 릴리스를 만들지 않았습니다"
  VERSION="$NEW_VERSION" "$(dirname "$0")/docker-push.sh" all
  exit 0
fi

# Git 태그 생성 및 푸시
git tag -a "$NEW_VERSION" -m "Release $NEW_VERSION"
git push origin "$NEW_VERSION"

# GitHub 릴리스 생성
gh release create "$NEW_VERSION" \
  --title "$NEW_VERSION" \
  --generate-notes

echo "Released: $NEW_VERSION"

# fe/be 동일 버전으로 Docker 이미지 빌드 및 푸시
echo "Building Docker images with version $NEW_VERSION..."
VERSION="$NEW_VERSION" "$(dirname "$0")/docker-push.sh" all
