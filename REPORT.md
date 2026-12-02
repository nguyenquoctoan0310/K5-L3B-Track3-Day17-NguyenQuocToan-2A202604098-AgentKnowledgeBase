# Báo cáo Lab Day 17 — Agent Knowledge Base

**Họ tên:** Nguyễn Quốc Toàn · **MSSV:** 2A202604098 · **Provider / model:** `LLM_PROVIDER=openai`, `MODEL_STRONG=gpt-6-luna`, `MODEL_FAST=gpt-4o-mini`

## 0. Đọc repo (mục 0.1)

1. Benchmark dùng cùng 25 câu hỏi, cùng generator và rubric chấm điểm; chi phí judge được tách khỏi chi phí hệ thống. Theo đối chiếu `kb/llm.py:56–99` của mentor, usage nằm trong `threading.local()` nên mỗi thread có bộ đếm riêng. `imap`/`pmap` reset usage của worker rồi dùng `_merge` cộng token, số lần gọi và thời gian vào bộ đếm của thread cha (`parent`) dưới khóa `_lock`.
2. Metadata gồm slug, title, section, prev/next, links, symbols. Agentic dùng links và next cho `follow_links`; graph dùng section, next, links, symbols để tạo IN_SECTION, NEXT, LINKS_TO, MENTIONS, MEMBER_OF. Symbol còn dùng để tìm seed; prev không được dùng trực tiếp trong các hàm graph đã triển khai.
3. Có 13 single_hop, 4 multi_hop, 3 cross_component, 2 aggregation, 1 conflict và 2 unanswerable. Tôi dự đoán Flat RAG yếu hơn ở câu đa nguồn và mâu thuẫn vì chỉ retrieval một lượt.

*Quy ước: các slug trong bảng và phần phân tích được viết tắt tiền tố `graph-nexus-` khi có; trích dẫn nguyên văn giữ đầy đủ slug.*

## 1. Khám phá corpus

| Section | Số trang |
|---|---:|
| timeline-js | 24 |
| timeline-react | 21 |
| examples | 13 |
| features | 12 |
| installing | 10 |
| basics | 8 |
| best-practices | 7 |
| integrations | 6 |
| about | 5 |
| graph-nexus | 3 |
| site | 1 |
| **Tổng** | **110** |

Trang dài nhất: `timeline-js-api` (41.246 ký tự), `timeline-react-api` (34.757); ngắn nhất: `examples-teammessages` (105), `examples-projecttimeline` (119). Có 16 cặp gần trùng (Jaccard 5-shingle ≥ 0.5): 15 cặp JS–React và một cặp cùng section installing. Top symbol: `Chart.load` (12 trang), `Chart.layout` (10), `Chart.foreground` (8).

**Nhận xét:** Độ dài chênh lệch lớn khiến heading chunking hữu ích. Nội dung trùng chiếm slot retrieval (q13 có 6 chunk từ 2 trang). Có 9/23 câu cần 2–3 trang gold; 76/110 trang không có symbol nên graph vẫn cần BM25. Mâu thuẫn PDF dependency cho thấy phải đối chiếu nhiều nguồn.

## 2. Chunking, BM25, flat RAG

BM25 top-6 trên 23 câu có đáp án: fixed (499 chunk) có ≥1 gold ở 23/23 câu, đủ gold 19/23, MRR 0.86; heading (808 chunk) tương ứng 23/23, 20/23, 0.95.

| Câu | Gold page | Fixed: hạng gold | Heading: hạng gold |
|---|---|---:|---:|
| q06 | features-self-links, features-graph-centrality | 2 | 1 |
| q09 | basics-map-mode, basics-combos | 2 | 1 |
| q10 | features-3d-view, basics-map-mode | 3 | 1 |
| q11 | features-pdf-export, about-security, integrations-third-party-libraries | 2 | 1 |
| q13 | timeline-js-migration | 2 | 1 |
| q07 | features-graph-centrality | 1 | 2 |
| q18 | about-deprecation-process, installing-upgrading | 2 | 4 |

| Ablation (heading) | Đủ gold @6 | MRR |
|---|---|---|
| Đầy đủ | 20/23 | 0.95 |
| Bỏ breadcrumb | 20/23 | 0.89 |
| Tokenizer đơn giản `[a-z0-9]+` | 21/23 | 0.97 |

Breadcrumb giữ ngữ cảnh tên trang/heading, giúp BM25 khớp từ khóa (q10 bỏ breadcrumb giảm từ hạng 1 xuống 5). Tách camelCase giúp `web gl support` khớp `webGLSupport` ở hạng 1 thay vì ngoài top-6. Tuy nhiên tokenizer đơn giản đạt MRR cao hơn trên tập này; không thể kết luận camelCase luôn tốt hơn.

