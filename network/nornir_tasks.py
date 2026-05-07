from nornir import InitNornir
from nornir_netmiko.tasks import netmiko_send_command, netmiko_send_config

def init_nornir():
    """Khởi tạo Nornir từ file config.yaml"""
    # Vì file này nằm trong thư mục network/, ta cần trỏ ra ngoài gốc để tìm config.yaml
    return InitNornir(config_file="config.yaml")

def check_interfaces(task):
    """Task gửi lệnh show ip int brief và parse sang JSON bằng TextFSM"""
    try:
        result = task.run(
            task=netmiko_send_command,
            command_string="show ip interface brief",
            use_textfsm=True  # Sử dụng ntc-templates thay vì pyATS
        )
        return result.result
    except Exception as e:
        return f"Lỗi: {str(e)}"

def check_routing_table(task):
    """Task lấy bảng định tuyến"""
    try:
        result = task.run(
            task=netmiko_send_command,
            command_string="show ip route",
            use_textfsm=True
        )
        return result.result
    except Exception as e:
        return f"Lỗi: {str(e)}"
    
def push_config(task, cmds):
    """Task gửi danh sách lệnh cấu hình xuống thiết bị"""
    try:
        # netmiko_send_config tự động vào mode 'conf t' trước khi gõ lệnh
        result = task.run(
            task=netmiko_send_config,
            config_commands=cmds,
            severity_level=3  # Tăng độ nghiêm trọng để Nornir không bỏ qua lỗi
        )
        return result.result
    except Exception as e:
        return f"Lỗi: {str(e)}"

def run_show_command(task, cmd):
    """Task gửi lệnh show bất kỳ và lấy kết quả text thô"""
    try:
        # Gửi lệnh show bình thường, không dùng TextFSM/Genie
        result = task.run(
            task=netmiko_send_command,
            command_string=cmd
        )
        return result.result
    except Exception as e:
        return f"Lỗi: {str(e)}"

def run_ping_command(task, target_ip):
    """Task gửi lệnh ping tới target_ip"""
    try:
        result = task.run(
            task=netmiko_send_command,
            command_string=f"ping {target_ip}"
        )
        return result.result
    except Exception as e:
        return f"Lỗi ping: {str(e)}"