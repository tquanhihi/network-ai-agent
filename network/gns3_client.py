import os
from typing import Optional
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

load_dotenv()

DEFAULT_TIMEOUT = 10
_ACTIVE_BASE_URL: Optional[str] = None


def _get_auth():
    username = os.getenv("GNS3_USERNAME", "").strip()
    password = os.getenv("GNS3_PASSWORD", "").strip()
    if username:
        return (username, password)
    return None


def _normalize_url(raw_url: str) -> str:
    value = (raw_url or "").strip().rstrip("/")
    if not value:
        return ""
    if not value.startswith("http://") and not value.startswith("https://"):
        value = f"http://{value}"
    return value.rstrip("/")


def _candidate_base_urls():
    configured = _normalize_url(os.getenv("GNS3_SERVER_URL", ""))
    vm_ip = _normalize_url(os.getenv("GNS3_VM_IP", ""))
    console_host = _normalize_url(os.getenv("GNS3_CONSOLE_HOST", ""))

    candidates = []
    if configured:
        candidates.append(configured)
        parsed = urlparse(configured)
        if not parsed.port:
            candidates.append(f"{configured}:3080")
            candidates.append(f"{configured}:80")

    if vm_ip:
        candidates.append(vm_ip)
        parsed_vm = urlparse(vm_ip)
        if not parsed_vm.port:
            candidates.append(f"{vm_ip}:3080")
            candidates.append(f"{vm_ip}:80")

    if console_host:
        candidates.append(console_host)
        parsed_console = urlparse(console_host)
        if not parsed_console.port:
            candidates.append(f"{console_host}:3080")
            candidates.append(f"{console_host}:80")

    candidates.extend(["http://127.0.0.1:3080", "http://localhost:3080"])

    unique = []
    for item in candidates:
        if item and item not in unique:
            unique.append(item)
    return unique


def _request(method: str, endpoint: str, base_url: Optional[str] = None, **kwargs):
    resolved_base_url = (base_url or _ACTIVE_BASE_URL or _candidate_base_urls()[0]).rstrip("/")
    url = f"{resolved_base_url}{endpoint}"
    timeout = kwargs.pop("timeout", DEFAULT_TIMEOUT)
    auth = kwargs.pop("auth", _get_auth())
    return requests.request(method=method, url=url, timeout=timeout, auth=auth, **kwargs)


def get_projects():
    global _ACTIVE_BASE_URL

    first_success = None
    for base_url in _candidate_base_urls():
        try:
            response = _request("GET", "/v2/projects", base_url=base_url)
            response.raise_for_status()
            projects = response.json()

            if first_success is None:
                first_success = (base_url, projects)

            if projects:
                _ACTIVE_BASE_URL = base_url
                return projects
        except Exception:
            continue

    if first_success is not None:
        _ACTIVE_BASE_URL = first_success[0]
        return first_success[1]

    tried = ", ".join(_candidate_base_urls())
    raise ConnectionError(f"Không thể kết nối GNS3 API. Đã thử: {tried}")


def get_active_project():
    projects = get_projects()
    if not projects:
        return None

    opened = next((p for p in projects if p.get("status") == "opened"), None)
    return opened


def get_active_project_id() -> Optional[str]:
    project = get_active_project()
    if not project:
        return None
    return project.get("project_id")

def create_project(project_name: str, project_path: Optional[str] = None):
    payload = {"name": project_name}
    if project_path:
        payload["path"] = project_path
        
    # 1. Lấy project hiện tại đang mở để đóng nó lại
    active_project = get_active_project()
    if active_project:
        try:
            _request("POST", f"/v2/projects/{active_project['project_id']}/close")
        except Exception:
            pass

    # 2. Tạo project mới
    response = _request("POST", "/v2/projects", json=payload)
    response.raise_for_status()
    project_data = response.json()
    
    # 3. Mở project mới lên (để các hàm node creation nhận diện được)
    new_project_id = project_data.get("project_id")
    if new_project_id:
        try:
            _request("POST", f"/v2/projects/{new_project_id}/open")
        except Exception:
            pass
            
    return project_data



def get_project_nodes(project_id: Optional[str] = None):
    resolved_project_id = project_id or get_active_project_id()
    if not resolved_project_id:
        raise ValueError("Không tìm thấy project GNS3. Hãy kiểm tra lại GNS3 URL/IP và mở project trong GNS3 GUI.")

    response = _request("GET", f"/v2/projects/{resolved_project_id}/nodes")
    response.raise_for_status()
    return response.json()


