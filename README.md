# Blender 5.2.6 LTS: Geometry Nodes và Subdivision trên GPU

Bản vá cho Blender 5.2.6 LTS, chuyển phép tính theo từng điểm của Geometry Nodes từ CPU sang GPU, và để GPU chia nhỏ mặt cho node Subdivision Surface trong viewport. Bản Windows nhắm tới card NVIDIA RTX 3060 trở lên.

Đây không phải bản do Blender Foundation phát hành.

## Tải về

1. Mở tab [Actions](../../actions/workflows/build-windows.yml), chọn lần chạy mới nhất có dấu tích xanh.
2. Ở cuối trang, phần **Artifacts**, tải `blender-5.2.6-gpu-nodes-windows-x64`. GitHub yêu cầu đăng nhập, và file tự xóa sau 90 ngày (bấm **Run workflow** ở trang đó để build lại).
3. Giải nén rồi chạy `blender.exe`. Cách dùng nằm trong `HUONG-DAN.txt`.

Bản này có đủ kernel OptiX và CUDA cho Cycles như bản chính thức. Render bằng card AMD và Intel đã bị tắt.

## Kiểm tra trên máy của bạn

Chạy `KIEM-TRA-GPU.bat` trong thư mục đã giải nén. File này so kết quả GPU với CPU của từng node trên chính card của bạn, với OpenGL rồi Vulkan, đo tốc độ, rồi ghi vào `ket-qua-kiem-tra.txt`.

## Cách hoạt động

- Mỗi cụm node tính theo từng điểm được dịch thành một compute shader (OpenGL và Vulkan). Đổi giá trị trong node không phải biên dịch lại.
- Chế độ **Automatic** đo thời gian của cả hai bên rồi dùng bên nhanh hơn. Dưới 8192 phần tử hoặc phép tính quá nhẹ thì CPU luôn nhanh hơn vì không phải chuyển dữ liệu.
- Automatic không đổi qua lại giữa hai bên, và khi render thì chọn xong ngay từ khung hình đầu, để ảnh động không bị nháy vì sai số làm tròn.
- Shader không biên dịch được hoặc GPU không trả kết quả thì CPU tính thay.
- **Chia nhỏ mesh** (modifier Subdivision Surface, node Subdivision Surface và Subdivide Mesh): khi là bước cuối cùng, GPU chia nhỏ lúc vẽ viewport. Khi phía sau còn bước khác thì bước đó cần mesh thật, nên CPU chia một lần rồi dùng lại cho tới khi mesh đầu vào thay đổi. Blender gốc chia lại ở mỗi khung hình.
- **Nhiều bước nhỏ nối tiếp nhau** (Repeat Zone, dây leo mọc dần…): mỗi bước chỉ có vài trăm tới vài nghìn điểm và phải chờ bước trước, nên GPU chậm hơn CPU. Với loại cây này bản vá làm nhanh chính phần CPU: tìm điểm gần nhất (Geometry Proximity, Sample Nearest, Sample Nearest Surface), dựng cây tìm kiếm, và tính các trường có ít điểm. Kết quả giống Blender gốc từng bit.
- **Dừng khi đang kéo**: chọn trong tab **GPU** của 3D Viewport. Cây node của object đó giữ nguyên hình đang có trong lúc kéo vật và chỉ tính lại khi thả chuột. Thiết lập lưu trong file .blend, là thuộc tính `pause_geometry_nodes_while_moving` của object.
- Chọn thiết bị ở **Preferences > Viewport > Geometry Nodes > Device**.
- Add-on GPU Nodes Helper có sẵn trong bản đóng gói: tab **GPU** trong Geometry Node Editor cho biết node đang chọn chạy ở đâu và đếm số node của cả cây.
- Khi chạy nền (`blender -b`), Blender chỉ dùng GPU nếu có thứ khác đã khởi động nó, ví dụ EEVEE hoặc `gpu.init()`.

## Node nào chạy trên GPU

Con số dưới đây lấy từ kết quả chạy thử từng node của editor Geometry Nodes, không phải ước lượng.

| Nhóm | Số node |
|---|---|
| Tính trên GPU | 74 |
| Chạy trên CPU, nhưng các trường nối vào được tính trên GPU | 95 |
| Hoàn toàn trên CPU | 96 |
| Không có phép tính | 95 |
| **Tổng** | **360** |

### Tính trên GPU

