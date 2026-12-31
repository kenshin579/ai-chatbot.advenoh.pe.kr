# AGENTS.md

AI 코딩 도구(Claude Code, Antigravity, Codex 등)가 이 저장소에서 작업할 때 읽는 규칙이다. `CLAUDE.md`는 이 파일로 가는 심볼릭 링크이니 여기만 고친다.

## Project Overview

RAG(Retrieval-Augmented Generation) 기반 Q&A 챗봇. 블로그 글과 inspireme 명언·저자를 ChromaDB에 인덱싱하고, 질문과 관련된 문서를 검색해 답변과 출처를 돌려준다. Frontend(Next.js)와 Backend(FastAPI)로 구성된 모노레포.

컬렉션은 `blog_id`로 나뉘고, ChromaDB collection 이름도 `blog_id`와 같다.

| blog_id | 내용 | 원본 |
|---|---|---|
| `blog-v2` | IT 블로그 | GitHub `kenshin579/blog-v2.advenoh.pe.kr`의 `contents/` Markdown |
| `investment` | 투자 블로그 | GitHub `kenshin579/investment.advenoh.pe.kr`의 `contents/` Markdown |
| `inspireme` | 명언·저자 | inspireme-be API (`/api/quotes`, `/api/authors`) |

챗봇 화면은 두 곳이다. 이 저장소의 프런트(`ai-chatbot.advenoh.pe.kr`, 헤더에서 세 컬렉션 중 선택)와 inspireme 사이트의 명언 챗봇이다. 후자는 `inspire-me.advenoh.pe.kr/chatbot-api/*`로 이 백엔드를 부르며 `blog_id=inspireme`, `language`(ko/en)를 보낸다.

## Common Commands

```bash
# 개발 서버
make run-fe          # Frontend (Next.js, 포트 3000)
make run-be          # Backend (FastAPI, 포트 8080)
make run-all         # Frontend + Backend 동시 실행

# 의존성 설치
make install         # Backend (uv sync)
make install-dev     # Backend dev 의존성 포함 (pytest)
make install-eval    # RAG 평가용 ragas 포함
cd frontend && npm install

# 테스트 & 린트 (pytest 는 dev 의존성이라 make install-dev 를 먼저 해야 한다)
make test            # Backend pytest
make lint            # Backend ruff
cd frontend && npm run lint   # Frontend eslint (프런트 테스트는 없다)

# 단일 테스트 (테스트는 클래스로 묶여 있다)
cd backend && uv run pytest tests/test_api.py::TestHealthEndpoint -v
cd backend && uv run pytest tests/test_api.py::TestHealthEndpoint::test_health_returns_ok -v

# 로컬 인덱싱 (blog-v2·investment 저장소가 이 저장소의 형제 디렉터리에 clone 돼 있어야 한다)
make index           # blog-v2
make index-invest    # investment

# RAG 평가
cd backend && uv run python scripts/evaluate.py --blog-id blog-v2 --output result.json

# 릴리스 (원격에 영향을 주므로 사람이 실행)
make tag patch|minor|major    # 태그 push + GitHub Release 생성 + arm64 이미지 fe/be 빌드·푸시
make docker-push fe|be|all    # arm64 이미지만 빌드·푸시 (최신 태그 버전으로)
# 둘 다 DRY_RUN=true 를 붙이면 확인만 한다. LOCAL=true 면 이 맥에서 빌드한다(GitHub 장애 때)
```

PR 을 열면 Actions 가 단위 테스트·타입 검사를 돌려 코멘트로 남긴다(통합 테스트는 로컬에서). 바뀐 쪽(백엔드·프런트)만 돌고, 호출 파일은 `.github/workflows/pr-test.yml`이다. `claude-review.yml` 은 Claude 가 PR 을 읽고 critical 문제만 코드 줄에 댓글로 단다.

로컬 실행에는 ChromaDB 서버(`localhost:8000`)가 필요하다. Makefile에 띄우는 타깃은 없다. MySQL은 선택이다. `MYSQL_PASSWORD`가 비어 있으면 DB 연결을 건너뛰고, 쿼리 로그·피드백은 저장하지 않으며 `/admin/stats`는 빈 값을 돌려준다.

## Architecture

### Frontend (`frontend/`)
- **Next.js 16** App Router, React 19, TypeScript strict mode, npm
- **UI**: shadcn/ui (Radix UI) + Tailwind CSS 4
- `src/app/page.tsx` → `ChatWindow` (채팅), `src/app/admin/page.tsx` → 통계 대시보드 (`/admin/stats`)
- `src/lib/BlogContext.tsx` → 선택된 `blog_id` 상태, `src/components/Header.tsx` → 컬렉션 선택
- `src/constants/sampleQuestions.ts` → 컬렉션별 예시 질문 카드
- `src/lib/api.ts` → `sendChat`, 피드백, 통계 API 호출. rewrite 프록시 없이 `NEXT_PUBLIC_API_URL`(기본 `http://localhost:8080`)로 백엔드를 직접 부른다. Docker 빌드 기본값은 `https://ai-chatbot.advenoh.pe.kr`이고 빌드 시점에 박힌다.
- `next.config.ts`: `output: "standalone"`
- Path alias: `@/*` → `./src/*`

