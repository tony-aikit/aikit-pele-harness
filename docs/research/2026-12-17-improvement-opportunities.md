# PELE harness — rà soát cải thiện & cơ hội (17/12/2026, sau PR #6)

Tham chiếu: main @ `43b8597` (PR #12 stdio MCP, PR #13 goal 8-task đã merge), PR #14 (Colab batch).
Mọi số dưới đây lấy trực tiếp từ `results/summary.json` và `results/records/*/result.json`; không có mẫu dev mới nào được chạy trong note này. Suy luận được đánh dấu **[suy luận]**.

## TL;DR

- Bằng chứng đo được hiện tại: **0.3119 → 0.3262 (+0.0144)** trên 8 dev task, **dưới bar +0.05**; cost proxy **−16.6%**; wall **−24.4%**; n=1/arm.
- PR #6 (task MCP tools + VERIFY_EXTRA unlock) merge **sau** bảng đo, nên tác động vẫn **chưa đo**. Đây là đòn bẩy thông tin lớn nhất.
- Rào cản đo lại là quyền truy cập (HF gated data + key + Docker), không phải code. Cái làm được ngay: public paired smoke qua Colab batch mới, khi có free-tier key.
- [suy luận] Thứ tự cơ hội: **A. paired dev rerun** (chờ access) → **D. repeats để giảm nhiễu** → **C. PELE pack #9** (chưa chứng minh) → **B. public smoke** (giá trị vận hành, không phải bằng chứng điểm).

## 1. Bức tranh đo được (8 task, n=1/arm, model free-tier, judge không chính thức)

| Chỉ số | baseline `b0` | harness `v1` | Δ |
|---|---:|---:|---:|
| mean score (8 task) | 0.3119 | 0.3262 | +0.0144 |
| cost proxy (list price giả định) | $1.748 | $1.457 | −16.6% |
| wall tổng | 5,696 s | 4,307 s | −24.4% |
| steps tổng | 252 | 238 | −5.6% |
| input tokens | 7.617M | 5.568M | −26.9% |
| cached tokens | 6.423M | 4.617M | −28.1% |
| output tokens | 98.8k | 106.1k | +7.4% |

- 3 task tăng (tổng +0.1804: footing +0.097, foundation +0.072, seismic +0.012), 2 giảm (tổng −0.0654: wind −0.037, fire −0.029), 3 hoà.
- 10 lần chạy unmeasured bị loại khỏi mean; 7 repeats/variant bị loại (results/summary.json).
- Actual spend **$0**. Cost proxy chỉ là giá giả định theo list rate của gemini-3.8-flash, không phải tiền đã trả.
- N nhỏ, n=1/arm: chênh lệch từng task cùng bậc với bar +0.05. Chỉ nên đọc đây là tín hiệu smoke.

## 2. Một claim trong README đã được sửa cho khớp record

README (trước bản sửa) nói *"both runs that hit the cap scored 0"*. Đối chiếu 8 record verify-on chính:

| task | verify_checkpoint | verify_rounds | call_budget_reached | score |
|---|---:|---:|---|---:|
| data-hall-mep-routing | 1 | 0 | true | 0.000 |
| foundation-strategy | 1 | 0 | true | 0.071875 |
| wind-diaphragm-shear | 1 | 0 | false | 0.033333 |
| seismic-diaphragm-shear | 1 | 0 | false | 0.181513 |

- Hai run verify-on chạm base call cap đúng là data-hall (**0.000**) và foundation (**0.071875**), không phải cả hai 0.
- Claim *"4 primary verify-on runs had a gap checkpoint but never received extra calls"* đúng: 4 task trên có `verify_checkpoint=1`, `verify_rounds=0`.
- README được sửa thành 0.000 và 0.072 (kèm tên task + trường record). Không đổi số điểm nào trong bảng.
- Hệ quả: #6 sửa đúng chỗ đau (VERIFY_EXTRA không mở), nhưng **không thể ngoại suy** mức tăng từ 4 record này; phải rerun.

## 3. Cơ hội, xếp theo giá trị kỳ vọng

### A. Paired dev rerun — có bằng chứng cho #6 (ưu tiên 1, đang blocked)

- Bối cảnh: #6 thêm task MCP tools (12/29 dev task có project apps qua MCP theo competition kit) và mở VERIFY_EXTRA khi checkpoint/call-cap thấy gap; cả hai đều nhắm vào vùng 8-task cũ chưa đo.
- Impact: cao — quyết định nộp/không nộp hiện đang mù về hiệu ứng #6. Confidence: trung bình (sửa đúng cơ chế chưa chắc tăng điểm). Effort: thấp–trung bình phần code, nhưng blocked vào access.
- Đề xuất: rerun paired (verify on/off, cùng budget, cùng commit) trên subset 12 task MCP trước, rồi mới full 8 task để so với bảng cũ; ưu tiên n=2 nếu ngân sách thời gian cho phép.
- Cần owner: accept terms dataset dev HF + cấp `HF_TOKEN`; free-tier `GEMINI_API_KEY` (hoặc key model/judge tương đương bảng cũ); Docker + competition kit.

### B. Colab self-dog batch — đã dựng trong lượt này (giá trị vận hành)

- Đã thêm `tools/colab_batch.py` (plan/run/remote), `scripts/run-colab-batch.sh`, `deploy/colab/README.md`, launchd plist + wrapper example — cùng shape với Embabel self-dog Colab: VM dùng một lần, zero tunnel, CPU (không GPU), log stream, auto-stop trong `finally`, grid JSON về `runs/`.
- Giá trị: chạy paired public smoke (`b0` no-verify vs `v1` verify) lặp lại được bằng một lệnh, không cần ngồi giữ notebook; là public stage của issue #11.
- Giới hạn: chỉ `tasks/beam-mini` (1 task public) → **không được đưa vào mean README**. Chưa chạy live vì máy hiện không có Google ADC/OAuth; mới dry-run + test offline + smoke bằng fake model.
- [suy luận] Rủi ro thấp; giá trị chính là loại bỏ friction để mỗi lần sửa verify/MCP có thể chạy smoke nhanh.

### C. PELE engineering function pack (#9) — còn xa bằng chứng

- Sau khi #8 (stdio MCP) merge, điều kiện kỹ thuật để gắn `rul-mcp-wasm` vào `run_local.py` đã có (`--mcp-server`).
- Prototype hiện mới có `beam_midpoint_deflection` chạy đúng closed-form; frame scalar fail, cần arena 8-wide + broadcast shim. Catalog mặc định không có hàm kỹ thuật nào (6/6 query rỗng).
- Impact tiềm năng: trung bình–cao nếu model thực sự gọi tool; Confidence thấp (chưa có A/B); Effort cao (10–20 công thức + shim + test). Stop rule đã ghi trong issue #9: không thắng sau 2 paired run → bỏ.
- Khuyến nghị: chỉ làm sau A, hoặc làm shim + 3–5 công thức rồi đo tỉ lệ model có gọi tool trước khi mở rộng.

### D. Repeats để tách nhiễu — rẻ hơn so với kết luận vội

- Repeat hiện có: foundation harness n1 0.072 → n2 0.106 (+0.034); wind harness 0.033 → 0.063 (+0.030); baseline foundation n2 0.0. Cùng một arm biến động ~0.03 trên một task — gần bằng toàn bộ mean gain 0.014.
- [suy luận] Đề xuất: với các task có cặp n=1 chênh lớn hoặc gần ngưỡng, chạy thêm ≥1 repeat/arm trước khi tin dấu của Δ. Cùng bộ dữ liệu access với A, thời gian mỗi dev run đo được 224–1080 s.

### E. Hiệu suất — đã có tín hiệu dương đáng giữ

- Wall −24.4%, input token −26.9%, cost proxy −16.6% trên 8 task; shoring cùng 1.0 điểm nhưng cost proxy −55% (0.326 → 0.147).
- Đây là điểm mạnh nên giữ/khai thác trong writeup dạng Pareto điểm–chi phí (theo mô tả cuộc thi), nhưng vẫn là n=1 nên không thể claim mạnh.

## 4. Đã làm trong lượt này

| Việc | Kết quả |
|---|---|
| Issue #8 — stdio MCP | **PR #12 đã merge**: `StdioMCPServer` (JSON-RPC qua stdin/stdout), gateway nhận `{name, command, args, env?, cwd?}` cạnh `{name, url}`, timeout/skip/reap; `run_local.py --mcp-server NAME=CMD...`, `PELE_MCP_SERVERS` JSON, `--out`; test fixture offline. Đã probe `rulite-mcp` thật qua stdio: 2 tool `rulite_search`/`rulite_execute`, gọi search OK. |
| Issue #10 — số liệu goal | **PR #13 đã merge**: goal.json/MAINTAINER/report dùng 8-task 0.312 → 0.326, target 0.362, cost −16.6%; ghi checkpoint 16/12 là **missed, quyết định keep/change/stop vẫn chờ owner** (không tự đặt quyết định). Có drift test so goal với `results/summary.json`. |
| Align Embabel self-dog Colab | **PR #14**: Colab batch zero-tunnel CPU + docs + launchd example + link README; sync notebook pins với requirements (test bắt drift); sửa claim README về call-cap. |
| Issue #9, #11 | Chưa làm/đo trong lượt này; #9 giờ đã unblock kỹ thuật bởi #12. #11 cần key/access. |

## 5. Khuyến nghị bước tới

1. **Khi có free-tier key trên máy có Google auth:** `DRY_RUN=1 bash scripts/run-colab-batch.sh` → chạy live → đọc grid `runs/colab-batch-*.json`. Đây là public smoke, không phải điểm dev.
2. **Khi có HF access + key + Docker:** chạy rerun A, subset MCP trước. Ghi kết quả vào `results/` theo đúng policy evidence; cập nhật README/MAINTAINER chỉ khi measured.
3. Nếu A cho thấy gain ≥ +0.05: chốt submission candidate; nếu không: dùng checkpoint để chọn giữa thêm lever hay dừng, thay vì mở thêm #9 một cách mù.
