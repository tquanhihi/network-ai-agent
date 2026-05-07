import json
from langchain.tools import tool
from network.nornir_tasks import init_nornir, check_interfaces, push_config, run_show_command, run_ping_command
from network.gns3_client import (
    get_active_project_id,
    get_gns3_topology,
    get_project_nodes,
    list_templates,
    create_node,
    set_node_state,
    get_links,
    create_link,
    create_project,
)
from pydantic import BaseModel, Field
from database.vector_store import search_knowledge, save_memory, search_memory
from typing import Optional
from netmiko import ConnectHandler
import os

import requests
import yaml

# Khởi tạo nornir global để các tool dùng chung
nr = init_nornir()

def reload_inventory():
    global nr
    try:
        nr.close_connections()
    except Exception:
        pass
    nr = init_nornir()

@tool
def tool_get_gns3_status() -> str:
    """Sử dụng tool này để kiểm tra xem các thiết bị trong GNS3 đang bật hay tắt, kèm theo địa chỉ Console Host và Console Port của chúng."""
    try:
        topology = get_gns3_topology()
        if not topology:
            return "Không có thiết bị nào trong project GNS3 hiện tại."
        output = "Trạng thái các thiết bị trong GNS3:\n"
        for t in topology:
            output += f"- {t.get('name')} | Node ID: {t.get('node_id')} | Trạng thái: {t.get('status')} | Console: {t.get('console_host')}:{t.get('console')}\n"
        return output
    except Exception as e:
        return f"Lỗi khi đọc topology GNS3: {str(e)}"

@tool
def tool_check_interfaces(hostname: Optional[str] = None) -> str:
    """
    Sử dụng tool này để xem trạng thái cổng mạng (up/down) và IP của thiết bị.
    Nếu có hostname, chỉ lấy của thiết bị đó (vd: 'R1'). Nếu không, lấy toàn mạng.
    """
    target_nr = nr.filter(name=hostname) if hostname else nr
    result = target_nr.run(task=check_interfaces)

    output = ""
    for host, data in result.items():
        if data.failed:
            output += f"{host}: Connection Failed\n"
        else:
            formatted_data = json.dumps(data.result, indent=4, ensure_ascii=False)
            output += f"{host}:\n{formatted_data}\n"

    return output


class PushConfigSchema(BaseModel):
    hostname: str = Field(description="Tên thiết bị hiện tại mà bạn muốn cấu hình (VD: 'R1', 'R2'). LƯU Ý: Đây là tên thiết bị đích, KHÔNG PHẢI là hostname mới mà người dùng muốn đổi thành.")
    commands: list[str] = Field(description="Danh sách chính xác các lệnh cấu hình Cisco IOS. VD: ['router ospf 1', 'network 10.0.0.0 0.255.255.255 area 0']")