### Backend (`backend/`)
- **FastAPI** + **LangChain** + **ChromaDB** + **OpenAI**, SQLAlchemy async + aiomysql (MySQL)
- Package manager: **uv**, Python 3.12+. 로컬과 PR 검사는 `backend/.python-version`(운영 이미지와 같은 3.12)을 따른다. chromadb가 Python 3.14에서 import 되지 않는다.

#### API Endpoints (`app/api/routes.py`)
- `POST /chat` — `question` + `blog_id` + `chat_history` + `language` → 답변 + 출처 + `message_id`. 쿼리 로그를 `query_logs`에 남긴다.
- `POST /index/{blog_id}` — 컬렉션을 지우고 다시 적재 (Bearer `RAG_INDEX_TOKEN` 인증)
- `POST /feedback` — `message_id`별 👍/👎를 `feedbacks`에 저장하고, `LANGSMITH_API_KEY`가 있으면 LangSmith에도 보낸다
- `GET /admin/stats` — 일별 질문 수, 많이 나온 질문, 피드백 비율, 평균 응답 시간, 검색 실패율 (인증 없음)
- `GET /health` — 헬스체크 (k8s liveness·readiness가 쓴다)
- `GET /metrics` — Prometheus 지표 (`app/metrics.py`, 라우터가 아니라 `main.py`에서 앱에 직접 등록)

#### RAG Pipeline (`app/rag/`)
1. `document_loader.py` — Markdown 파일 로드, YAML frontmatter 파싱
   - 본문을 HTML로 쓴 글(`index.md`에 `<!-- blog html -->`가 있고 같은 폴더에 `blog.html`이 있는 글)은 `blog_html.py`가 `blog.html`을 마크다운 모양의 글자로 바꿔 마커 자리에 넣는다. 표나 설명을 스크립트가 그리는 글이 많아 `<script>` 안의 한글 문자열도 읽는다
2. `inspireme_loader.py` — inspireme-be의 `/api/quotes`, `/api/authors`(ko/en)를 페이지 단위로 읽어 Document로 만든다
3. `chunker.py` — RecursiveCharacterTextSplitter (Markdown 구분자 기반)
4. `embedder.py` — OpenAI `text-embedding-3-small`
5. `vector_store.py` — ChromaDB HttpClient (`blog_id`별 collection)
6. `retriever.py` — 시맨틱 검색, BM25 하이브리드 검색기
7. `chain.py` — LangChain RAG chain (대화 이력으로 질문 재구성). `blog_id=inspireme`이면 명언 추천 프롬프트를 쓰고 `language=en`이면 영어 프롬프트로 바꾼다. 프롬프트는 `app/prompts/templates.py`.

`USE_HYBRID_SEARCH` 설정과 `create_hybrid_retriever`는 있지만 지금은 어디서도 쓰지 않는다. `/chat`은 항상 시맨틱 검색만 한다.

