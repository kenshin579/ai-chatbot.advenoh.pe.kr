# AGENTS.md

AI 코딩 도구(Claude Code, Antigravity, Codex 등)가 이 저장소에서 작업할 때 읽는 규칙이다. `CLAUDE.md`는 이 파일로 가는 심볼릭 링크이니 여기만 고친다.

> **이 파일에는 명령, 규칙, 어디를 볼지만 적는다.** 엔드포인트와 화면의 상세, 바뀐 이력은 적지 않는다. 코드와 그 주석이 원본이다.

## Project Overview

RAG 기반 Q&A 챗봇. 블로그 글과 inspireme 명언·저자를 ChromaDB 에 인덱싱하고, 질문과 관련된 문서를 검색해 답변과 출처를 돌려준다. 백엔드는 FastAPI + LangChain(Python 3.12, uv), 프런트는 Next.js 16(npm)이다.

컬렉션은 `blog_id` 로 나뉘고 ChromaDB collection 이름도 같다.

| blog_id | 원본 |
|---|---|
| `blog-v2` | GitHub `kenshin579/blog-v2.advenoh.pe.kr` 의 `contents/` |
| `investment` | GitHub `kenshin579/investment.advenoh.pe.kr` 의 `contents/` |
| `inspireme` | inspireme-be API (`/api/quotes`, `/api/authors`) |

챗봇 화면은 두 곳이다. 이 저장소의 프런트와 inspireme 사이트의 명언 챗봇이다. 뒤의 것은 `inspire-me.advenoh.pe.kr/chatbot-api/*` 로 이 백엔드를 부른다.

## 어디에 무엇이 있나

| 찾는 것 | 위치 |
|---|---|
| API 라우트 (채팅, 재인덱싱, 피드백, 통계) | `backend/app/api/routes.py` |
| 문서 읽기 → 나누기 → 임베딩 → 저장 → 검색 → 답변 | `backend/app/rag/` |
| 프롬프트 | `backend/app/prompts/templates.py` |
| 설정과 기본값 | `backend/app/config.py`, `backend/.env.example` |
| 질문 로그·피드백 모델과 조회 | `backend/app/db/` |
| DB 스키마 (Liquibase SQL) | `backend/liquibase/` |
| 로그와 지표 | `backend/app/core/logging.py`, `middleware/`, `metrics.py` |
| 채팅·통계 화면, API 호출 | `frontend/src/app/`, `components/`, `lib/api.ts` |

## Common Commands

```bash
make run-fe          # Frontend (3000)
make run-be          # Backend (8080)
make install-dev     # Backend 의존성 (pytest 포함. make test 전에 필요하다)
make test            # Backend pytest
make lint            # Backend ruff
cd frontend && npm run lint   # 프런트는 테스트가 없다

cd backend && uv run pytest tests/test_api.py::TestHealthEndpoint -v   # 단일 테스트 (클래스로 묶여 있다)

make index           # blog-v2 로컬 인덱싱 (이 저장소 옆에 clone 돼 있어야 한다)
make index-invest    # investment
make install-eval && cd backend && uv run python scripts/evaluate.py --blog-id blog-v2 --output result.json   # RAG 평가

make tag patch|minor|major    # 태그 + 릴리스 + 이미지 빌드·푸시 (원격에 영향을 주므로 사람이 실행)
make docker-push fe|be|all    # 최신 태그로 이미지만 다시
```

- 로컬 실행에는 ChromaDB 서버(`localhost:8000`)를 따로 띄워야 한다. MySQL 은 선택이다. `MYSQL_PASSWORD` 가 비어 있으면 로그·피드백을 저장하지 않는다.
- 필수 환경변수는 `OPENAI_API_KEY`. OpenAI 호환 모델 서버(LM Studio 등)를 쓰려면 `LLM_BASE_URL`(필요하면 `LLM_API_KEY`)을 넣고 `OPENAI_MODEL`·`EMBEDDING_MODEL` 을 그 서버의 모델 이름으로 바꾼다. 이때는 `OPENAI_API_KEY` 가 없어도 된다(RAG 평가의 채점은 OpenAI 를 쓰므로 여전히 필요하다). 인덱싱에는 `RAG_INDEX_TOKEN`, inspireme 인덱싱에는 `INSPIREME_API_URL`·`INSPIREME_INTERNAL_TOKEN` 이 더 필요하다.
- PR 을 열면 Actions 가 단위 테스트·타입 검사를 돌려 코멘트로 남긴다.
- `.github` 가 바뀐 PR 은 Actions 가 워크플로 파일을 검사해 코멘트로 남긴다.