## 3. Agentic loop

| Câu | Bước | Chuỗi hành động | Dừng vì |
|---|---:|---|---|
| q09 | 1 | sufficient=true → answer | Đủ evidence |
| q25 | 1 | search("install Nexus in Svelte application") +0 | Kẹt |
| q23 | 2 | search("why combos speed up layouts") +1 → lặp query +0 | Kẹt |

18/25 câu dùng 1 bước, 7/25 dùng 2 bước; 16/25 đủ ngay bước đầu, 7/25 kẹt. Có 14 search, 18 answer, không dùng open_page/follow_links.

**Nhận xét:** Agentic và Flat cùng đạt 86% accuracy. Agentic tăng calls 1.0 → 2.3, input 999 → 1930 (+93%), output 83 → 111 (+34%), latency 2.10 → 3.54 s (+69%), chi phí trung bình $0.0001416 → $0.0003100/câu (gấp 2,19 lần, tính từ JSONL). Recall giảm 93% → 92%. Chi phí tăng chưa đáng với kết quả chung, dù aggregation cải thiện. Cần tránh lặp query và đánh giá sufficient quá sớm.

## 4. Compiled wiki

- Dòng `_lint.md` (export): **CONFLICT: PDF export needs no dependency [graph-nexus-features-pdf-export] vs PDF chart export requires importing PDFKit and optionally SVG-to-PDFKit [graph-nexus-about-security]**.
- Đối chiếu `features-pdf-export` dòng 20: “None. The PDF writer is built into Nexus, so there is nothing extra to install, import or load with a script tag.”; `about-security` dòng 27: “Using PDF chart export requires importing PDFKit and optionally SVG-to-PDFKit as third-party plugins.”
- **Kết quả:** Hai nguồn thực sự đưa ra yêu cầu dependency trái ngược; compiler phát hiện đúng nhưng chưa xác định nguồn nào đúng. Cần xác minh phiên bản SDK. `_lint.md` có 14 dòng CONFLICT, khoảng 5 vấn đề (PDF, rendering, obfuscation, alpha, layout 3D).
- Dedup map 16 trang về timeline-js. Khác biệt với 15 cặp khác section ở Part 1 là do `explore.py` tách từ bằng `.split()`, còn `find_near_duplicates()` dùng regex `[a-z0-9]+`; hai cách tạo tập shingle khác nhau và có thể vượt ngưỡng Jaccard khác nhau.
- Index wiki: 127 calls = 105 notes + 22 compile; 194.152/52.328 token, $0.0539. Notes của 5 trang smoke test được lấy từ `out/page_notes.json`, nên 5 lần gọi trước đó chưa được tính vào chi phí index; chi phí thực tế cao hơn.

## 5. Knowledge graph

| Loại node / quan hệ | Số lượng | Lớp |
|---|---|---|
| Page / Section / Symbol / Object | 110 / 11 / 266 / 11 | deterministic |
| Feature / Value / Option / Component / Method / Event / Library / Mode | 226 / 121 / 107 / 68 / 57 / 27 / 25 / 20 | llm |
| MENTIONS / LINKS_TO / MEMBER_OF / IN_SECTION / NEXT | 434 / 347 / 256 / 110 / 95 | deterministic |
| CONFIGURED_BY / REQUIRES / PART_OF / DEFAULT_IS / IGNORES / INCOMPATIBLE_WITH / ALTERNATIVE_TO / REPLACED_BY | 244 / 126 / 109 / 105 / 35 / 26 / 25 / 13 | llm |
| MENTIONED_IN / RELATED | 1.014 / 514 | derived |
| **Tổng** | **1.049 node · 3.453 cạnh** | |

Theo lần chạy lại từ cache phản hồi gốc `out/cache/llm_cache.jsonl` do mentor kiểm tra: 110/110 lời gọi trúng cache, 683 triple đề xuất, 683 giữ lại; sai ontology **0%**, sai evidence **0%**. Bộ lọc không loại triple nào trong lần build cuối với `gpt-6-luna`, nhưng không có nghĩa tất cả triple đều đúng ngữ nghĩa. Lịch sử build: max_tokens 1024 → 54 triple (89 trang rỗng, 87 phản hồi rỗng do reasoning); sàn 2048 → 432; sàn 4096 → 683 (2 trang rỗng). Index graph: 110 calls, 126.083/170.102 token, $0.0977, chưa gồm hai lần build trước.

