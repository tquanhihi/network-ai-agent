import chromadb
import os
import uuid

# 1. Trỏ đường dẫn lưu Database vào thư mục gốc của dự án
db_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "chroma_data")
chroma_client = chromadb.PersistentClient(path=db_path)

# 2. Tạo một bộ sưu tập (Collection) để chứa dữ liệu mạng
collection = chroma_client.get_or_create_collection(name="network_docs")
memory_collection = chroma_client.get_or_create_collection(name="agent_memory")
_KNOWLEDGE_READY = False

def init_database():
    """Hàm này chỉ chạy 1 lần để đọc file .md và nạp vào Database"""
    data_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "network_topology.md")
    
    if os.path.exists(data_path):
        with open(data_path, "r", encoding="utf-8") as f:
            content = f.read()
            
        # Chia nhỏ tài liệu theo từng dòng (hoặc từng đoạn)
        chunks = [line for line in content.split("\n") if line.strip() and not line.startswith("#")]
        
        # Nạp vào ChromaDB (Nó sẽ tự động mã hóa Text thành Vector)
        for i, chunk in enumerate(chunks):
            collection.upsert(
                documents=[chunk],
                ids=[f"doc_line_{i}"]
            )
        print("✅ Đã nạp tri thức mạng vào ChromaDB thành công!")
    else:
        print("❌ Không tìm thấy file data/network_topology.md")


def ensure_knowledge_initialized():
    global _KNOWLEDGE_READY
    if _KNOWLEDGE_READY:
        return

    if collection.count() == 0:
        init_database()
    _KNOWLEDGE_READY = True

def search_knowledge(query: str, n_results: int = 3) -> str:
    """Hàm tìm kiếm thông tin cho AI"""
    ensure_knowledge_initialized()
    try:
        results = collection.query(
            query_texts=[query],
            n_results=n_results
        )

        docs = results.get("documents", [[]])[0] if results else []
        if docs:
            return "\n".join(docs)
        return "Không tìm thấy thông tin trong Database."
    except Exception as e:
        return f"Lỗi truy vấn Database tri thức: {str(e)}"


def save_memory(content: str) -> str:
    """Lưu thông tin xác thực vào trí nhớ dài hạn."""
    cleaned = content.strip()
    if not cleaned:
        return "Không thể lưu trí nhớ rỗng."

    try:
        memory_collection.add(
            documents=[cleaned],
            ids=[f"mem_{uuid.uuid4().hex}"]
        )
        return "Đã lưu trí nhớ dài hạn thành công."
    except Exception as e:
        return f"Lỗi lưu trí nhớ dài hạn: {str(e)}"


def search_memory(query: str, n_results: int = 5) -> str:
    """Truy xuất dữ liệu từ trí nhớ dài hạn."""
    cleaned_query = query.strip()
    if not cleaned_query:
        return "Không có dữ liệu trí nhớ phù hợp."

    try:
        results = memory_collection.query(
            query_texts=[cleaned_query],
            n_results=n_results
        )
        docs = results.get("documents", [[]])[0] if results else []

        if not docs:
            return "Không có dữ liệu trí nhớ phù hợp."

        return "\n".join(docs)
    except Exception as e:
        return f"Lỗi truy xuất trí nhớ dài hạn: {str(e)}"

# Chạy file này trực tiếp để nạp Database
if __name__ == "__main__":
    init_database()