## 규칙

### 재인덱싱

- **새 문서를 임시 컬렉션에 모두 넣은 뒤 기존 것과 바꾼다**(`VectorStoreManager.replace_documents`). 읽기나 임베딩이 실패하거나 문서가 0건이면 기존 컬렉션이 남아야 한다. 이 순서를 바꾸지 않는다.
- clone·임베딩·교체 같은 동기 작업은 `run_in_threadpool` 로 돌린다. 이벤트 루프에서 돌리면 `/health` 가 막혀 파드가 재시작된다.
- 적재는 배치(`INDEX_BATCH_SIZE`)로 나눈다. 한 번에 넣으면 ChromaDB 가 메모리 한도를 넘긴다.
- 컬렉션을 추가하려면 `config.py` 의 `blog_collections`, `routes.py` 의 `BLOG_REPOS`(블로그라면), 프런트 `Header.tsx`·`sampleQuestions.ts`, `charts` 저장소 CronJob(`charts/cronjob/ai-chatbot-reindex`)의 `blogIds` 를 함께 고친다.
- 본문을 HTML 로 쓴 blog-v2 글은 `blog_html.py` 가 읽는다. blog-v2 의 `contents/` 구조가 바뀌면 로더도 확인한다.

### inspireme 연동

- `INSPIREME_INTERNAL_TOKEN` 은 inspireme-be 의 `INTERNAL_API_TOKEN` 과 같은 값이어야 한다. API Key(`im_live_…`)를 넣으면 403 이 난다.
- `/api/quotes`, `/api/authors` 응답 형식이 바뀌면 `inspireme_loader.py` 와 그 테스트를 맞춘다.

### 그 밖에

- Python 은 `backend/.python-version`(3.12)을 따른다. chromadb 가 3.14 에서 import 되지 않는다.
- `/metrics` 경로와 지표 이름은 바꾸지 않는다. Prometheus 가 고정 경로로 모으고 이름은 Go 서비스와 맞춰 두었다.
- 프런트는 rewrite 없이 `NEXT_PUBLIC_API_URL` 로 백엔드를 직접 부른다. 이 값은 이미지를 빌드할 때 박힌다.
- `/chat` 은 시맨틱 검색만 한다. `USE_HYBRID_SEARCH` 설정은 있지만 쓰는 곳이 없다.
- **공개 저장소다.** 시크릿과 내부 정보를 넣지 않는다. Liquibase 암호도 `liquibase.properties` 에 적지 말고 `LIQUIBASE_COMMAND_PASSWORD` 로 넘긴다.

## 배포

- 이미지 `kenshin579/ai-chatbot-{be,fe}` 는 GitHub Actions 가 **태그에 들어 있는 코드**로 빌드한다. 작업 폴더의 변경은 들어가지 않는다. 빌드만 실패했으면 태그를 새로 만들지 말고 `gh run rerun <id> --failed` 로 다시 돌린다. `DRY_RUN=true` 는 확인만, `LOCAL=true` 는 이 맥에서 빌드한다.
- 운영 반영은 `charts` 저장소의 `charts/ai-chatbot-{be,fe}/values.yaml` 에서 한다. 운영의 LLM 모델도 여기서 덮어쓰므로 `config.py` 의 기본값과 다를 수 있다. 시크릿은 charts 의 Sealed Secret 에 있다.

## Git Workflow

- main 에 직접 커밋하지 않는다. `feature/`·`fix/`·`docs/` 브랜치 → PR.
- 커밋 메시지는 한국어, `[#이슈] type: 설명` 형식(이슈가 없으면 `type: 설명`).