def get_gns3_topology(project_id: Optional[str] = None):
    nodes = get_project_nodes(project_id)
    topology_info = []
    for node in nodes:
        topology_info.append(
            {
                "node_id": node.get("node_id"),
                "name": node.get("name"),
                "status": node.get("status"),
                "node_type": node.get("node_type"),
                "console": node.get("console"),
                "console_host": node.get("console_host"),
            }
        )
    return topology_info


def list_templates():
    response = _request("GET", "/v2/templates")
    response.raise_for_status()
    return response.json()


def create_node(
    node_name: str,
    template_id: Optional[str] = None,
    template_name: Optional[str] = None,
    x: int = 0,
    y: int = 0,
    project_id: Optional[str] = None,
):
    resolved_project_id = project_id or get_active_project_id()
    if not resolved_project_id:
        raise ValueError("Không tìm thấy project GNS3 đang mở.")

    selected = None
    selected_template_id = template_id
    if not selected_template_id:
        templates = list_templates()
        if template_name:
            template_name_lower = template_name.lower()
            selected = next((t for t in templates if t.get("name", "").lower() == template_name_lower), None)
        else:
            name_lower = node_name.lower()
            if "cloud" in name_lower:
                selected = next((t for t in templates if t.get("template_type") == "cloud"), None)
            elif "sw" in name_lower or "switch" in name_lower:
                selected = next((t for t in templates if "switch" in t.get("template_type", "")), None)
            elif "vpcs" in name_lower or "pc" in name_lower:
                selected = next((t for t in templates if t.get("template_type") == "vpcs"), None)
            
            if not selected:
                selected = next(
                    (t for t in templates if t.get("template_type") in ["dynamips", "qemu", "iou"]),
                    templates[0] if templates else None,
                )

        if not selected:
            raise ValueError("Không tìm thấy template phù hợp để tạo node mới.")
        selected_template_id = selected.get("template_id")
    else:
        templates = list_templates()
        selected = next((t for t in templates if t.get("template_id") == selected_template_id), None)

    selected_template_type = selected.get("template_type", "cloud") if selected else "cloud"

    payload = {
        "name": node_name,
        "x": x,
        "y": y,
    }

    try:
        response = _request("POST", f"/v2/projects/{resolved_project_id}/templates/{selected_template_id}", json=payload)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            # Fallback dành cho các thiết bị built-in (Cloud, NAT, VPCS) không hỗ trợ endpoint /templates/
            fallback_payload = {
                "name": node_name,
                "node_type": selected_template_type,
                "compute_id": get_default_compute_id(),
                "x": x,
                "y": y
            }
            if selected and selected.get("symbol"):
                fallback_payload["symbol"] = selected.get("symbol")
            fb_response = _request("POST", f"/v2/projects/{resolved_project_id}/nodes", json=fallback_payload)
            fb_response.raise_for_status()
            return fb_response.json()
        raise e


def set_node_state(
    action: str,
    node_id: str,
    project_id: Optional[str] = None,
):
    resolved_project_id = project_id or get_active_project_id()
    if not resolved_project_id:
        raise ValueError("Không tìm thấy project GNS3 đang mở.")

    normalized_action = action.lower().strip()
    if normalized_action in ["on", "start", "power_on", "up"]:
        endpoint = "start"
    elif normalized_action in ["off", "stop", "power_off", "down"]:
        endpoint = "stop"
    else:
        raise ValueError("Action không hợp lệ. Chỉ chấp nhận on/off.")

    response = _request(
        "POST",
        f"/v2/projects/{resolved_project_id}/nodes/{node_id}/{endpoint}",
    )
    response.raise_for_status()
    return {"node_id": node_id, "action": endpoint, "result": "ok"}

def get_links(project_id: Optional[str] = None):
    resolved_project_id = project_id or get_active_project_id()
    if not resolved_project_id:
        raise ValueError("Không tìm thấy project GNS3 đang mở.")
    response = _request("GET", f"/v2/projects/{resolved_project_id}/links")
    response.raise_for_status()
    return response.json()

def create_link(node1_id: str, adapter1: int, port1: int, node2_id: str, adapter2: int, port2: int, project_id: Optional[str] = None):
    resolved_project_id = project_id or get_active_project_id()
    if not resolved_project_id:
        raise ValueError("Không tìm thấy project GNS3 đang mở.")
    payload = {
        "nodes": [
            {"node_id": node1_id, "adapter_number": adapter1, "port_number": port1},
            {"node_id": node2_id, "adapter_number": adapter2, "port_number": port2}
        ]
    }
    response = _request("POST", f"/v2/projects/{resolved_project_id}/links", json=payload)
    response.raise_for_status()
    return response.json()
