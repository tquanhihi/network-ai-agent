import operator
from typing import Annotated, TypedDict, Sequence
from langchain_core.messages import BaseMessage

class AgentState(TypedDict):
    # Lưu trữ lịch sử chat và kết quả tool
    messages: Annotated[Sequence[BaseMessage], operator.add]
    
    # (Tương lai) Dùng cho database/vector_store.py
    # retrieved_context: str 
    
    # (Tương lai) Dùng cho network/parsers.py
    # network_errors: list