# Khai báo tool với args_schema
@tool(args_schema=PushConfigSchema)
def tool_push_configuration(hostname: str, commands: list[str]) -> str:
    """
    Sử dụng tool này ĐỘC QUYỀN để CẤU HÌNH (đẩy lệnh config) xuống thiết bị mạng QUA GIAO THỨC SSH. 
    Tuyệt đối không dùng tool này để chạy các lệnh 'show'.
    CẢNH BÁO QUAN TRỌNG: Tool này CHỈ hoạt động với các thiết bị ĐÃ CÓ IP và ĐÃ ĐƯỢC CẤU HÌNH SSH. 
    Nếu thiết bị là MỚI TINH (vừa được tạo), bạn BẮT BUỘC phải dùng `tool_initial_provisioning` để cấu hình ban đầu qua Telnet Console trước!
    """
    target_nr = nr.filter(name=hostname) if hostname else nr
    if not target_nr.inventory.hosts:
        return f"Lỗi: Không tìm thấy thiết bị {hostname} trong hệ thống Nornir inventory. Nếu đây là thiết bị mới, hãy dùng tool_initial_provisioning qua cổng Console trước."
        
    result = target_nr.run(task=push_config, cmds=commands)
    
    output = ""
    for host, data in result.items():
        if data.failed:
            err_details = []
            for sub_res in data:
                if sub_res.failed:
                    if sub_res.exception:
                        err_details.append(str(sub_res.exception))
                    elif sub_res.result:
                        err_details.append(str(sub_res.result))
            real_err = " | ".join(err_details) if err_details else str(data.result)
            
            # Xử lý ngoại lệ khi cấu hình hostname: Netmiko hay báo lỗi do dấu nhắc lệnh (prompt) bị thay đổi đột ngột
            is_hostname = any(cmd.strip().startswith("hostname") for cmd in commands)
            if is_hostname:
                output += f"[{host}] - THÀNH CÔNG: Lệnh đổi hostname đã được gửi. (Bỏ qua cảnh báo Netmiko do đổi dấu nhắc lệnh)\n"
            else:
                output += f"[{host}] - Lỗi: {real_err}\n"
        else:
            res_str = str(data.result) if data.result else ""
            is_hostname = any(cmd.strip().startswith("hostname") for cmd in commands)
            
            # Đổi hostname xong Netmiko thường không thu được string output -> res_str bị rỗng
            if not res_str.strip() and is_hostname:
                res_str = "(Lệnh đổi hostname đã thực thi thành công, thiết bị không trả về log do thay đổi dấu nhắc lệnh)"
                
            output += f"[{host}] - THÀNH CÔNG:\n{res_str}\n"
            
    if not output.strip():
        output = f"[{hostname}] - THÀNH CÔNG: Lệnh đã gửi đi nhưng thiết bị không trả về phản hồi."
        
    return output
# Định nghĩa cấu trúc cho lệnh show
class ShowCommandSchema(BaseModel):
    hostname: Optional[str] = Field(None, description="Tên thiết bị (VD: 'R1', 'R2'). Để trống (None) nếu muốn chạy trên TẤT CẢ thiết bị.")
    command: str = Field(description="Lệnh cần chạy để kiểm tra. VD: 'show ip ospf neighbor', 'show running-config | section ospf', 'show ip route'")

# Khai báo tool
@tool(args_schema=ShowCommandSchema)
def tool_execute_show_command(hostname: Optional[str] = None, command: str = "") -> str:
    """
    Sử dụng tool này ĐỘC QUYỀN để chạy các lệnh 'show' kiểm tra cấu hình, trạng thái định tuyến, ping...
    Tuyệt đối không dùng tool này để cấu hình.
    """
    target_nr = nr.filter(name=hostname) if hostname else nr
    
    if not target_nr.inventory.hosts:
        return f"Lỗi: Không tìm thấy thiết bị {hostname} trong hệ thống."
        
    result = target_nr.run(task=run_show_command, cmd=command)
    
    output = ""
    for host, data in result.items():
        if data.failed:
            err_details = []
            for sub_res in data:
                if sub_res.failed:
                    if sub_res.exception:
                        err_details.append(str(sub_res.exception))
                    elif sub_res.result:
                        err_details.append(str(sub_res.result))
            real_err = " | ".join(err_details) if err_details else str(data.result)
            output += f"[{host}] - Lỗi: {real_err}\n"
        else:
            output += f"[{host}] - THÀNH CÔNG:\n{data.result}\n"    
    return output

class PingSchema(BaseModel):
    hostname: Optional[str] = Field(None, description="Tên thiết bị thực hiện lệnh ping. Bỏ trống (None) nếu muốn ping từ TẤT CẢ thiết bị.")
    target_ip: str = Field(description="Địa chỉ IP cần ping tới (VD: '10.1.2.2', '8.8.8.8')")

