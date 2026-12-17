# PELE harness — quyết định sau merge (17/12/2026 ~14:00 CT)

Nguồn verify trực tiếp: README.md, MAINTAINER.md, maintainer/goal.json, submission.yaml trên main của tony-aikit/aikit-pele-harness (đọc qua gh API 17/12/2026). Trạng thái merge #6/#2/#3, 0 PR open, CI main SUCCESS: đã báo trong chat 13:50–13:53 CT.

## BEFORE / AFTER / TARGET (8 dev task, 1 run/arm, gemini-3.5-flash-lite free tier, judge không phải judge chính thức)
- BEFORE baseline: 0.312, cost proxy $1.75
- AFTER verify layer (trước #6): 0.326 (+0.014), cost proxy $1.46 (−16.6%), spend thật $0
- TARGET tự đặt: +0.05 (≥0.362) — chưa đạt; official starter (Pi + Claude Opus 5.5) = 0.491 trên 29 dev task
- #6 (MCP tools + VERIFY_EXTRA unlock) đã merge nhưng CHƯA đo — số AFTER trên không chứa #6.

## Vì sao rerun là đòn bẩy thông tin cao nhất
README ghi: 12 dev task của competition serve project applications qua MCP, mà harness cũ không hề expose MCP tools. Tức phần lớn upside tiềm năng của #6 nằm ở nhóm task chưa từng được đo trong bảng 8 task. VERIFY_EXTRA cũng từng không unlock được ở 4 run có gap checkpoint (2 run chạm call cap đều 0 điểm) — #6 sửa đúng 2 blocker này. Không rerun thì quyết định nộp 05/01/2027 là nộp mù.

## Rerun tối thiểu cần gì (blocker hiện tại)
1. Tony tự accept terms của gated HF dataset dev tasks (README: "accept its terms yourself") + cấp HF_TOKEN qua vault — không gửi token trong chat.
2. GEMINI_API_KEY (free tier, spend $0 giữ nguyên) qua vault/env của máy chạy.
3. Docker + competition kit (google-research/ple) cạnh repo:
   - `uv run python -m kit check ../aikit-pele-harness`
   - `uv run python eval/run.py ../aikit-pele-harness --tasks <dev-task> --model-base-url <endpoint> --env-file <your.env>`
4. Phạm vi đề xuất: paired rerun (verify on/off cùng budget) trên subset gồm các task có MCP trước — đo đúng chỗ #6 tác động, thay vì chạy lại toàn bộ.

## Lệch số liệu trong repo cần sửa (chưa sửa, chờ GO)
- maintainer/goal.json + MAINTAINER.md vẫn ghi six-task 0.220 → 0.223, cost −9%; README đã là 8-task 0.312 → 0.326, cost −16.6%. Maintainer report hằng ngày sẽ tiếp tục báo số cũ + checkpoint 16/12 đã qua chưa có quyết định keep/change/stop.
- Đề xuất: 1 PR docs-only cập nhật goal.json/MAINTAINER.md lên 8-task + ghi quyết định checkpoint (keep, đo #6 trước 05/01), đi qua đúng gate flow Embabel vừa áp (CI + ArcadeAttest ở head cố định + evidence comment).

## RICE cho 3 hướng
- A. Rerun paired subset MCP ($0, cần HF access): Reach cao (12/29 task), Impact cao (quyết định nộp có bằng chứng), Confidence trung bình (N nhỏ, 1 run/arm, model free-tier khác model thi), Effort thấp–trung bình (chủ yếu chờ Tony cấp access).
- B. Nộp as-is 05/01 không đo: Effort thấp nhất, nhưng writeup không claim được #6 và điểm kỳ vọng dưới bar tự đặt.
- C. Stop/archive: tiết kiệm mọi effort, bỏ luôn cơ hội đo 12 task MCP và mốc nộp 05/01/2027 17:59 CT.

Khuyến nghị: A, kèm PR docs sửa goal.json. Check tự động 30/12 09:00 CT đã set vẫn giữ làm mốc rà soát trước hạn nộp; nộp Kaggle vẫn cần GO riêng của Tony.
