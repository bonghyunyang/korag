"""비전 모델과 표 요약을 붙이는 예. LangChain 채팅 모델이면 무엇이든 된다."""

from langchain.chat_models import init_chat_model  # pip install langchain langchain-anthropic 등

from korag import ingest
from korag.integrations import to_documents

model = init_chat_model("<제공사>:<모델 이름>")  # 그림 입력이 되는 모델로 바꾸세요

result = ingest(
    "스캔된_공문.pdf",
    vision=model,  # 검수에서 떨어진 쪽만 그림으로 떠서 다시 읽는다
    llm=model,  # 표마다 검색용 요약을 붙인다
)
docs = to_documents(result.chunks)  # 쓰던 벡터DB에 그대로 넣으면 된다