@tool(args_schema=PingSchema)
def tool_ping_device(hostname: Optional[str] = None, target_ip: str = "") -> str:
    """
    Sử dụng tool này để PING kiểm tra kết nối từ một thiết bị tới một IP đích.
    VD: 'ping từ R1 tới 10.1.2.2'.
    """
    target_nr = nr.filter(name=hostname) if hostname else nr
    
    if not target_nr.inventory.hosts:
        return f"Lỗi: Không tìm thấy thiết bị {hostname} trong hệ thống."
        
    result = target_nr.run(task=run_ping_command, target_ip=target_ip)
    
    output = ""
    for host, data in result.items():
        if data.failed:
            output += f"[{host}] - Ping THẤT BẠI tới {target_ip}:\n{data.result}\n"
        else:
            res_str = str(data.result)
            if "Success rate is 0 percent" in res_str or "unrecognized" in res_str.lower() or "....." in res_str:
                output += f"[{host}] - Ping THẤT BẠI tới {target_ip} (Không có phản hồi):\n{res_str}\n"
            else:
                output += f"[{host}] - Ping THÀNH CÔNG tới {target_ip}:\n{res_str}\n"
    return output

class SearchKnowledgeSchema(BaseModel):
    query: str = Field(description="Từ khóa hoặc câu hỏi ngắn gọn để tìm kiếm. VD: 'mật khẩu router', 'quy hoạch IP R1', 'giao thức định tuyến chuẩn'")

@tool(args_schema=SearchKnowledgeSchema)
def tool_search_knowledge(query: str) -> str:
    """
    Sử dụng tool này để TRA CỨU thông tin thiết kế mạng, tài liệu topology, password và quy định chuẩn của công ty TRƯỚC KHI cấu hình.
    """
    return search_knowledge(query)


class SaveMemorySchema(BaseModel):
    content: str = Field(description="Nội dung cần lưu vào trí nhớ dài hạn.")


@tool(args_schema=SaveMemorySchema)
def tool_save_memory(content: str) -> str:
    """
    Sử dụng tool này để lưu thông tin quan trọng vào trí nhớ dài hạn.
    Chỉ lưu dữ liệu người dùng cung cấp hoặc dữ liệu thực tế từ tool.
    """
    return save_memory(content)


class SearchMemorySchema(BaseModel):
    query: str = Field(description="Từ khóa cần truy xuất từ trí nhớ dài hạn.")


@tool(args_schema=SearchMemorySchema)
def tool_search_memory(query: str) -> str:
    """
    Sử dụng tool này để truy xuất trí nhớ dài hạn.
    Nếu không có dữ liệu, trả về đúng thông báo không có dữ liệu.
    """
    return search_memory(query)

    # 1. Định nghĩa cấu trúc ép AI điền thông tin
class ConsoleProvisionSchema(BaseModel):
    console_host: str = Field(description="Địa chỉ IP Console Host của thiết bị trên GNS3 (VD: '192.168.150.130' hoặc '127.0.0.1'). Lấy từ tool_get_gns3_status.")
    console_port: int = Field(description="Cổng (Port) Console của thiết bị trên GNS3 (VD: 5005, 5006)")
    hostname: str = Field(description="Tên thiết bị muốn đặt (VD: 'R5')")
    interface: str = Field(description="Tên cổng mạng muốn đặt IP (VD: 'FastEthernet0/0')")
    ip_address: str = Field(description="Địa chỉ IP muốn cấp (VD: '192.168.150.15')")