#### 재인덱싱 (`POST /index/{blog_id}`)
- blog-v2·investment는 `routes.py`의 `BLOG_REPOS` 저장소를 임시 디렉터리에 `git clone --depth 1` 해서 `contents/`를 읽는다. inspireme는 `inspireme_loader`로 API를 읽는다.
- 새 문서를 임시 컬렉션 `<blog_id>-next`에 모두 적재한 뒤, 기존 컬렉션을 지우고 임시 컬렉션의 이름을 `blog_id`로 바꾼다(`VectorStoreManager.replace_documents`). 문서 읽기나 임베딩이 실패하거나 읽은 문서가 0건이면 기존 컬렉션이 그대로 남고 요청은 5xx로 끝난다. 실패하면 임시 컬렉션을 지우고, 그래도 남은 것은 다음 실행이 시작할 때 지운다. 기존 컬렉션을 지운 뒤 이름 바꾸기만 실패했으면 새 문서는 `<blog_id>-next`에 남아 있다.
- `scripts/index_documents.py --reindex`도 같은 방식이다. `--reindex` 없이 돌리면 기존 컬렉션에 더한다.
- clone·임베딩 적재·컬렉션 교체는 동기 호출이라 `run_in_threadpool`로 돌린다. 이벤트 루프에서 직접 돌리면 `/health`가 막혀 liveness에 재시작된다(#42).
- 적재는 500개 배치로 나눈다. 한 번에 넣으면 ChromaDB가 OOMKilled 된다(#46).
- 운영에서는 `charts` 저장소의 `charts/cronjob/ai-chatbot-reindex` CronJob이 매주 일요일 03:00(KST)에 세 컬렉션을 차례로 호출한다. `backend/scripts/cron_reindex.sh`는 수동 테스트용이다.
- 컬렉션을 추가하려면 `config.py`의 `blog_collections`, `routes.py`의 `BLOG_REPOS`(블로그라면), 프런트 `Header.tsx`·`sampleQuestions.ts`, charts CronJob의 `blogIds`를 함께 고친다.

#### inspireme 연동
- inspireme-be의 `/api/*`는 `X-Internal-Token` 헤더가 없으면 403을 준다. `INSPIREME_INTERNAL_TOKEN`은 inspireme-be의 `INTERNAL_API_TOKEN`과 같은 값이어야 한다. inspireme API Key(`im_live_…`)를 넣으면 403이 난다.
- inspireme의 `/api/quotes`, `/api/authors` 응답 형식이 바뀌면 `inspireme_loader.py`와 `tests/test_inspireme_loader.py`를 맞춘다.

#### DB (`app/db/`, `liquibase/`)
- 테이블은 `query_logs`, `feedbacks` 두 개다. 모델은 `app/db/models.py`, 조회·저장은 `app/db/repository.py`.
- 스키마는 `backend/liquibase/`의 SQL changelog(`changes/YYYY-MM/N-*.sql`)가 관리한다. 운영에서는 charts의 PreSync Job이 적용한다. 로컬에서 직접 돌릴 때는 `liquibase.properties`에 암호를 적지 말고 `LIQUIBASE_COMMAND_PASSWORD`로 넘긴다(공개 저장소다).

#### 관측
- 로깅: `app/core/logging.py`의 JSON 로거, `app/middleware/request_logging.py`의 요청 로그
- 지표: `/metrics`의 이름은 Go 서비스와 맞춰 두었다(`http_requests_total` 등). Prometheus가 `/metrics` 경로로 고정 수집하므로 경로를 바꾸지 않는다.

### Configuration (`backend/app/config.py`)
- Pydantic Settings + `.env` 파일, `@lru_cache` 싱글톤
- `.env.example`을 복사해 쓴다. 필수는 `OPENAI_API_KEY`. 인덱싱하려면 `RAG_INDEX_TOKEN`, inspireme 인덱싱에는 `INSPIREME_API_URL`·`INSPIREME_INTERNAL_TOKEN`이 더 필요하다. MySQL은 `MYSQL_HOST/PORT/DATABASE/USER/PASSWORD`.
- LLM 기본값은 `gpt-4.1-nano`인데 운영은 charts values에서 `gpt-4o-mini`로 덮어쓴다.

## 배포

- 이미지: `kenshin579/ai-chatbot-be`, `kenshin579/ai-chatbot-fe` (Docker Hub)
- 운영 배포는 `charts` 저장소에서 `charts/ai-chatbot-{be,fe}/values.yaml`의 `name_tag`를 올리고 `release` 브랜치에 반영하면 ArgoCD가 sync한다. ChromaDB도 같은 클러스터의 `charts/chromadb`로 뜬다.
- 시크릿(OpenAI·LangSmith 키, 인덱싱 토큰, inspireme 내부 토큰, MySQL 계정)은 charts의 Sealed Secret(`ai-chatbot-be-sealed`)에 있다. 평문을 이 저장소에 남기지 않는다.
- 이미지는 GitHub Actions(`.github/workflows/build-image.yml`, arm64 러너)가 **태그에 들어 있는 코드**로 빌드하고, `make docker-push`(`make tag`가 이어서 부른다)는 빌드를 요청한 뒤 끝날 때까지 기다린다. 작업 폴더의 변경은 이미지에 들어가지 않는다. 빌드만 실패했으면 태그를 새로 만들지 말고 `gh run rerun <id> --failed`로 다시 돌린다. 공개 저장소라 Actions 사용량이 무료여서 다른 앱처럼 사용액을 보고 이 맥으로 넘기지 않는다. 워크플로가 생기기 전의 태그(v0.8.6 이하)는 `LOCAL=true`로만 빌드할 수 있다.

## Git Workflow

**NEVER commit directly to main/master branch.** Always use feature branches.

```bash
git checkout main && git pull origin main
git checkout -b feature/{issue-number}-{name}   # 새 기능
git checkout -b fix/{issue-number}-{name}       # 버그 수정 (hotfix 포함)
git checkout -b docs/{name}                     # 문서만 바꿀 때
```

- 커밋 메시지는 한국어, `[#이슈] type: 설명` 형식 (이슈가 없으면 `type: 설명`)
- PR 생성 후 merge (직접 push 금지). hotfix도 `fix/` 브랜치 → PR → merge