Align Euler to Vector, Align Rotation to Vector, Axes to Rotation, Axis Angle to Rotation, Bit Math, Blackbody, Blur Attribute, Boolean Math, Brick Texture, Checker Texture, Clamp, Color Ramp, Combine Color, Combine Matrix, Combine Transform, Combine XYZ, Compare (trừ so sánh object, ảnh, chữ), Euler to Rotation, Float Curve, Float to Integer, Gabor Texture, Gamma, Geometry Proximity, Get List Item, Gradient Texture, Hash Value (trừ chữ), Image Texture, Implicit Conversion, Index Switch, Integer Math, Invert Matrix, Invert Rotation, Magic Texture, Map Range, Math, Matrix Determinant, Matrix SVD, Menu Switch, Mix, Mix (Legacy), Multiply Matrices, Noise Texture, Project Point, Quaternion to Rotation, RGB Curves, Radial Tiling, Random Value, Raycast, Rotate Euler, Rotate Rotation, Rotate Vector, Rotation to Axis Angle, Rotation to Euler, Rotation to Quaternion, Sample Curve, Sample Index, Sample Nearest, Sample Nearest Surface, Sample UV Surface, Separate Color, Separate Matrix, Separate Transform, Separate XYZ, Subdivision Surface (khi là node cuối của modifier cuối, lúc xem trong viewport), Switch, Transform Direction, Transform Point, Transpose Matrix, Vector Curves, Vector Math, Vector Rotate, Voronoi Texture, Wave Texture, White Noise Texture.

### Còn chạy trên CPU

| Lý do | Số node | Node |
|---|---|---|
| tạo, sửa hoặc chép hình | 70 | Capture Attribute*, Convex Hull, Curve to Mesh*, Curve to Points*, Curves to Grease Pencil*, Deform Curves on Surface, Delete Geometry*, Distribute Points on Faces*, Dual Mesh, Duplicate Elements*, Edge Paths to Curves*, Extrude Mesh*, Fill Curve*, Fillet Curve*, Flip Faces*, Grease Pencil to Curves*, Instance on Points*, Instances to Points*, Interpolate Curves*, Join Geometry, Merge Layers*, Merge Points*, Merge by Distance*, Mesh Bevel*, Mesh Boolean, Mesh to Curve*, Mesh to Points*, Points to Curves*, Points to Vertices*, Points*, Realize Instances*, Resample Curve*, Reverse Curve*, Rotate Instances*, Scale Elements*, Scale Instances*, Separate Geometry*, Set Curve Normal*, Set Curve Radius*, Set Curve Tilt*, Set Face Set*, Set Grease Pencil Color*, Set Grease Pencil Softness*, Set Handle Positions*, Set Handle Type*, Set ID*, Set Instance Transform*, Set Material Index*, Set Material*, Set Mesh Normal*, Set NURBS Order*, Set NURBS Weight*, Set Point Radius*, Set Position*, Set Selection*, Set Shade Smooth*, Set Spline Cyclic*, Set Spline Resolution*, Set Spline Type*, Sort Elements*, Split Edges*, Split to Instances*, Store Named Attribute*, Subdivide Curve*, Subdivide Mesh, Transfer Attributes*, Transform Geometry, Translate Instances*, Triangulate*, Trim Curve* |
| lưới thể tích OpenVDB | 33 | Advect Grid, Clip Grid, Cube Grid Topology, Distribute Points in Grid, Distribute Points in Volume, Field to Grid*, Grid Curl, Grid Dilate & Erode, Grid Divergence, Grid Gradient, Grid Laplacian, Grid Mean, Grid Median, Grid to Mesh, Grid to Points, Mesh to Density Grid, Mesh to SDF Grid, Mesh to Volume, Points to SDF Grid, Points to Volume*, Prune Grid, SDF Grid Boolean, SDF Grid Fillet, SDF Grid Laplacian, SDF Grid Mean, SDF Grid Mean Curvature, SDF Grid Median, SDF Grid Offset, Sample Grid, Sample Grid Index, Volume Cube*, Volume to Mesh, Voxelize Grid |
| tra cứu quan hệ đỉnh, cạnh, mặt | 24 | Corners of Edge*, Corners of Face*, Corners of Vertex*, Curve of Point*, Edge Neighbors, Edge Paths to Selection*, Edge Vertices, Edges of Corner*, Edges of Vertex*, Edges to Face Groups*, Endpoint Selection*, Face Group Boundaries*, Face Neighbors, Face of Corner*, Handle Type Selection, Material Selection, Mesh Island, Named Layer Selection, Offset Corner in Face*, Offset Point in Curve*, Points of Curve*, Shortest Edge Paths*, Vertex Neighbors, Vertex of Corner* |
| tạo hình cơ bản | 17 | Arc, Bézier Segment, Cone, Cube, Curve Circle, Curve Line, Cylinder, Grid, Ico Sphere, Mesh Circle, Mesh Line, Quadratic Bézier, Quadrilateral, Spiral, Star, String to Curves, UV Sphere |
| xử lý chữ | 14 | Find in String, Format String, Import Text, Join Strings, Match String, Replace String, Reverse String, Set String Case, Slice String, Split String, String Length, String to Value, Trim String, Value to String |
| gộp hoặc sắp xếp cả mảng | 14 | Accumulate Field*, Attribute Statistic, Cluster by Connected*, Cluster by Distance*, Evaluate at Index*, Evaluate on Domain*, Field Average*, Field Min & Max*, Field Variance*, Field to List, Filter List, Index of Nearest*, Sample Sound Frequencies, Sort List |
| đại lượng đo từ lưới và đường cong | 11 | Bounding Box, Curve Length, Curve Tangent, Edge Angle, Face Area, Instance Bounds, Is Face Planar*, Normal, Spline Length, Spline Parameter, UV Tangent* |
| đọc file | 5 | Import CSV, Import OBJ, Import PLY, Import STL, Import VDB |
| trải UV và mô phỏng | 3 | Pack UV Islands*, UV Unwrap*, XPBD Solver |