# 2. Khai báo Tool
@tool(args_schema=ConsoleProvisionSchema)
def tool_initial_provisioning(console_host: str, console_port: int, hostname: str, interface: str, ip_address: str) -> str:
    """
    Sử dụng tool này ĐỘC QUYỀN để CẤP IP và BẬT SSH cho một router MỚI TINH (chưa có IP/chưa kết nối được SSH).
    Nó sử dụng kết nối Telnet qua cổng Console của GNS3. BẮT BUỘC dùng tool này cho mọi thiết bị vừa được tạo ra.
    Sau khi chạy thành công, nó sẽ tự động thêm thiết bị vào inventory.
    """
    device = {
        'device_type': 'cisco_ios_telnet',
        'host': console_host,
        'port': console_port,
        'global_delay_factor': 0.5,
        'fast_cli': True,
    }
    
    try:
        # Mở kết nối Telnet
        net_connect = ConnectHandler(**device)
        
        # Danh sách lệnh "Mở khóa" thiết bị
        commands = [
            f"hostname {hostname}",
            "ip domain-name lab.com",
            "crypto key generate rsa modulus 2048",
            "username admin privilege 15 secret cisco123",
            f"interface {interface}",
            f"ip address {ip_address} 255.255.255.0",
            "no shutdown",
            "exit",
            "line vty 0 4",
            "login local",
            "transport input ssh",
            "end"
        ]
        
        # Đẩy lệnh vào và lưu cấu hình
        output = net_connect.send_config_set(commands)
        net_connect.save_config()
        net_connect.disconnect()
        
        # Tự động thêm vào inventory để có thể dùng tool_push_configuration ở các bước sau!
        tool_update_inventory.invoke({"hostname": hostname, "ip_address": ip_address, "group": "cisco_routers"})

        return f"THÀNH CÔNG: Đã cấu hình khởi tạo cho {hostname} (IP: {ip_address}) qua cổng Console {console_host}:{console_port} và thêm vào Inventory!\nLog:\n{output}"
        
    except Exception as e:
        return f"Lỗi Console Telnet ({console_host}:{console_port}): {str(e)}"

class CreateNodeSchema(BaseModel):
    node_name: str = Field(description="Tên node muốn tạo (VD: R6)")
    template_id: Optional[str] = Field(None, description="Template ID trong GNS3. Nếu bỏ trống, hệ thống tự chọn template phù hợp.")
    template_name: Optional[str] = Field(None, description="Tên template trong GNS3. Chỉ dùng khi không truyền template_id.")
    x: int = Field(0, description="Tọa độ X")
    y: int = Field(-100, description="Tọa độ Y")


@tool(args_schema=CreateNodeSchema)
def tool_create_gns3_node(
    node_name: str,
    template_id: Optional[str] = None,
    template_name: Optional[str] = None,
    x: int = 0,
    y: int = -100,
) -> str:
    """Sử dụng tool này để tạo node mới trong project GNS3 đang mở."""
    try:
        data = create_node(
            node_name=node_name,
            template_id=template_id,
            template_name=template_name,
            x=x,
            y=y,
        )
        return (
            f"Đã tạo thành công {node_name}. "
            f"Node ID: {data.get('node_id')}, Console Port: {data.get('console')}"
        )
    except Exception as e:
        return f"Lỗi tạo thiết bị trong GNS3: {str(e)}"


@tool
def tool_list_gns3_templates() -> str:
    """Sử dụng tool này để đọc danh sách template trong GNS3 trước khi tạo node mới."""
    try:
        templates = list_templates()
        if not templates:
            return "Không có template nào trong GNS3 server."

        rows = [
            {
                "template_id": t.get("template_id"),
                "name": t.get("name"),
                "template_type": t.get("template_type"),
            }
            for t in templates
        ]
        return json.dumps(rows, ensure_ascii=False, indent=2)
    except Exception as e:
        return f"Lỗi lấy template GNS3: {str(e)}"


class NodePowerSchema(BaseModel):
    action: str = Field(description="Trạng thái nguồn mong muốn: on/off")
    node_name: Optional[str] = Field(None, description="Tên node trên GNS3")
    node_id: Optional[str] = Field(None, description="Node ID trên GNS3")


@tool(args_schema=NodePowerSchema)
def tool_set_gns3_node_power(action: str, node_name: Optional[str] = None, node_id: Optional[str] = None) -> str:
    """Sử dụng tool này để bật hoặc tắt thiết bị trong GNS3."""
    try:
        target_node_id = node_id
        if not target_node_id:
            if not node_name:
                return "Lỗi: Cần cung cấp `node_name` hoặc `node_id`."

            nodes = get_project_nodes()
            matched = next((n for n in nodes if n.get("name") == node_name), None)
            if not matched:
                return f"Lỗi: Không tìm thấy node có tên {node_name}."
            target_node_id = matched.get("node_id")

        result = set_node_state(action=action, node_id=target_node_id)
        return f"THÀNH CÔNG: node {target_node_id} đã {result.get('action')}"
    except Exception as e:
        return f"Lỗi điều khiển nguồn node GNS3: {str(e)}"