**Ba triple hữu ích (từ `triples.jsonl`):**

- `map mode -[INCOMPATIBLE_WITH]-> opening combos` [graph-nexus-basics-map-mode]: “You can't open combos in map mode.” (q09).
- `map mode -[IGNORES]-> view3d` [graph-nexus-features-3d-view]: “Map mode is always 2D: `view3d` is ignored while a map is shown.” (q10).
- `PDF export -[REQUIRES]-> PDFKit` [graph-nexus-about-security]: hữu ích để đối chiếu mâu thuẫn q11, không nên xem là chân lý duy nhất.

**Triple sai/thiếu điều kiện:** `map mode -[REQUIRES]-> load` [graph-nexus-basics-map-mode]. Evidence: “Load the chart data before moving to map mode or use merge() to load the data.” Quan hệ REQUIRES với riêng phương thức load làm mất lựa chọn merge(). Bộ lọc chấp nhận vì relation hợp lệ và evidence có trong trang, nhưng không kiểm tra suy diễn ngữ nghĩa.

## 6. GraphRAG

q11 (PDF dependency): seeds `ent:pdf export`, `ent:export`, `ent:nexus` + 3 trang BM25. Subgraph có 152 node/310 cạnh.

- Graph context: features-pdf-export, features-chart-export, installing-graph-nexus-and-typescript, graph-nexus, about-performance, about-security.
- Flat top-6: integrations-third-party-libraries, about-security, basics-architecture, graph-nexus, features-chart-export, features-pdf-export.

`triples.jsonl` xác nhận hai fact REQUIRES PDFKit từ about-security và integrations-third-party-libraries; `bench_results.jsonl` cho thấy Graph trả lời chỉ theo phía này. Theo kiểm tra context q11 của mentor, phía “không cần dependency” hoàn toàn vắng mặt. Ontology không biểu diễn trực tiếp quan hệ phủ định dependency; quy tắc một chunk/trang cũng chọn đoạn mở đầu của features-pdf-export thay vì mục Dependencies chứa “None. The PDF writer is built into Nexus”. Generator chỉ thấy một phía. Graph, Flat và Hybrid đạt 0.5; Wiki ghi rõ mâu thuẫn nên đạt 1.0.

Bỏ hub cut-off: 152 → 279 node (+84%), 310 → 650 cạnh (+110%). Hub cut-off giảm kích thước và nguy cơ nhiễu; chất lượng câu trả lời khi bỏ hub chưa đo, không kết luận accuracy.

## 7. Benchmark

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 30% | 0% | 6.47 | 1.0 | 51 / 707 | 0.0004 | 0 |
| flat | 86% | 93% | 2.10 | 1.0 | 999 / 83 | 0.0001 | 0 |
| agentic | 86% | 92% | 3.54 | 2.3 | 1930 / 111 | 0.0003 | 0 |
| wiki | 44% | 96% | 2.29 | 1.0 | 1547 / 139 | 0.0002 | 0 |
| graph | 74% | 71% | 1.87 | 1.0 | 2518 / 91 | 0.0003 | 0 |
| hybrid | 92% | 98% | 1.94 | 1.0 | 2708 / 100 | 0.0003 | 0 |

Giá USD/1M token in/out theo lần chạy: strong 0.10/0.50, fast 0.15/0.60. Index wiki $0.0539, graph $0.0977.

**1. Hệ thống thắng theo loại câu:** aggregation: Agentic 100% (q07 tìm bổ sung); conflict: Wiki 100% (ghi sẵn mâu thuẫn); cross_component: Hybrid 100% (q14 Graph được 0, Hybrid được 1: hai trang JS/React migration là seed nhưng bị textualize loại; Hybrid bổ sung lại đúng hai trang qua BM25); multi_hop: Flat/Agentic/Hybrid đồng hạng 88%; single_hop: Flat/Agentic/Hybrid đồng hạng 96%; unanswerable: Wiki/Graph/Hybrid đồng hạng 100%. Hybrid cao nhất toàn bộ (92% accuracy, 98% recall). Các lý giải là diễn giải kết quả, không phải kiểm chứng nhân quả.

**2. Recall và accuracy:** Wiki recall 96% nhưng accuracy 44%. Ví dụ q01 và q15 đều recall 100% nhưng score 0 vì wiki từ chối trả lời; câu trả lời tham chiếu lần lượt cần `GraphNexus.webGLSupport()` và focal mặc định 1500. Theo đối chiếu `data/raw/` với `out/page_notes.json` của mentor, cả `webGLSupport` và `1500` có trong trang gốc nhưng vắng trong notes (tối đa 10 facts/trang), tức bị mất trước khi compile. `triples.jsonl` cũng lưu `focal -[DEFAULT_IS]-> 1500`, cho thấy graph giữ được chi tiết này. Vì vậy recall cao không đảm bảo giữ được fact cần thiết.

