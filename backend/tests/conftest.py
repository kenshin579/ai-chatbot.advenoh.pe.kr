import os

# OpenAI 클라이언트는 키가 없으면 만들 때 바로 실패한다. 테스트는 OpenAI 를 부르지 않으므로
# 키가 없는 환경(GitHub Actions)에서도 돌도록 가짜 값을 기본으로 둔다.
os.environ.setdefault("OPENAI_API_KEY", "test")