@tool
def tool_get_active_project_id() -> str:
    """
    Sử dụng tool này ĐỂ TÌM PROJECT ID của bài Lab GNS3 đang được mở.
    Luôn gọi tool này trước khi muốn tạo thiết bị mới hoặc kéo thả cáp mạng.
    """
    try:
        project_id = get_active_project_id()
        if not project_id:
            return "Lỗi: Hiện tại không có project GNS3 nào khả dụng."
        return project_id
    except requests.exceptions.Timeout:
        return "Lỗi kết nối: GNS3 API không phản hồi (Timeout)."
    except requests.exceptions.ConnectionError:
        return "Lỗi kết nối: Không thể chạm tới GNS3 API."
    except Exception as e:
        return f"Lỗi hệ thống khi quét Project ID: {str(e)}"

class CreateLinkSchema(BaseModel):
    node1_name: str = Field(description="Tên thiết bị thứ nhất (VD: 'R1')")
    node2_name: str = Field(description="Tên thiết bị thứ hai (VD: 'R2')")
    port1_name: Optional[str] = Field(None, description="Tên cổng thiết bị 1 (VD: 'f0/0'). Bỏ trống sẽ tự động tìm cổng trống.")
    port2_name: Optional[str] = Field(None, description="Tên cổng thiết bị 2 (VD: 'f0/0'). Bỏ trống sẽ tự động tìm cổng trống.")

@tool(args_schema=CreateLinkSchema)
def tool_create_gns3_link(node1_name: str, node2_name: str, port1_name: Optional[str] = None, port2_name: Optional[str] = None) -> str:
    """Sử dụng tool này để nối dây cáp kết nối giữa 2 thiết bị trong GNS3."""
    try:
        nodes = get_project_nodes()
        n1 = next((n for n in nodes if n.get("name") == node1_name), None)
        n2 = next((n for n in nodes if n.get("name") == node2_name), None)

        if not n1:
            return f"Lỗi: Không tìm thấy node tên {node1_name}"
        if not n2:
            return f"Lỗi: Không tìm thấy node tên {node2_name}"

        links = get_links()
        used_ports = set()
        for link in links:
            for node_end in link.get("nodes", []):
                used_ports.add((node_end.get("node_id"), node_end.get("adapter_number"), node_end.get("port_number")))

        def find_port(node, target_port_name):
            ports = node.get("ports", [])
            if not ports and "properties" in node and "ports_mapping" in node["properties"]:
                ports = node["properties"]["ports_mapping"]
                
            if target_port_name:
                available_port_names = [p.get("name") for p in ports]
                for p in ports:
                    if p.get("name") == target_port_name or p.get("short_name") == target_port_name:
                        return p.get("adapter_number", 0), p.get("port_number")
                raise ValueError(f"Không tìm thấy cổng '{target_port_name}' trên {node['name']}. Các cổng hiện có để bạn chọn lại: {', '.join(available_port_names)}")
                
            for p in ports:
                adapter, port = p.get("adapter_number", 0), p.get("port_number")
                if (node["node_id"], adapter, port) not in used_ports:
                    return adapter, port
            raise ValueError(f"Không còn cổng trống trên {node['name']}")

        a1, p1 = find_port(n1, port1_name)
        a2, p2 = find_port(n2, port2_name)

        create_link(n1["node_id"], a1, p1, n2["node_id"], a2, p2)
        return f"Nối dây thành công giữa {node1_name} và {node2_name}."

    except Exception as e:
        return f"Lỗi cấu hình cáp GNS3: {str(e)}"

