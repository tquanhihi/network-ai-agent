import sys
import os

# Kích hoạt tính năng hiển thị màu ANSI trên Windows Terminal/CMD
os.system("")

sys.stdout.reconfigure(encoding='utf-8')

from agent.graph import network_agent
from langchain_core.messages import HumanMessage

# Định nghĩa bảng màu ANSI
class Color:
    RESET = '\033[0m'
    BOLD = '\033[1m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    RED = '\033[91m'
    GRAY = '\033[90m'
    MAGENTA = '\033[95m'

def print_agent(content):
    print(f"\n{Color.MAGENTA}{Color.BOLD}🤖 AGENT{Color.RESET}")
    for line in content.split('\n'):
        print(f"{Color.MAGENTA} ┃ {Color.RESET}{line}")

def print_tool_call(name, args):
    print(f" {Color.YELLOW}┣ 🔧 Gọi Tool:{Color.RESET} {Color.BOLD}{name}{Color.RESET}")
    print(f" {Color.YELLOW}┃ ↳ Tham số:{Color.RESET} {Color.GRAY}{args}{Color.RESET}")

def print_tool_result(content):
    if "THÀNH CÔNG" in content or "thành công" in content.lower():
        color = Color.GREEN
    elif "lỗi" in content.lower() or "failed" in content.lower():
        color = Color.RED
    else:
        color = Color.CYAN
    
    lines = content.strip().split('\n')
    print(f" {color}┣ 📦 Kết quả:{Color.RESET} {lines[0]}")
    if len(lines) > 1:
        for line in lines[1:]:
            print(f" {color}┃ {Color.GRAY}{line}{Color.RESET}")
    print(f" {color}┃{Color.RESET}")

def main():
    print(f"{Color.CYAN}{Color.BOLD}╔{'═'*60}╗{Color.RESET}")
    print(f"{Color.CYAN}{Color.BOLD}║          🚀 NETWORK AI AGENT (POWERED BY LANGGRAPH)        ║{Color.RESET}")
    print(f"{Color.CYAN}{Color.BOLD}╚{'═'*60}╝{Color.RESET}")

    printed_messages = set()
    while True:
        try:
            user_input = input(f"\n{Color.GREEN}{Color.BOLD}👤 BẠN: {Color.RESET}")
        except (KeyboardInterrupt, EOFError):
            print(f"\n{Color.YELLOW}👋 Tạm biệt! Hẹn gặp lại.{Color.RESET}")
            break

        if user_input.lower() in ['quit', 'exit', 'q']:
            break
            
        print(f" {Color.GRAY}↓{Color.RESET}")
        
        inputs = {"messages": [HumanMessage(content=user_input)]}
        is_processing = False

        try:
            for chunk in network_agent.stream(inputs, config={"recursion_limit": 15, "configurable": {"thread_id": "1"}}, stream_mode="values"):
                for idx, message in enumerate(chunk["messages"]):
                    if idx in printed_messages:
                        continue
                    printed_messages.add(idx)
                    
                    if message.type == "ai" and hasattr(message, "tool_calls") and message.tool_calls:
                        if not is_processing:
                            print(f"\n {Color.GRAY}⚙️ HỆ THỐNG ĐANG XỬ LÝ{Color.RESET}")
                            is_processing = True
                        for tc in message.tool_calls:
                            print_tool_call(tc['name'], tc['args'])
                    
                    elif message.type == "tool":
                        print_tool_result(message.content)
                    
                    elif message.type == "ai":
                        is_processing = False
                        if message.content:
                            print_agent(message.content)
                        elif not getattr(message, "tool_calls", []):
                            print(f"\n{Color.RED}{Color.BOLD}🤖 AGENT{Color.RESET}\n{Color.RED} ┃ (AI đang suy nghĩ hoặc gặp lỗi trả về rỗng){Color.RESET}")
                    
        except Exception as e:
            err = str(e)
            if "429" in err or "Too Many Requests" in err:
                print(f"\n{Color.RED}{Color.BOLD}❌ LỖI HỆ THỐNG{Color.RESET}\n{Color.RED} ┃ Rate Limit (429): Vui lòng đợi 15-30 giây rồi thử lại.{Color.RESET}")
            else:
                print(f"\n{Color.RED}{Color.BOLD}❌ LỖI HỆ THỐNG{Color.RESET}\n{Color.RED} ┃ {err}{Color.RESET}")

if __name__ == "__main__":
    main()