**3. Điểm hòa vốn:** Lấy trung bình `cost_usd` từ 25 dòng mỗi hệ thống trong `bench_results.jsonl` (không dùng cột cost/q đã làm tròn 4 chữ số). Flat = $0.0001416/câu; Wiki = $0.0002240; Graph = $0.0002976. Với N truy vấn: C_flat = 0.0001416N; C_wiki = 0.0539 + 0.0002240N; C_graph = 0.0977 + 0.0002976N. Công thức N* = C_index/(c_flat − c_query) cho Wiki ≈ −654,13 và Graph ≈ −626,28. Cả hai đều không có điểm hòa vốn dương so với Flat; chi phí build bị bỏ sót chỉ làm chênh lệch lớn hơn.

**4. Kiểm tra tay 5 câu:** Đọc trực tiếp `answer` trong `out/bench_results.jsonl` và tự chấm theo rubric, hai đáp án `expected` của q01/q25 được cung cấp từ `data/questions.json`, cùng evidence của q09/q10 trong `triples.jsonl` và hai trích dẫn gốc của q11 ở mục 4. So sánh điểm tự chấm với judge sau khi đánh giá nội dung.

| Câu / system | Judge | Điểm rà soát | Căn cứ |
|---|---:|---:|---|
| q01 / closed_book | 0.5 | 0 | Expected: gọi `GraphNexus.webGLSupport()`. Câu trả lời chỉ thử WebGL context của trình duyệt, thiếu toàn bộ ý chính là API Nexus. |
| q09 / flat | 0.5 | 0.5 | Nêu đóng/mở lại combo, nhưng thiếu ý không thể mở combo khi đang ở map mode (evidence trong triples). |
| q10 / flat | 1 | 1 | Nêu map mode luôn 2D, bỏ qua `view3d`, khớp evidence. |
| q11 / graph | 0.5 | 0.5 | Chỉ nêu PDFKit; không phát hiện mâu thuẫn đã xác nhận ở mục 4. |
| q25 / flat | 0 | 0 | Expected: docs không có hướng dẫn Svelte, chỉ có JS, Angular, React, Vue, Webpack, Rollup. Câu trả lời thừa nhận thiếu hướng dẫn nhưng vẫn đề xuất `npm install graph-nexus` không được reference hỗ trợ; theo rubric unanswerable, chấm 0. |

Kết quả: **đồng ý 4/5 (80%)**. Bất đồng ở q01 cho thấy judge có thể rộng tay với kiến thức chung dù thiếu API cụ thể. q25 được chấm 0 vì vừa từ chối vừa đưa hướng dẫn cụ thể ngoài đáp án tham chiếu. Cùng model làm judge và generator có thể thiên vị cách diễn đạt; closed_book đạt 30% dù recall 0% (q17 đạt 1 nhờ kiến thức chung về beta), không đồng nghĩa mọi điểm closed_book đều sai.

**Giới hạn:** 25 câu, một SDK hư cấu, mỗi nhóm ít mẫu (conflict chỉ 1 câu), mới một lượt benchmark; judge cùng generator và điểm rời rạc; recall ở mức trang, không đo mức bảo toàn fact. Evidence overlap không kiểm tra suy diễn. Giá lấy từ cấu hình đã ghi trong lần chạy, không phải hóa đơn; chi phí build thiếu các lần thử trước và cost/q không gồm judge. Latency dùng max(wall time, LLM time) để phản ánh cache.

## 8. Khuyến nghị

Với bộ tài liệu SDK thật của công ty, tôi sẽ chọn Flat RAG mặc định vì accuracy 86%, recall 93% và chi phí thấp. Với câu hỏi phức tạp, tôi sẽ dùng Hybrid GraphRAG (92% accuracy, 98% recall, 1.94 s), chấp nhận chi phí cao hơn. Từ q14, tôi đề xuất ưu tiên giữ trang seed trong `textualize()` để hạn chế mất bằng chứng và kiểm thử xem GraphRAG thuần có tiến gần Hybrid mà không cần retrieval bổ sung hay không. Compiled Wiki nên phục vụ phát hiện mâu thuẫn và bảo trì tài liệu. Agentic chỉ nên kích hoạt khi retrieval ban đầu thiếu evidence.