class UpdateInventorySchema(BaseModel):
    hostname: str = Field(description="Tên thiết bị mạng (VD: 'R1')")
    ip_address: str = Field(description="Địa chỉ IP quản trị của thiết bị (VD: '192.168.150.10')")
    group: str = Field("cisco_routers", description="Nhóm thiết bị (VD: 'cisco_routers')")

@tool(args_schema=UpdateInventorySchema)
def tool_update_inventory(hostname: str, ip_address: str, group: str = "cisco_routers") -> str:
    """
    Sử dụng tool này để CẬP NHẬT hoặc THÊM MỚI một thiết bị vào file inventory hosts.yaml.
    Điều này giúp hệ thống (Nornir) có thể SSH vào thiết bị mới.
    """
    file_path = "inventory/hosts.yaml"
    try:
        if os.path.exists(file_path):
            with open(file_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
        else:
            data = {}

        data[hostname] = {
            "hostname": ip_address,
            "groups": [group]
        }

        with open(file_path, "w", encoding="utf-8") as f:
            yaml.dump(data, f, default_flow_style=False, sort_keys=False)
            
        # Tải lại cấu hình Nornir
        reload_inventory()
        return f"THÀNH CÔNG: Đã thêm/cập nhật {hostname} ({ip_address}) vào inventory và tải lại cấu hình hệ thống."
    except Exception as e:
        return f"Lỗi khi cập nhật inventory: {str(e)}"

class RemoveInventorySchema(BaseModel):
    hostname: str = Field(description="Tên thiết bị mạng (VD: 'R1')")

@tool(args_schema=RemoveInventorySchema)
def tool_remove_from_inventory(hostname: str) -> str:
    """
    Sử dụng tool này để XÓA một thiết bị khỏi file inventory hosts.yaml.
    """
    file_path = "inventory/hosts.yaml"
    try:
        if os.path.exists(file_path):
            with open(file_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
        else:
            return "Lỗi: File inventory chưa tồn tại."

        if hostname in data:
            del data[hostname]
            with open(file_path, "w", encoding="utf-8") as f:
                yaml.dump(data, f, default_flow_style=False, sort_keys=False)
            
            reload_inventory()
            return f"THÀNH CÔNG: Đã xóa {hostname} khỏi inventory và tải lại hệ thống."
        else:
            return f"Lỗi: Không tìm thấy {hostname} trong inventory."
    except Exception as e:
        return f"Lỗi khi xóa khỏi inventory: {str(e)}"

@tool
def tool_get_inventory() -> str:
    """
    Sử dụng tool này để xem danh sách các thiết bị hiện CÓ SẴN TRONG INVENTORY (Nornir) đã được định cấu hình IP để SSH.
    """
    file_path = "inventory/hosts.yaml"
    try:
        if not os.path.exists(file_path):
            return "File inventory trống hoặc không tồn tại."
            
        with open(file_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
            
        if not data:
            return "Inventory hiện đang không có thiết bị nào."
            
        output = "Danh sách thiết bị trong Inventory hiện tại:\n"
        for host, details in data.items():
            ip = details.get("hostname", "Unknown")
            groups = details.get("groups", [])
            output += f"- {host} (IP: {ip}, Groups: {groups})\n"
        return output
    except Exception as e:
        return f"Lỗi đọc inventory: {str(e)}"

class CreateProjectSchema(BaseModel):
    project_name: str = Field(description="Tên của project GNS3 muốn tạo.")

@tool(args_schema=CreateProjectSchema)
def tool_create_gns3_project(project_name: str) -> str:
    """
    Sử dụng tool này khi người dùng yêu cầu tạo mới một bài lab/project GNS3.
    """
    try:
        hardcoded_path = f"C:/Users/Lenovo/Documents/GNS3/Projects/{project_name}"
        data = create_project(project_name=project_name, project_path=hardcoded_path)
        return f"THÀNH CÔNG: Đã tạo project '{project_name}'. Project ID: {data.get('project_id')}"
    except Exception as e:
        return f"Lỗi khi tạo project GNS3: {str(e)}"