Dấu * là node mà các trường nối vào (Offset, Selection, Radius…) được tính trên GPU.

Thay đổi cấu trúc mesh (nhóm lớn nhất ở trên) khó đưa lên GPU vì kích thước kết quả chỉ biết sau khi tính, và mọi thứ phía sau trong Blender vẫn cần dữ liệu ở RAM.

## Đã kiểm thử những gì

| Bài thử | Kết quả |
|---|---|
| So GPU với CPU cho từng node tính theo điểm, 712 cách thiết lập | khớp, trừ các trường hợp nêu ở phần dưới |
| Lấy mẫu từ hình khác (Raycast, Proximity, Sample…), 236 bài | khớp |
| 120 node tạo hoặc sửa hình, trong đó 66 node có trường nối vào | khớp |
| 32 node group có sẵn trong Blender (Scatter on Surface, Array, Hair Dynamics, Cloth Dynamics, bộ node tóc…), 28 nhóm có dùng GPU | khớp, trừ Braid Hair Curves (nêu ở phần dưới) |
| Chia nhỏ mesh so với `blender.exe` gốc, 90 trường hợp | khớp |
| Tìm điểm gần nhất so với `blender.exe` gốc, 269 hình có từ 1 tới 90000 điểm, kể cả hình có tọa độ vô hạn | giống từng bit |
| Cây node gồm hàng nghìn bước nhỏ (`ci/tests/many_steps.py`) so với `blender.exe` gốc | giống từng bit, nhanh 2,5 lần trên máy Windows 4 luồng của GitHub |
| Kéo vật trong cửa sổ thật (thả chuột, hủy bằng Esc, Edit Mode, Shift+D) với "Dừng khi đang kéo" | đạt |
| Bộ kiểm thử chính thức của Blender cho Geometry Nodes và modifier, 393 bài, ép mọi phép tính lên GPU | như Blender gốc |

Trong bộ kiểm thử chính thức có hai bài không đạt, và cả hai cũng không đạt trên Blender gốc: `partial_selection` luôn không đạt, `ShrinkwrapTargetNormalProject2` lúc đạt lúc không.

Các bài trên chạy trên Windows và Linux với trình điều khiển OpenGL và Vulkan phần mềm, vì máy của GitHub không có GPU. **Chưa có kết quả từ card NVIDIA thật.** Hãy chạy `KIEM-TRA-GPU.bat` để biết kết quả trên card của bạn.

## Độ chính xác

Kết quả GPU giống CPU tới mức sai số làm tròn. Có vài trường hợp nên biết:

- **Hash Value, White Noise** nhận giá trị vừa tính ra (không phải giá trị có sẵn) có thể cho số ngẫu nhiên khác giữa CPU và GPU, vì chỉ cần lệch một bit là ra số khác. Khi cần render trên nhiều máy hoặc render bằng dòng lệnh, đặt Device thành CPU để máy nào cũng ra cùng kết quả.
- **Magic Texture** với Depth từ 8 và Distortion lớn khuếch đại sai số ở mỗi bước.
- **Braid Hair Curves** lệch ở 380 trong 42500 điểm thử, nhiều nhất 0,037 m. Node group này vốn rất nhạy: ngay trên CPU, đổi đầu vào một bậc làm tròn đã làm 4578 điểm đổi theo.
- **Matrix SVD** của ma trận có các giá trị suy biến bằng nhau có nhiều đáp án đúng, GPU có thể chọn đáp án khác.

Cần kết quả giống hệt từng bit với Blender gốc thì đặt Device thành CPU.

## Tự build

Cần Visual Studio 2022 với "Desktop development with C++", Git và khoảng 60 GB trống:

```
powershell -ExecutionPolicy Bypass -File build_windows.ps1
```

Trên Linux hoặc với source có sẵn: `git apply patches/0001-geometry-nodes-gpu.patch` trên tag `v5.2.6` rồi build như bình thường.

| Thư mục | Nội dung |
|---|---|
| `patches` | Bản vá cho source Blender 5.2.6 |
| `addon` | Add-on GPU Nodes Helper, dùng được cả với Blender gốc từ 4.5 (không có phần tính node) |
| `package` | File đi kèm bản đóng gói |
| `ci` | Kiểm thử và script cho GitHub Actions. Log của lần build gần nhất nằm ở nhánh `ci-logs`. Hai nhánh `tests` và `ci-logs-tests` là bài thử trên Windows, xóa được |

Mã nguồn theo giấy phép GPL, như Blender.
