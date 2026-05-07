# Tài liệu Thiết kế Mạng Lab GNS3 (Tuyệt mật)

## 1. Thông tin quản trị
- Tất cả các Router (R1, R2, R3, R4) đều dùng chung tài khoản đăng nhập là: admin / cisco123.
- Giao thức định tuyến nội bộ được duyệt sử dụng là OSPF Process 1.
- Area mặc định cho toàn bộ sơ đồ mạng là Area 0.

## 2. Quy hoạch IP (IP Planning)
- Router R1 là cửa ngõ giao tiếp với máy chủ ảo, sử dụng cổng FastEthernet4/0 với dải IP 192.168.150.0/24.
- Link kết nối giữa R1 và R2 sử dụng dải IP 10.1.2.0/24.
- Link kết nối giữa R1 và R4 sử dụng dải IP 10.4.1.0/24.