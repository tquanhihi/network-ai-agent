
import os
from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode, tools_condition

# Import các file kiến trúc mới của bạn
from agent.state import AgentState
from agent.prompts import SYSTEM_PROMPT

# Import các công cụ
from agent.tools import (
    tool_check_interfaces,
    tool_get_gns3_status,
    tool_push_configuration,
    tool_execute_show_command,
    tool_search_knowledge,
    tool_ping_device,
    tool_initial_provisioning,
    tool_get_active_project_id,
    tool_create_gns3_node,
    tool_list_gns3_templates,
    tool_set_gns3_node_power,
    tool_save_memory,
    tool_search_memory,
    tool_create_gns3_link,
    tool_update_inventory,
    tool_remove_from_inventory,
    tool_get_inventory,
    tool_create_gns3_project,
)

load_dotenv()

def build_llm():
    provider = os.getenv("LLM_PROVIDER", "groq").strip().lower()

    if provider == "groq":
        api_key = os.getenv("GROQ_API_KEY", "").strip()
        if not api_key:
            raise ValueError("Thiếu GROQ_API_KEY cho LLM_PROVIDER=groq")
        return ChatGroq(
            model=os.getenv("GROQ_MODEL", "qwen/qwen3-32b"),
            api_key=api_key,
            temperature=0,
            max_retries=0,
        )

    if provider == "local":
        try:
            from langchain_openai import ChatOpenAI
        except ImportError as exc:
            raise ImportError(
                "Thiếu package 'langchain-openai'. Hãy cài dependency trong requirements.txt."
            ) from exc
        return ChatOpenAI(
            model=os.getenv("LOCAL_MODEL", "qwen3-vl:235b-cloud"),
            api_key=os.getenv("LOCAL_API_KEY", "ollama"),
            base_url=os.getenv("LOCAL_API_BASE", "http://localhost:11434/v1"),
            temperature=0,
            max_retries=0,
        )

    raise ValueError(f"LLM_PROVIDER không hợp lệ: {provider}. Hỗ trợ: groq | local")


# 1. Khởi tạo LLM
llm = build_llm()

tools = [tool_check_interfaces, 
         tool_get_gns3_status, 
         tool_push_configuration, 
         tool_execute_show_command, 
         tool_search_knowledge,
         tool_ping_device,
         tool_initial_provisioning,
         tool_get_active_project_id,
         tool_create_gns3_node,
         tool_list_gns3_templates,
         tool_set_gns3_node_power,
         tool_save_memory,
         tool_search_memory,
         tool_create_gns3_link,
         tool_update_inventory,
         tool_remove_from_inventory,
         tool_get_inventory,
         tool_create_gns3_project]

# Ràng buộc chặt chẽ LLM với danh sách tool này
llm_with_tools = llm.bind_tools(tools)

def chatbot_node(state: AgentState):
    messages = state["messages"]

    # Chặn vòng lặp gọi lại tool khi đã có lỗi kết nối GNS3 rõ ràng
    if messages and isinstance(messages[-1], ToolMessage):
        tool_name = getattr(messages[-1], "name", "")
        tool_content = str(messages[-1].content)
        if tool_name == "tool_get_gns3_status" and "Không thể kết nối GNS3 API" in tool_content:
            return {
                "messages": [
                    AIMessage(
                        content=(
                            "Không kết nối được GNS3 API từ máy chạy agent. "
                            "Vui lòng kiểm tra lại `GNS3_SERVER_URL`, firewall và trạng thái server GNS3, rồi thử lại."
                        )
                    )
                ]
            }
    
    # Ép AI phải đọc Kỷ luật thép trước khi làm việc
    if not isinstance(messages[0], SystemMessage):
        messages = [SystemMessage(content=SYSTEM_PROMPT)] + messages
        
    # Loại bỏ các đoạn hội thoại cũ để tránh đầy bộ nhớ, tăng tốc độ đọc
    from langchain_core.messages import trim_messages
    messages = trim_messages(
        messages,
        max_tokens=20,
        strategy="last",
        token_counter=len,
        include_system=True,
        allow_partial=False
    )
        
    try:
        response = llm_with_tools.invoke(messages)
    except Exception as e:
        err = str(e)
        response = AIMessage(content=f"Lỗi khi gọi LLM: {err}")
    return {"messages": [response]}

# Trạm 2: Nơi thực thi các tool (LangGraph đã làm sẵn ToolNode cho việc này)
tool_node = ToolNode(tools)

# 3. Vẽ Đồ thị (StateGraph)
workflow = StateGraph(AgentState)

# Thêm 2 trạm vào đồ thị
workflow.add_node("agent", chatbot_node)
workflow.add_node("tools", tool_node)

# Vẽ đường đi (Edges)
workflow.add_edge(START, "agent")

# Đường đi có điều kiện: Nếu AI muốn dùng tool -> đi đến 'tools'. Nếu trả lời xong -> 'END'.
workflow.add_conditional_edges(
    "agent",
    tools_condition, # Hàm có sẵn của LangGraph tự động kiểm tra xem AI có gọi tool không
)

# Sau khi chạy tool xong, bắt buộc quay lại 'agent' để AI tóm tắt kết quả
workflow.add_edge("tools", "agent")

from langgraph.checkpoint.memory import MemorySaver

# Biên dịch thành một Agent hoàn chỉnh với bộ nhớ
memory = MemorySaver()
network_agent = workflow.compile(checkpointer=memory)
