# PELE × rul-wasm/codegraph — đo fit trên public data (2026-12-17 ~15:57 CT)

## Sửa lại đánh giá trước
Báo cáo trước nói rul-wasm "khớp PELE rõ" vì hàm số học verified. Đo sâu hơn cho thấy **catalog mặc định chỉ có 3 hàm mẫu**: `sum_values`, `weighted_sum`, `clamp_sum` (aggregate trên arena 8 số). Search thật qua stdio:

| Query | Kết quả |
|---|---|
| beam deflection bending moment | rỗng |
| shear force diagram | rỗng |
| soil settlement bearing capacity | rỗng |
| stress strain modulus | rỗng |
| linear regression fit | rỗng |
| interpolation between points | rỗng |
| sum of column values | sum_values 0.492 |
| cumulative sum | sum_values 0.554 |

→ Add rul-wasm nguyên trạng vào harness gần như không cho agent thêm năng lực tính PELE nào. Giá trị chỉ đến nếu **tự viết PELE engineering pack**.

## Pack prototype đã đo thật (file kèm: pele-pack-broadcast.json)
- Cơ chế `--pack` có sẵn (như `examples/analytics-pack.json` 9 hàm analytics), load all-or-nothing, mỗi hàm qua admission CAP_NONE + verify-once.
- Viết thử `beam_midpoint_deflection` δ=PL³/(48EI): search "beam deflection" ra đúng fn (score 0.169, top-1), execute P=10000, L=4, E=200e9, I=8e-6 → **0.008333333333333333**, khớp closed-form tuyệt đối.
- **Cạm bẫy frame:** chương trình arena scalar (`len=1 lane=f64x1`) load + search được nhưng execute fail guest code 4 (output không phải Scalar; chỉ Reduce* mới ra scalar, và kernel không có lane-extract/permutation). Cách chạy được: arena 8-wide, **mỗi tham số lặp 8 lần** trong frame, ReduceSum/8. Model tự điền frame kiểu này dễ sai — nên harness slice nên kèm shim tự broadcast từ tham số scalar, hoặc chấp nhận rủi ro và đo trong A/B.

## Hệ quả cho quyết định phạm vi
1. **Stdio slice một mình chưa đủ** — không có pack thì A/B beam-mini đo một catalog rỗng, kết quả âm tính giả.
2. Thứ tự đúng: stdio transport + PELE pack (10–20 công thức kỹ thuật phổ biến: deflection, bending/axial stress, bearing pressure, settlement, shear…) + broadcast shim → rồi A/B khi có GEMINI_API_KEY.
3. Codegraph vẫn chưa có cơ sở fit cho task data/tài liệu PELE — giữ ngoài vòng đầu.

## BEFORE / AFTER / TARGET (fit rul-wasm cho PELE)
- BEFORE: catalog 3 hàm aggregate, 0 hàm kỹ thuật (search PELE rỗng 6/6 query).
- AFTER (prototype local): 1 hàm kỹ thuật verified exact; pack mechanism + frame workaround đã chứng minh.
- TARGET: pack 10–20 hàm + shim, A/B beam-mini paired đo được delta điểm trước hạn nộp 05/01/2027.
